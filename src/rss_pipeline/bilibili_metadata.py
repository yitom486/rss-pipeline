"""Authenticated, persistent public Bilibili metadata cache; no playback access."""
from __future__ import annotations

import hmac
import json
import logging
import os
import re
import sqlite3
import threading
import time
from concurrent.futures import Future
from contextlib import closing
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx

MAX_ID = 2**53 - 1
HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36',
    'Referer': 'https://www.bilibili.com/',
    'Origin': 'https://www.bilibili.com',
    'Accept': 'application/json, text/plain, */*',
}
LOG = logging.getLogger('bilibili_metadata')


def valid_id(value):
    return type(value) is int and 0 < value <= MAX_ID


class FetchError(Exception):
    def __init__(self, status='unavailable', stage='validation', http_status=None, code=None):
        self.status = status
        self.stage = stage
        self.http_status = http_status
        self.code = code
        super().__init__(status)


class Metadata:
    def __init__(self, path, *, client=None, ttl=21600, concurrency=4):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.ttl = ttl
        self.client = client or httpx.Client(
            headers=HEADERS, timeout=httpx.Timeout(15, connect=5),
            follow_redirects=False, limits=httpx.Limits(max_connections=concurrency),
        )
        self.slots = threading.BoundedSemaphore(concurrency)
        self.lock = threading.Lock()
        self.flights = {}
        self.failures = {}
        with closing(self.db()) as db, db:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('CREATE TABLE IF NOT EXISTS bilibili_metadata (media_id INTEGER PRIMARY KEY, payload TEXT NOT NULL, fetched_at REAL NOT NULL, accessed_at REAL NOT NULL)')

    def db(self):
        return sqlite3.connect(self.path, timeout=5)

    def cached(self, media_id):
        with closing(self.db()) as db, db:
            row = db.execute('SELECT payload, fetched_at FROM bilibili_metadata WHERE media_id=?', (media_id,)).fetchone()
            if row:
                db.execute('UPDATE bilibili_metadata SET accessed_at=? WHERE media_id=?', (time.time(), media_id))
        return (json.loads(row[0]), row[1]) if row else None

    def request(self, stage, endpoint, params):
        try:
            # Stream into a bounded buffer; ignore any cookies returned by upstream.
            with self.client.stream('GET', 'https://api.bilibili.com' + endpoint,
                                    params=params, headers={**HEADERS, 'Cookie': ''}) as response:
                status = response.status_code
                if status != 200:
                    raise FetchError('blocked' if status in (403, 412, 429) else 'unavailable', stage, status)
                body = bytearray()
                deadline = time.monotonic() + 15
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) > 4_000_000 or time.monotonic() > deadline:
                        raise FetchError('unavailable', stage, status)
            data = json.loads(body)
            if not isinstance(data, dict) or type(data.get('code')) is not int:
                raise FetchError('unavailable', stage, status)
            code = data['code']
            if code != 0:
                kind = 'empty' if code == -404 else 'blocked' if code in (-352, -412, -509, -403) else 'unavailable'
                raise FetchError(kind, stage, status, code)
            result = data.get('result')
            if not isinstance(result, dict):
                raise FetchError('unavailable', stage, status, code)
            return result
        except FetchError:
            raise
        except (httpx.HTTPError, ValueError, UnicodeError):
            raise FetchError('unavailable', stage) from None

    def fetch(self, media_id):
        if not self.slots.acquire(timeout=2):
            raise FetchError(stage='capacity')
        try:
            media = self.request('media', '/pgc/review/user', {'media_id': media_id}).get('media')
            if not isinstance(media, dict) or media.get('media_id') != media_id or not valid_id(media.get('season_id')) or not isinstance(media.get('title'), str) or not media['title'].strip():
                raise FetchError(stage='media', http_status=200, code=0)
            season_id = media['season_id']
            season = self.request('season', '/pgc/view/web/season', {'season_id': season_id})
            if season.get('season_id', season_id) != season_id:
                raise FetchError(stage='season', http_status=200, code=0)
            episodes = season.get('episodes')
            if not isinstance(episodes, list) or not episodes:
                raise FetchError(stage='season', http_status=200, code=0)
            normalized = []
            for ep in episodes:
                if not isinstance(ep, dict) or not valid_id(ep.get('id')) or not isinstance(ep.get('title'), str):
                    raise FetchError(stage='season', http_status=200, code=0)
                item = {'epId': ep['id'], 'indexLabel': ep['title']}
                for source, target in [('long_title', 'title'), ('badge', 'badge')]:
                    value = ep.get(source)
                    if value is not None and not isinstance(value, str):
                        raise FetchError(stage='season', http_status=200, code=0)
                    if value:
                        item[target] = value
                normalized.append(item)
            now = time.time()
            payload = dict(schemaVersion=1, status='matched', mediaId=media_id, seasonId=season_id,
                           title=media['title'], updatedAt=datetime.fromtimestamp(now, timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z'), stale=False, episodes=normalized)
            with closing(self.db()) as db, db:
                db.execute('INSERT OR REPLACE INTO bilibili_metadata VALUES (?,?,?,?)',
                           (media_id, json.dumps(payload, ensure_ascii=False), now, now))
            return payload
        finally:
            self.slots.release()

    def get(self, media_id):
        old = self.cached(media_id)
        if old and time.time() - old[1] < self.ttl:
            return old[0], 'HIT'
        with self.lock:
            failure = self.failures.get(media_id)
            if failure and time.monotonic() < failure[0]:
                if old:
                    return {**old[0], 'stale': True}, 'STALE'
                raise failure[1]
            future = self.flights.get(media_id)
            owner = future is None
            if owner:
                future = Future()
                self.flights[media_id] = future
        if not owner:
            return future.result(), 'COALESCED'
        try:
            # A completed fetch may have won the race before this flight was registered.
            current = self.cached(media_id)
            if current and time.time() - current[1] < self.ttl:
                payload, state = current[0], 'HIT'
            else:
                payload, state = self.fetch(media_id), 'MISS' if not old else 'REFRESH'
            with self.lock:
                self.failures.pop(media_id, None)
            future.set_result(payload)
            return payload, state
        except FetchError as exc:
            LOG.warning('stage=%s http_status=%s api_code=%s', exc.stage, exc.http_status, exc.code)
            with self.lock:
                # Bound transient negative-cache memory; never persist failed results.
                if len(self.failures) >= 1024:
                    self.failures.clear()
                self.failures[media_id] = (time.monotonic() + 60, exc)
            if old:
                payload = {**old[0], 'stale': True}
                future.set_result(payload)
                return payload, 'STALE'
            future.set_exception(exc)
            raise
        except Exception as exc:
            future.set_exception(exc)
            raise
        finally:
            with self.lock:
                self.flights.pop(media_id, None)


def make_handler(service, token):
    expected = ('Bearer ' + token).encode()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def reply(self, code, payload, cache=None):
            body = json.dumps(payload, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'private, no-store')
            if code == 401:
                self.send_header('WWW-Authenticate', 'Bearer')
            if cache:
                self.send_header('X-Metadata-Cache', cache)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            match = re.fullmatch(r'/v1/bilibili/media/([1-9][0-9]{0,15})', self.path)
            media_id = int(match[1]) if match and valid_id(int(match[1])) else None
            base = {'schemaVersion': 1, 'mediaId': media_id}
            auth = self.headers.get_all('Authorization') or []
            if len(auth) != 1 or not hmac.compare_digest(auth[0].encode(), expected):
                return self.reply(401, {**base, 'status': 'unauthorized'})
            if media_id is None:
                return self.reply(400, {**base, 'status': 'invalid'})
            try:
                payload, cache = service.get(media_id)
                self.reply(200, payload, cache)
            except FetchError as exc:
                self.reply(404 if exc.status == 'empty' else 503, {**base, 'status': exc.status})
            except Exception:
                LOG.error('stage=internal http_status=None api_code=None')
                self.reply(503, {**base, 'status': 'unavailable'})

        def do_POST(self):
            self.reply(405, {'schemaVersion': 1, 'status': 'invalid', 'mediaId': None})

    return Handler


def main():
    logging.basicConfig(level=logging.WARNING, format='%(message)s')
    token = os.environ.get('BILIBILI_METADATA_TOKEN', '')
    if len(token) < 32:
        raise SystemExit('BILIBILI_METADATA_TOKEN must have at least 32 characters')
    service = Metadata(os.environ.get('BILIBILI_METADATA_DB', '/root/rss-pipeline/bilibili-metadata.db'))
    server = ThreadingHTTPServer(('127.0.0.1', int(os.environ.get('BILIBILI_METADATA_PORT', '8788'))), make_handler(service, token))
    server.serve_forever()


if __name__ == '__main__':
    main()
