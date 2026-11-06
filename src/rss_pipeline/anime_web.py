"""Bounded public-page cache and per-host pacing, separate from inference errors."""
import time
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

import httpx


class SourceUnavailable(ValueError):
    pass


def schema(db):
    db.executescript('''CREATE TABLE IF NOT EXISTS anime_page_cache (
        url TEXT PRIMARY KEY, body BLOB, status TEXT NOT NULL, expires_at INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS anime_host_requests (
        host TEXT PRIMARY KEY, next_at REAL NOT NULL DEFAULT 0,
        blocked_until INTEGER NOT NULL DEFAULT 0, last_status TEXT, failures INTEGER NOT NULL DEFAULT 0);''')


def get(db, client, url, fetch, ttl=86400, now=None):
    now=time.time() if now is None else now
    cached=(db.execute('SELECT * FROM anime_page_cache WHERE url=? AND expires_at>?',(url,now)).fetchone()
            if ttl>0 else None)
    if cached:
        if cached['body'] is not None:
            return bytes(cached['body'])
        raise SourceUnavailable(cached['status'])
    host=urlsplit(url).netloc.lower()
    state=db.execute('SELECT * FROM anime_host_requests WHERE host=?',(host,)).fetchone()
    if state and state['blocked_until']>now:
        raise SourceUnavailable('source_host_cooldown')
    # Reserve a slot across the independent collector and worker processes.
    slot=db.execute('''INSERT INTO anime_host_requests(host,next_at) VALUES (?,?)
        ON CONFLICT(host) DO UPDATE SET next_at=max(next_at,?)+2 RETURNING next_at''',
        (host,now+2,now)).fetchone()[0]-2
    db.commit()
    if slot>now:
        time.sleep(min(5,slot-now))
    try:
        body=fetch(client,url)
    except (httpx.HTTPError,ValueError,OSError) as exc:
        status='source_transport_error'
        delay=300
        if isinstance(exc,httpx.HTTPStatusError):
            status='source_HTTP_'+str(exc.response.status_code)
            delay=3600 if exc.response.status_code in (403,404,405) else 300
            if exc.response.status_code==429:
                delay=min(3600,900*2**min(state['failures'] if state else 0,2))
                value=exc.response.headers.get('Retry-After','')
                try:
                    delay=max(delay,int(value) if value.isdigit() else int(parsedate_to_datetime(value).timestamp()-time.time()))
                except (ValueError,TypeError,OverflowError):
                    pass
                delay=min(86400,delay)
                db.execute('UPDATE anime_host_requests SET blocked_until=? WHERE host=?',(int(time.time())+delay,host))
        until=int(time.time())+delay
        db.execute('UPDATE anime_host_requests SET last_status=?,failures=failures+1 WHERE host=?',(status,host))
        db.execute('INSERT OR REPLACE INTO anime_page_cache VALUES (?,NULL,?,?)',(url,status,until))
        db.commit()
        raise SourceUnavailable(status) from None
    db.execute('INSERT OR REPLACE INTO anime_page_cache VALUES (?,?,?,?)',(url,body,'ok',int(now)+ttl))
    db.execute("UPDATE anime_host_requests SET last_status='ok',failures=0,blocked_until=0 WHERE host=?",(host,))
    db.commit()
    return body
