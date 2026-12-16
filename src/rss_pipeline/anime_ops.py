"""Local operational state, verified SQLite backups, and bounded monitoring."""
from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import secrets
import sqlite3
import tempfile
import time

import httpx
from . import anime_alerts,anime_site,anime_retry

DEFAULT_BACKUPS=Path('/root/.config/anime-rss/backups/daily')


def schema(db):
    db.executescript('''
        CREATE TABLE IF NOT EXISTS anime_ops_progress (
            name TEXT PRIMARY KEY,heartbeat_at INTEGER NOT NULL,report TEXT);
        CREATE TABLE IF NOT EXISTS anime_alert_attempts (
            task_id TEXT PRIMARY KEY,attempts INTEGER NOT NULL DEFAULT 0,
            archived_at INTEGER,last_error TEXT,created_at INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS anime_ops_runs (
            name TEXT PRIMARY KEY, started_at INTEGER NOT NULL,
            finished_at INTEGER, status TEXT NOT NULL, report TEXT);
        CREATE TABLE IF NOT EXISTS anime_ops_backups (
            filename TEXT PRIMARY KEY, created_at INTEGER NOT NULL,
            verified_at INTEGER NOT NULL, bytes INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS anime_ops_alerts (
            key TEXT PRIMARY KEY, severity TEXT NOT NULL, first_seen INTEGER NOT NULL,
            last_seen INTEGER NOT NULL, resolved_at INTEGER, detail TEXT NOT NULL,
            last_logged_at INTEGER NOT NULL DEFAULT 0,
            last_notified_at INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS anime_ops_monitor (
            id INTEGER PRIMARY KEY CHECK(id=1), observed_since INTEGER NOT NULL,
            checked_at INTEGER NOT NULL, delivery TEXT);
    ''')


def start_run(db,name,now):
    db.execute('DELETE FROM anime_ops_progress WHERE name=?',(name,))
    db.execute('''INSERT INTO anime_ops_runs VALUES (?,?,NULL,'running',NULL)
        ON CONFLICT(name) DO UPDATE SET started_at=excluded.started_at,
        finished_at=NULL,status='running',report=NULL''',(name,now))
    db.commit()


def heartbeat(db,report,now):
    safe={k:report[k] for k in ('processed','failed','deferred_until') if k in report}
    db.execute('INSERT OR REPLACE INTO anime_ops_progress VALUES (?,?,?)',('worker',now,json.dumps(safe)))
    db.commit()


def finish_run(db,name,report,now,status=None):
    if status is None:
        status='degraded' if report.get('failed',0) or report.get('editorial',{}).get('failed',0) else 'ok'
    # Reports contain counts and safe codes, never raw credentials or inference payloads.
    safe={k:report[k] for k in ('processed','failed','archived','stopReason','deferred_until','editorial','error','backup') if k in report}
    db.execute('UPDATE anime_ops_runs SET finished_at=?,status=?,report=? WHERE name=?',
               (now,status,json.dumps(safe,ensure_ascii=False),name))
    db.commit()


@contextmanager
def track_worker(db,report,enabled=True):
    if not enabled:
        yield
        return
    start_run(db,'worker',int(time.time()))
    try:
        yield
    except BaseException:
        finish_run(db,'worker',{'error':'worker_run_failed'},int(time.time()),'failed')
        raise
    else:finish_run(db,'worker',report,int(time.time()))


