"""Durable finished-article delivery to a website; independent of model inference."""
from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime,timezone
import getpass
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import tempfile
import time
from urllib.parse import urlsplit
from email.utils import parsedate_to_datetime

import httpx
from . import anime_retry


def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS anime_site_outbox (
        event_id TEXT PRIMARY KEY, article_id TEXT NOT NULL, version INTEGER NOT NULL,
        content_hash TEXT NOT NULL, payload TEXT NOT NULL, created_at INTEGER NOT NULL,
        expires_at INTEGER NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
        next_retry INTEGER NOT NULL DEFAULT 0, lease_until INTEGER NOT NULL DEFAULT 0,
        delivered_at INTEGER, last_error TEXT)''')
    db.execute('''CREATE TABLE IF NOT EXISTS anime_site_delivery_state (
        destination_key TEXT PRIMARY KEY,blocked_until INTEGER NOT NULL,last_error TEXT)''')
    db.execute('CREATE INDEX IF NOT EXISTS anime_site_due ON anime_site_outbox(delivered_at,next_retry,lease_until)')
    db.execute('CREATE INDEX IF NOT EXISTS anime_site_article_version ON anime_site_outbox(article_id,version DESC)')
    db.execute('CREATE INDEX IF NOT EXISTS anime_site_version ON anime_site_outbox(version)')
    if 'archived_at' not in {r[1] for r in db.execute('PRAGMA table_info(anime_site_outbox)')}:
        db.execute('ALTER TABLE anime_site_outbox ADD COLUMN archived_at INTEGER')


def archive_exhausted(db,now):
    rows=db.execute('''UPDATE anime_site_outbox SET archived_at=?,next_retry=0,lease_until=0
        WHERE delivered_at IS NULL AND attempts>=3 AND archived_at IS NULL
        RETURNING event_id,attempts,last_error''',(now,)).fetchall()
    for row in rows:anime_retry.record(db,'website_delivery',row['event_id'],row['attempts'],row['last_error'] or 'attempt_budget_exhausted',now)


def iso(stamp):
    return datetime.fromtimestamp(stamp,timezone.utc).isoformat().replace('+00:00','Z')


def md_text(value):
    return re.sub(r'([\\`*_[\]<>#])',r'\\\1',value)


def md_url(value):
    return value.replace('<','%3C').replace('>','%3E')


def article_payload(row):
    from . import anime_media
    from .adapters.rss import body_html
    row=dict(row);result=json.loads(row['result']);pictures=anime_media.images(row)
    source=(json.loads(row.get('event_data') or 'null') or {}).get('source_page') or row['url']
    parts=['## 资讯摘要']
    def image(item):return '!['+md_text(item.get('alt') or '原报道配图')+'](<'+md_url(item['url'])+'>)'
    if pictures:parts.append(image(pictures[0]))
    parts.append(md_text(result['summary']))
    parts.extend(image(x) for x in pictures[1:])
    from . import anime_video
    videos=anime_video.candidates(row)
    parts.extend(anime_video.render(video)[0] for video in videos)
    if result.get('background') or result.get('analysis'):
        parts.append('## 背景与解读')
        parts.extend(md_text(result[k]) for k in ('background','analysis') if result.get(k))
    if row.get('input_scope')=='feed_excerpt':parts.append('资料范围：原始报道仅取得摘要，未读取原报道全文。')
    elif row.get('input_scope')=='event_listing':parts.append('第三方活动聚合线索，具体安排以主办方公告为准。')
    parts.append('来源：['+md_text(row['source'])+'](<'+md_url(source)+'>)')
    refs=result.get('references',[])
    if refs:
        parts.append('### 参考资料')
        parts.extend('- ['+md_text(ref.get('title') or '参考资料')+'](<'+md_url(ref['url'])+'>)' for ref in refs if isinstance(ref,dict) and isinstance(ref.get('url'),str) and urlsplit(ref['url']).scheme in ('http','https'))
    markdown='\n\n'.join(parts)
    if result.get('body_blocks'):
        from .anime_rich import render
        markdown=render(row)[0]
    return {'id':'urn:sha256:'+row['id'],'channel':row['channel'],
        'title':row['title'] if row.get('language')=='zh' else result['title_zh'],
        'sourceUrl':source,'sourceName':row['source'],'publishedAt':iso(row['published_at']),
        'processedAt':iso(row['processed_at']),'coverUrl':pictures[0]['url'] if pictures else None,
        'markdown':markdown,'html':body_html(row,video_embeds=True),
        'images':[{'url':p['url'],'alt':p.get('alt',''),'role':'cover' if i==0 else 'inline'} for i,p in enumerate(pictures)],
        'references':refs,**({'videos':videos} if videos else {})}


def enqueue(db,row,now,retention):
    if row['result'] is None:return None
    expires=min(row['published_at'],row['first_seen'])+retention*86400
    if expires<now:return None
    article=article_payload(row)
    article['expiresAt']=iso(expires)
    digest=hashlib.sha256(json.dumps(article,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
    if not db.in_transaction:db.execute('BEGIN IMMEDIATE')
    previous=db.execute('SELECT event_id,content_hash FROM anime_site_outbox WHERE article_id=? ORDER BY version DESC LIMIT 1',(row['id'],)).fetchone()
    if previous and previous['content_hash']==digest:return previous['event_id']
    maximum=db.execute('SELECT max(version) FROM anime_site_outbox').fetchone()[0] or 0
    version=max(now*1000000,maximum+1)
    identity='evt_'+hashlib.sha256((row['id']+':'+str(version)+':'+digest).encode()).hexdigest()
    article['updatedAt']=iso(now)
    payload={'eventId':identity,'event':'article.updated' if previous else 'article.published',
             'version':version,'emittedAt':iso(now),'article':article}
    db.execute('INSERT INTO anime_site_outbox(event_id,article_id,version,content_hash,payload,created_at,expires_at) VALUES (?,?,?,?,?,?,?)',
               (identity,row['id'],version,digest,json.dumps(payload,ensure_ascii=False,separators=(',',':')),now,expires))
    return identity


def status(db,now):
    row=db.execute('''SELECT count(*) total,sum(last_error IS NOT NULL) failures,min(created_at) oldest
        FROM anime_site_outbox WHERE delivered_at IS NULL AND archived_at IS NULL AND attempts<3 AND expires_at>=?''',(now,)).fetchone()
    archived=db.execute('SELECT count(*) FROM anime_site_outbox WHERE delivered_at IS NULL AND (archived_at IS NOT NULL OR attempts>=3) AND expires_at>=?',(now,)).fetchone()[0]
    last=db.execute('SELECT max(delivered_at) FROM anime_site_outbox').fetchone()[0]
    return {'configured':bool(os.environ.get('ANIME_SITE_WEBHOOK_URL')),
        'authenticationConfigured':bool(os.environ.get('ANIME_SITE_WEBHOOK_TOKEN')),
        'pending':row['total'],'retrying':row['failures'] or 0,'archived':archived,'oldestQueuedAt':row['oldest'],
        'lastDeliveredAt':last}


def article_status(db,article_id):
    row=db.execute('SELECT event_id,version,delivered_at,last_error,next_retry,attempts,archived_at FROM anime_site_outbox WHERE article_id=? ORDER BY version DESC LIMIT 1',(article_id,)).fetchone()
    if not row:return {'state':'not_queued'}
    state='delivered' if row['delivered_at'] is not None else ('awaiting_configuration' if not os.environ.get('ANIME_SITE_WEBHOOK_URL') else 'retry_pending' if row['last_error'] else 'queued')
    if row['delivered_at'] is None and (row['archived_at'] is not None or row['attempts']>=3):state='archived_failed'
    return {'state':state,'eventId':row['event_id'],'version':row['version'],'deliveredAt':row['delivered_at'],'lastError':row['last_error'],'nextRetryAt':row['next_retry'],'attempts':row['attempts'],'archivedAt':row['archived_at']}


def wire_payload(row):
    """Keep the outbox immutable; adapt its snapshot to the configured receiver."""
    envelope=json.loads(row['payload'])
    if os.environ.get('ANIME_SITE_WEBHOOK_FORMAT')!='batch_v1':return row['payload'].encode()
    article=envelope['article']
    item={**article,'guid':article['id'],'link':article['sourceUrl'],
          'contentHtml':article['html'],'contentMarkdown':article['markdown'],
          'eventId':envelope['eventId'],'version':envelope['version']}
    if item['coverUrl'] is None:item.pop('coverUrl')
    return json.dumps({'batchId':envelope['eventId'],'items':[item]},ensure_ascii=False,separators=(',',':')).encode()


def valid_ack(ack,row):
    if not isinstance(ack,dict) or ack.get('ok') is not True:return False
    if os.environ.get('ANIME_SITE_WEBHOOK_FORMAT')=='batch_v1':
        return ack.get('batchId')==row['event_id'] and ack.get('received')==1
    return (ack.get('eventId')==row['event_id'] and ack.get('articleId')=='urn:sha256:'+row['article_id']
            and ack.get('version')==row['version'])


def deliver_due(db,client,now,limit=10):
    target=os.environ.get('ANIME_SITE_WEBHOOK_URL','');token=os.environ.get('ANIME_SITE_WEBHOOK_TOKEN','')
    report={'delivered':0,'failed':0}
    if not target:return {**report,'state':'awaiting_configuration'}
    if not token:return {**report,'state':'missing_authentication'}
    destination=hashlib.sha256(target.encode()).hexdigest()
    cooldown=db.execute('SELECT * FROM anime_site_delivery_state WHERE destination_key=?',(destination,)).fetchone()
    if cooldown and cooldown['blocked_until']>now:return {**report,'state':'destination_cooldown','until':cooldown['blocked_until']}
    try:
        from .material import _public_url
        if urlsplit(target).scheme!='https':raise ValueError('HTTPS required')
        _public_url(target)
    except (ValueError,OSError):return {**report,'state':'invalid_destination'}
    rows=db.execute('''SELECT * FROM anime_site_outbox WHERE delivered_at IS NULL
        AND archived_at IS NULL AND attempts<3 AND next_retry<=? AND lease_until<=? AND expires_at>=?
        ORDER BY CASE WHEN attempts>0 THEN next_retry ELSE created_at END,version LIMIT ?''',(now,now,now,limit)).fetchall()
    for row in rows:
        claimed=db.execute('''UPDATE anime_site_outbox SET lease_until=? WHERE event_id=?
            AND delivered_at IS NULL AND archived_at IS NULL AND attempts<3 AND lease_until<=? AND next_retry<=?''',(now+120,row['event_id'],now,now)).rowcount
        db.commit()
        if not claimed:continue
        raw=wire_payload(row)
        headers={'Authorization':'Bearer '+token,'Content-Type':'application/json; charset=utf-8',
                 'Idempotency-Key':row['event_id'],'X-Anime-Timestamp':str(now)}
        secret=os.environ.get('ANIME_SITE_SIGNING_SECRET','')
        if secret:headers['X-Anime-Signature']='sha256='+hmac.new(secret.encode(),str(now).encode()+b'.'+raw,hashlib.sha256).hexdigest()
        error=None;retry_after=0
        try:
            with client.stream('POST',target,content=raw,headers=headers,timeout=10,follow_redirects=False) as response:
                if not 200<=response.status_code<300:
                    error='site_HTTP_'+str(response.status_code)
                    value=response.headers.get('Retry-After','')
                    try:retry_after=int(value) if value.isdigit() else max(0,int(parsedate_to_datetime(value).timestamp()-now))
                    except (ValueError,TypeError,OverflowError):pass
                else:
                    data=bytearray()
                    for chunk in response.iter_bytes():
                        data.extend(chunk)
                        if len(data)>65536:raise ValueError('ack too large')
                    ack=json.loads(data)
                    if not valid_ack(ack,row):
                        raise ValueError('invalid acknowledgement')
        except httpx.HTTPError:error='site_transport_error'
        except (ValueError,TypeError):error='site_invalid_ack'
        if error:
            failed_at=max(now,int(time.time()))
            delay=max(anime_retry.RETRY_SECONDS,min(86400,retry_after))
            exhausted=row['attempts']+1>=anime_retry.MAX_ATTEMPTS
            db.execute('UPDATE anime_site_outbox SET attempts=attempts+1,next_retry=?,lease_until=0,last_error=?,archived_at=? WHERE event_id=?',
                       (0 if exhausted else failed_at+delay,error,failed_at if exhausted else None,row['event_id']))
            anime_retry.record(db,'website_delivery',row['event_id'],row['attempts']+1,error,failed_at)
            shared=(error=='site_transport_error' or error in ('site_HTTP_401','site_HTTP_403','site_HTTP_404','site_HTTP_429')
                    or error.startswith('site_HTTP_5') or error.startswith('site_HTTP_3') or retry_after>0)
            if shared:db.execute('INSERT OR REPLACE INTO anime_site_delivery_state VALUES (?,?,?)',(destination,failed_at+delay,error))
            report['failed']+=1
            print(json.dumps({'stage':'website_delivery','eventId':row['event_id'],'error':error}))
        else:
            db.execute('UPDATE anime_site_outbox SET attempts=attempts+1,delivered_at=?,lease_until=0,last_error=NULL WHERE event_id=?',(now,row['event_id']))
            db.execute('DELETE FROM anime_site_delivery_state WHERE destination_key=?',(destination,))
            report['delivered']+=1
        db.commit()
        if error and shared:break  # Task-local bad data must not hold later articles.
    return report


def configure(path,target,token):
    from .anime_ingest import public_url
    public_url(target)
    if urlsplit(target).scheme!='https' or not token.strip() or any(x in token for x in ('\n','\r')):raise ValueError('invalid_site_configuration')
    settings={'ANIME_SITE_WEBHOOK_URL':target,'ANIME_SITE_WEBHOOK_TOKEN':token.strip()}
    existing=path.read_text().splitlines() if path.exists() else []
    lines=[line for line in existing if line.split('=',1)[0].strip() not in settings]
    lines.extend(k+'='+v for k,v in settings.items())
    path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    fd,temp=tempfile.mkstemp(prefix='.site-config-',dir=path.parent)
    try:
        with os.fdopen(fd,'w') as out:out.write('\n'.join(lines)+'\n')
        os.replace(temp,path);path.chmod(0o600)
    finally:Path(temp).unlink(missing_ok=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=['enqueue','deliver','status','configure','requeue'])
    parser.add_argument('--event-id')
    parser.add_argument('--db',type=Path,default=Path('/root/rss-pipeline/anime.db'))
    parser.add_argument('--env-file',type=Path,default=Path('/root/.config/anime-rss/env'))
    parser.add_argument('--limit',type=int,default=20)
    parser.add_argument('--retry-now',action='store_true')
    args=parser.parse_args()
    from .adapters.sqlite_anime import connect
    from .anime_env import load_env
    load_env(args.env_file)
    if args.command=='configure':
        try:configure(args.env_file,input('Website HTTPS endpoint: ').strip(),getpass.getpass('Website Bearer token（隐藏输入）: '))
        except (ValueError,EOFError):raise SystemExit('invalid_site_configuration') from None
        print(json.dumps({'configured':True,'secretPrinted':False}));return
    if not 1<=args.limit<=200:parser.error('--limit must be 1-200')
    with closing(connect(args.db)) as db:
        now=int(time.time())
        if args.command=='requeue':
            if not args.event_id:parser.error('requeue requires --event-id')
            count=db.execute('''UPDATE anime_site_outbox SET archived_at=NULL,attempts=0,next_retry=0,last_error=NULL,lease_until=0
                WHERE event_id=? AND archived_at IS NOT NULL AND delivered_at IS NULL AND expires_at>=?''',(args.event_id,now)).rowcount
            db.commit();print(json.dumps({'requeued':count}));return
        if args.command=='status':print(json.dumps(status(db,now)));return
        if args.command=='enqueue':
            retention=int(os.environ.get('ANIME_RETENTION_DAYS','15'))
            before=db.execute('SELECT count(*) FROM anime_site_outbox').fetchone()[0]
            for row in db.execute("SELECT * FROM anime_articles WHERE intake_mode='push' AND result IS NOT NULL ORDER BY published_at DESC LIMIT ?",(args.limit,)).fetchall():enqueue(db,row,now,retention)
            db.commit()
            print(json.dumps({'enqueued':db.execute('SELECT count(*) FROM anime_site_outbox').fetchone()[0]-before}));return
        if args.retry_now:
            db.execute('UPDATE anime_site_outbox SET next_retry=0 WHERE delivered_at IS NULL AND archived_at IS NULL AND attempts<3')
            target=os.environ.get('ANIME_SITE_WEBHOOK_URL','')
            db.execute('DELETE FROM anime_site_delivery_state WHERE destination_key=?',(hashlib.sha256(target.encode()).hexdigest(),));db.commit()
        archive_exhausted(db,now)
        db.execute('DELETE FROM anime_site_outbox WHERE expires_at<?',(now,));db.commit()
        with httpx.Client() as client:print(json.dumps(deliver_due(db,client,now,args.limit)))


if __name__=='__main__':main()
