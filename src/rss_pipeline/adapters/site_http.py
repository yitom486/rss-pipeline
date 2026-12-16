"""Authenticated website delivery. Request bodies, URLs and credentials never enter errors."""
from email.utils import parsedate_to_datetime
import hashlib
import hmac
import json

import httpx

from ..core.domain import SiteFailure


def retry_delay(value, now):
    try:
        return int(value) if value.isdigit() else max(0, int(parsedate_to_datetime(value).timestamp() - now))
    except (ValueError, TypeError, OverflowError, OSError):
        return 0


def encode(job, batch):
    if not batch:
        return job.payload.encode()
    envelope = json.loads(job.payload)
    article = envelope['article']
    item = {**article, 'guid': article['id'], 'link': article['sourceUrl'],
            'contentHtml': article['html'], 'contentMarkdown': article['markdown'],
            'eventId': job.event_id, 'version': job.version}
    if item.get('coverUrl') is None:
        item.pop('coverUrl', None)
    return json.dumps({'batchId': job.event_id, 'items': [item]}, ensure_ascii=False, separators=(',', ':')).encode()


def confirmed(ack, job, batch):
    if not isinstance(ack, dict) or ack.get('ok') is not True:
        return False
    if batch:
        return (ack.get('batchId') == job.event_id and type(ack.get('received')) is int
                and ack['received'] == 1)
    return (ack.get('eventId') == job.event_id and ack.get('articleId') == 'urn:sha256:' + job.article_id
            and type(ack.get('version')) is int and ack['version'] == job.version)


class Website:
    def __init__(self, client, target, token, signing_secret, batch):
        self.client = client
        self.target = target
        self.token = token
        self.secret = signing_secret
        self.batch = batch

    def send(self, job, now):
        try:
            raw = encode(job, self.batch)
            headers = {'Authorization': 'Bearer ' + self.token, 'Content-Type': 'application/json; charset=utf-8',
                       'Idempotency-Key': job.event_id, 'X-Anime-Timestamp': str(now)}
            if self.secret:
                digest = hmac.new(self.secret.encode(), str(now).encode()+b'.'+raw, hashlib.sha256)
                headers['X-Anime-Signature'] = 'sha256=' + digest.hexdigest()
            with self.client.stream('POST', self.target, content=raw, headers=headers,
                                    timeout=10, follow_redirects=False) as response:
                if not 200 <= response.status_code < 300:
                    return SiteFailure('site_HTTP_' + str(response.status_code),
                                       retry_delay(response.headers.get('Retry-After', ''), now))
                data = bytearray()
                for chunk in response.iter_bytes():
                    if len(data) + len(chunk) > 65536:
                        return SiteFailure('site_invalid_ack')
                    data.extend(chunk)
                if not confirmed(json.loads(data), job, self.batch):
                    return SiteFailure('site_invalid_ack')
        except httpx.HTTPError:
            return SiteFailure('site_transport_error')
        except (ValueError, KeyError, TypeError, RecursionError):
            return SiteFailure('site_invalid_ack')
        return None