def batch_status(db,batch_id,now,retention):
    batch=db.execute('SELECT * FROM anime_ingest_batches WHERE batch_id=? AND received_at>=?',
                     (batch_id,now-retention*86400)).fetchone()
    if not batch:return None
    receipt=json.loads(batch['receipt'])
    rows=[];totals={}
    for ref in receipt['items']:
        article=db.execute('''SELECT a.*,r.decision,r.reason,r.last_error AS review_error
            FROM anime_articles a LEFT JOIN anime_editorial_reviews r ON a.id=r.article_id
            WHERE a.id=?''',(ref['articleId'],)).fetchone()
        error=None;reason=None;processed=None
        if not article or article['published_at']<now-retention*86400 or article['first_seen']<now-retention*86400:
            version=db.execute('SELECT snapshot FROM anime_article_versions WHERE id=?',(ref['articleId'],)).fetchone()
            old=json.loads(version['snapshot']) if version else None
            state='published' if old and old.get('result') and old['published_at']>=now-retention*86400 and old['first_seen']>=now-retention*86400 else 'expired_or_superseded'
            processed=old.get('processed_at') if old else None
        elif article['result'] is not None:
            state='published';processed=article['processed_at']
        elif article['archived_at'] is not None or article['attempts']>=3:
            state='archived_failed';error=article['last_error'];reason='最多3次处理仍失败，停止自动重试，等待人工排查'
        elif article['intake_mode']!='push' and article['decision'] in ('skip','hold'):
            state={'skip':'skipped','hold':'held'}[article['decision']];reason=article['reason']
        elif article['last_error'] or (article['intake_mode']!='push' and article['decision']=='error'):
            state='retry_pending';error=article['last_error'] or article['review_error']
        elif article['intake_mode']!='push' and article['channel']=='anime' and article['decision'] is None:
            state='awaiting_review'
        else:state='queued'
        totals[state]=totals.get(state,0)+1
        rows.append({**ref,'state':state,'processedAt':processed,'reason':reason,'lastError':error,'attempts':article['attempts'] if article else None,'archivedAt':article['archived_at'] if article else None,'siteDelivery':anime_site.article_status(db,ref['articleId'])})
    pending=sum(totals.get(k,0) for k in ('retry_pending','awaiting_review','queued'))
    return {'batchId':batch_id,'receivedAt':batch['received_at'],'counts':totals,
            'settled':pending==0,'allPublished':all(r['state']=='published' for r in rows),'items':rows}


def metrics(db,now):
    mode=os.environ.get('ANIME_INTAKE_MODE','local')
    queue=db.execute('''SELECT count(*) AS total,min(coalesce(a.upstream_received_at,a.first_seen)) AS oldest,
        sum(CASE WHEN a.last_error IS NOT NULL OR (a.intake_mode!='push' AND r.decision='error') THEN 1 ELSE 0 END) AS errors
        FROM anime_articles a LEFT JOIN anime_editorial_reviews r ON a.id=r.article_id
        WHERE a.result IS NULL AND a.archived_at IS NULL AND a.attempts<3 AND (?!='push' OR a.intake_mode='push')
        AND (a.intake_mode='push' OR coalesce(r.decision,'') NOT IN ('skip','hold'))''',(mode,)).fetchone()
    archived=db.execute("SELECT count(*) FROM anime_articles WHERE result IS NULL AND (archived_at IS NOT NULL OR attempts>=3) AND (?!='push' OR intake_mode='push')",(mode,)).fetchone()[0]
    worker=db.execute("SELECT * FROM anime_ops_runs WHERE name='worker'").fetchone()
    if worker:
        worker=dict(worker)
        progress=db.execute("SELECT * FROM anime_ops_progress WHERE name='worker'").fetchone()
        if progress and worker['status']=='running':worker.update(heartbeatAt=progress['heartbeat_at'],progress=json.loads(progress['report']))
    backup_run=db.execute("SELECT * FROM anime_ops_runs WHERE name='backup'").fetchone()
    backup=db.execute('SELECT * FROM anime_ops_backups ORDER BY verified_at DESC LIMIT 1').fetchone()
    monitor=db.execute('SELECT * FROM anime_ops_monitor WHERE id=1').fetchone()
    alerts=[dict(r) for r in db.execute('SELECT key,severity,first_seen,last_seen,detail FROM anime_ops_alerts WHERE resolved_at IS NULL')]
    for alert in alerts:alert['detail']=json.loads(alert['detail'])
    last_batch = db.execute('SELECT max(received_at) FROM anime_ingest_batches').fetchone()[0]
    last_check = db.execute("SELECT max(checked_at) FROM anime_source_checks WHERE status='ok'").fetchone()[0]
    return {'lastBatchAt':last_batch, 'lastSuccessfulCollectionAt':last_check,
            'websiteDelivery':anime_site.status(db,now),'checkedAt':now,'intakeMode':mode,'aiBackend':os.environ.get('ANIME_AI_BACKEND','http'),
        'queue':{'pending':queue['total'],'retrying':queue['errors'] or 0,'archived':archived,
                 'oldestReceivedAt':queue['oldest'],'oldestAgeSeconds':max(0,now-queue['oldest']) if queue['oldest'] is not None else 0},
        'worker':dict(worker) if worker else None,
        'backup':dict(backup) if backup else None,'backupRun':dict(backup_run) if backup_run else None,
        'monitor':dict(monitor) if monitor else None,'activeAlerts':alerts,
        'notifications':{'webhookConfigured':bool(os.environ.get('ANIME_ALERT_WEBHOOK')),
                         'provider':os.environ.get('ANIME_ALERT_PROVIDER','auto'),
                         'workspace':os.environ.get('ANIME_ALERT_WORKSPACE',''),
                         'channelLabel':os.environ.get('ANIME_ALERT_CHANNEL','')}}


def evaluate(snapshot,now,observed_since):
    problems={};q=snapshot['queue']
    mode = snapshot.get('intakeMode')
    for modes, field, key in (
        (('push', 'hybrid'), 'lastBatchAt', 'upstream_stale'),
        (('local', 'hybrid'), 'lastSuccessfulCollectionAt', 'collection_stale'),
    ):
        if mode in modes and field in snapshot:
            last = snapshot[field]
            age = now - (last if last is not None else observed_since)
            if age >= 86400:
                problems[key] = ('warning', {'lastActivityAt': last})
    if q['pending']>=100 or (q['pending'] and q['oldestAgeSeconds']>=3600):
        problems['queue_backlog']=('critical' if q['oldestAgeSeconds']>=21600 else 'warning',q)
    if q['retrying']>=3:problems['processing_failures']=('warning',{'retrying':q['retrying']})
    if q.get('archived',0):problems['archived_failures']=('warning',{'archived':q['archived']})
    worker=snapshot['worker']
    if worker:
        if worker['status']=='failed':problems['worker_failed']=('critical',{'finishedAt':worker['finished_at']})
        reference=max(worker['started_at'],worker.get('heartbeatAt',0)) if worker['status']=='running' else worker['finished_at'] or worker['started_at']
        limit=3000 if worker['status']=='running' else 600
        if now-reference>limit:problems['worker_stale']=('critical',{'lastActivityAt':reference,'status':worker['status']})
    elif now-observed_since>3000:problems['worker_stale']=('critical',{'status':'no_heartbeat'})
    backup=snapshot['backup']
    if (backup and now-backup['verified_at']>93600) or (not backup and now-observed_since>3600):
        problems['backup_stale']=('critical',{'lastVerifiedAt':backup['verified_at'] if backup else None})
    website=snapshot.get('websiteDelivery',{})
    if website.get('configured') and (website.get('archived',0) or not website.get('authenticationConfigured') or website.get('retrying',0)>=3
            or (website.get('pending') and now-(website.get('oldestQueuedAt') or now)>=3600)):
        problems['website_delivery']=('warning',{'pending':website.get('pending',0),'retrying':website.get('retrying',0),'archived':website.get('archived',0),'authenticationConfigured':website.get('authenticationConfigured',False)})
    run=snapshot['backupRun']
    if run and run['status']=='failed':problems['backup_failed']=('critical',{'finishedAt':run['finished_at']})
    return problems


def monitor(db,now,client=None):
    previous=db.execute('SELECT * FROM anime_ops_monitor WHERE id=1').fetchone()
    since=previous['observed_since'] if previous else now
    problems=evaluate(metrics(db,now),now,since)
    changed=set()
    for key,(severity,detail) in problems.items():
        old=db.execute('SELECT * FROM anime_ops_alerts WHERE key=?',(key,)).fetchone()
        reopened=old is None or old['resolved_at'] is not None
        if reopened or old['severity']!=severity:changed.add(key)
        first=now if reopened else old['first_seen']
        logged=0 if reopened else old['last_logged_at']
        notified=0 if reopened or old['severity']!=severity else old['last_notified_at']
        db.execute('''INSERT OR REPLACE INTO anime_ops_alerts VALUES (?,?,?,?,NULL,?,?,?)''',
                   (key,severity,first,now,json.dumps(detail),logged,notified))
    for old in db.execute('SELECT * FROM anime_ops_alerts WHERE resolved_at IS NULL').fetchall():
        if old['key'] not in problems:
            db.execute('UPDATE anime_ops_alerts SET resolved_at=? WHERE key=?',(now,old['key']))
            changed.add(old['key'])
    events=[];outgoing=[];notification_ids=[]
    for alert in db.execute('SELECT * FROM anime_ops_alerts').fetchall():
        active=alert['resolved_at'] is None
        event='alert' if active else 'resolved'
        data={'event':event,'key':alert['key'],'severity':alert['severity'],'detail':json.loads(alert['detail'])}
        if alert['key'] in changed or (active and now-alert['last_logged_at']>=3600):
            print(json.dumps({'service':'anime-rss','monitor':data},ensure_ascii=False))
            db.execute('UPDATE anime_ops_alerts SET last_logged_at=? WHERE key=?',(now,alert['key']))
            events.append(data)
        if (active and (alert['key'] in changed or not alert['last_notified_at'] or now-alert['last_notified_at']>=21600)) or (not active and alert['last_notified_at']>0 and alert['last_notified_at']<alert['resolved_at']):
            identity=f"{alert['key']}:{alert['first_seen']}:{alert['severity']}:{event}"
            attempts=db.execute('SELECT attempts FROM anime_alert_attempts WHERE task_id=?',(identity,)).fetchone()
            if attempts is None or attempts['attempts']<anime_retry.MAX_ATTEMPTS:
                outgoing.append(data);notification_ids.append(identity)
    delivery='not_configured'
    if os.environ.get('ANIME_ALERT_WEBHOOK'):
        delivery=anime_alerts.deliver(outgoing,client) if outgoing else 'idle'
        for identity in notification_ids:
            db.execute('''INSERT INTO anime_alert_attempts(task_id,attempts,created_at) VALUES (?,1,?)
                ON CONFLICT(task_id) DO UPDATE SET attempts=attempts+1''',(identity,now))
            attempt=db.execute('SELECT attempts FROM anime_alert_attempts WHERE task_id=?',(identity,)).fetchone()[0]
            if delivery!='sent':
                db.execute('UPDATE anime_alert_attempts SET archived_at=?,last_error=? WHERE task_id=?',
                           (now if attempt>=3 else None,delivery,identity))
                anime_retry.record(db,'alert_delivery',identity,attempt,delivery,now)
        if delivery=='sent':
            for event in outgoing:
                db.execute('UPDATE anime_ops_alerts SET last_notified_at=? WHERE key=?',(now,event['key']))
    db.execute('INSERT OR REPLACE INTO anime_ops_monitor VALUES (1,?,?,?)',(since,now,delivery))
    db.commit()
    return {'events':events,'active':len(problems),'delivery':delivery,'checkedAt':now}


def verify_backup(path):
    """Restore into an isolated temporary DB; never overwrite a running database."""
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as snapshot:
        if snapshot.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('backup_integrity_failed')
        expected=snapshot.execute('SELECT count(*) FROM anime_articles').fetchone()[0]
        fd,temp=tempfile.mkstemp(prefix='.restore-check-',suffix='.db',dir=path.parent)
        os.close(fd)
        try:
            with closing(sqlite3.connect(temp)) as restored:
                snapshot.backup(restored)
                if restored.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('restore_integrity_failed')
                if restored.execute('SELECT count(*) FROM anime_articles').fetchone()[0]!=expected:raise ValueError('restore_row_count_mismatch')
        finally:
            for suffix in ('','-wal','-shm'):Path(temp+suffix).unlink(missing_ok=True)
    return {'verified':True,'articles':expected}


def backup(db,directory,now,retention=15):
    directory.mkdir(parents=True,exist_ok=True,mode=0o700)
    directory.chmod(0o700)
    stamp=datetime.fromtimestamp(now,timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    target=directory/f'anime-{stamp}-{secrets.token_hex(4)}.db'
    fd,temp=tempfile.mkstemp(prefix='.snapshot-',suffix='.db',dir=directory);os.close(fd)
    try:
        with closing(sqlite3.connect(temp)) as destination:
            db.backup(destination)
            destination.execute('PRAGMA journal_mode=DELETE')
        result=verify_backup(Path(temp))
        os.replace(temp,target);target.chmod(0o600)
    finally:
        for suffix in ('','-wal','-shm'):Path(temp+suffix).unlink(missing_ok=True)
    db.execute('INSERT INTO anime_ops_backups VALUES (?,?,?,?)',(target.name,now,now,target.stat().st_size))
    for path in directory.glob('anime-*.db'):
        if path!=target and path.stat().st_mtime<now-retention*86400:path.unlink()
    db.execute('DELETE FROM anime_ops_backups WHERE created_at<?',(now-retention*86400,))
    db.commit()
    return {'filename':target.name,'bytes':target.stat().st_size,**result}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=['backup','verify-backup','monitor','configure-slack','notify-test'])
    parser.add_argument('--db',type=Path,default=Path('/root/rss-pipeline/anime.db'))
    parser.add_argument('--env-file',type=Path,default=Path('/root/.config/anime-rss/env'))
    parser.add_argument('--backup-dir',type=Path,default=DEFAULT_BACKUPS)
    parser.add_argument('--file',type=Path)
    args=parser.parse_args()
    from .adapters.sqlite_anime import connect
    from .anime_env import load_env
    load_env(args.env_file)
    if args.command=='configure-slack':
        try:anime_alerts.prompt_configure(args.env_file)
        except (ValueError,EOFError):
            print(json.dumps({'error':'invalid_slack_webhook_or_missing_input'}));raise SystemExit(2) from None
        return
    if args.command=='notify-test':
        status=anime_alerts.deliver([{'event':'test','key':'integration_test','severity':'info','detail':{}}])
        print(json.dumps({'delivery':status}))
        if status!='sent':raise SystemExit(1)
        return
    if args.command=='verify-backup':
        if not args.file:parser.error('--file is required')
        print(json.dumps(verify_backup(args.file)));return
    args.db.parent.mkdir(parents=True,exist_ok=True)
    with args.db.with_suffix('.ops-'+args.command+'.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            print(json.dumps({'skipped':'already_running'}));return
        with closing(connect(args.db)) as db:
            if args.command=='monitor':report=monitor(db,int(time.time()))
            else:
                start_run(db,'backup',int(time.time()))
                try:
                    report=backup(db,args.backup_dir,int(time.time()),15)
                    finish_run(db,'backup',{'backup':report},int(time.time()))
                except Exception:
                    finish_run(db,'backup',{'error':'backup_failed'},int(time.time()),'failed')
                    print(json.dumps({'error':'backup_failed'}));raise SystemExit(1) from None
            print(json.dumps(report,ensure_ascii=False))


if __name__=='__main__':main()
