import io
import json
import os
from pathlib import Path
import sqlite3
import time
from email.message import Message

import httpx
import pytest

from rss_pipeline import anime,anime_ops,anime_ingest


def raw_batch(now):
    stamp=anime.datetime.fromtimestamp(now,anime.timezone.utc).isoformat()
    return {'batchId':'ops-batch','items':[{'id':str(i),'channel':'anime',
        'source':{'name':'测试来源','url':f'https://example.org/news/{i}'},
        'publishedAt':stamp,'fetchedAt':stamp,'titleOriginal':f'测试原文{i}',
        'language':'ja','contentText':'来源正文。'*40} for i in range(5)]}


def test_verified_backup_restores_committed_wal_and_rotates_only_managed_files(tmp_path):
    now=int(time.time());folder=tmp_path/'backups';folder.mkdir()
    expired=folder/'anime-old.db';expired.write_bytes(b'old')
    os.utime(expired,(now-16*86400,now-16*86400))
    unrelated=folder/'manual.db';unrelated.write_bytes(b'manual')
    os.utime(unrelated,(now-16*86400,now-16*86400))
    with anime.connect(tmp_path/'live.db') as db:
        db.execute('PRAGMA wal_autocheckpoint=0')
        anime_ingest.accept(db,raw_batch(now),now,15)
        backup=anime_ops.backup(db,folder,now)
        path=folder/backup['filename']
        assert backup['verified'] and backup['articles']==5
        assert path.stat().st_mode & 0o777==0o600
        with sqlite3.connect(path) as restored:
            assert restored.execute('SELECT count(*) FROM anime_articles').fetchone()[0]==5
            assert restored.execute('SELECT count(*) FROM anime_ingest_batches').fetchone()[0]==1
        assert not expired.exists() and unrelated.exists()
        assert not list(folder.glob('.restore-check-*')) and not list(folder.glob('.snapshot-*'))


def test_backup_validation_failure_does_not_replace_or_rotate_good_backups(tmp_path,monkeypatch):
    now=int(time.time());folder=tmp_path/'backups';folder.mkdir()
    old=folder/'anime-old.db';old.write_bytes(b'keep')
    os.utime(old,(now-16*86400,now-16*86400))
    def fail(path):raise ValueError('restore_verification_failed')
    monkeypatch.setattr(anime_ops,'verify_backup',fail)
    with anime.connect(tmp_path/'live.db') as db:
        with pytest.raises(ValueError):anime_ops.backup(db,folder,now)
        assert old.read_bytes()==b'keep'
        assert db.execute('SELECT count(*) FROM anime_ops_backups').fetchone()[0]==0
        assert list(folder.iterdir())==[old]


def test_push_batch_status_ignores_old_editorial_decisions(tmp_path):
    now=int(time.time())
    with anime.connect(tmp_path/'status.db') as db:
        receipt=anime_ingest.accept(db,raw_batch(now),now,15)
        ids=[i['articleId'] for i in receipt['items']]
        db.execute('UPDATE anime_articles SET result=?,processed_at=? WHERE id=?',('{}',now,ids[0]))
        for identity,decision in [(ids[1],'skip'),(ids[2],'hold'),(ids[3],'publish')]:
            db.execute('INSERT INTO anime_editorial_reviews(article_id,decision,score,reason,reviewed_at) VALUES (?,?,80,?,?)',(identity,decision,'审核理由',now))
        db.execute("UPDATE anime_articles SET last_error='AI_HTTP_429',next_retry=? WHERE id=?",(now+300,ids[3]));db.commit()
        status=anime_ops.batch_status(db,'ops-batch',now,15)
        assert status['counts']=={'published':1,'queued':3,'retry_pending':1}
        assert anime_ops.metrics(db,now)['queue']['pending']==4
        assert not status['settled'] and not status['allPublished']
        assert anime_ops.batch_status(db,'missing',now,15) is None
        assert anime_ops.batch_status(db,'ops-batch',now+16*86400,15) is None


def test_archived_batch_and_live_worker_heartbeat_are_visible(tmp_path):
    now=int(time.time())
    with anime.connect(tmp_path/'archived-status.db') as db:
        anime_ingest.accept(db,raw_batch(now),now,15)
        db.execute("UPDATE anime_articles SET attempts=3,last_error='AI_invalid_name_choice'");db.commit()
        anime.archive_exhausted(db,now)
        status=anime_ops.batch_status(db,'ops-batch',now,15)
        assert status['counts']=={'archived_failed':5} and status['settled'] and not status['allPublished']
        anime_ops.start_run(db,'worker',now-4000)
        anime_ops.heartbeat(db,{'processed':12,'failed':1},now)
        snapshot=anime_ops.metrics(db,now)
        assert snapshot['worker']['progress']=={'processed':12,'failed':1}
        assert 'worker_stale' not in anime_ops.evaluate(snapshot,now,now)
        assert 'archived_failures' in anime_ops.evaluate(snapshot,now,now)


def test_alert_delivery_does_not_retry_same_incident_more_than_three_times(tmp_path,monkeypatch):
    monkeypatch.setenv('ANIME_ALERT_WEBHOOK','https://example.org/private-hook')
    calls=[]
    monkeypatch.setattr(anime_ops.anime_alerts,'deliver',lambda *args:(calls.append(1) or 'delivery_failed'))
    now=int(time.time())
    with anime.connect(tmp_path/'three-alerts.db') as db:
        anime_ingest.accept(db,raw_batch(now),now,15)
        db.execute("UPDATE anime_articles SET last_error='AI_invalid_name_choice'");db.commit()
        for i in range(5):anime_ops.monitor(db,now+i*300)
        assert len(calls)==3
        row=db.execute('SELECT * FROM anime_alert_attempts').fetchone()
        assert row['attempts']==3 and row['archived_at'] is not None


def test_fifteen_day_cleanup_removes_raw_results_receipts_and_versions(tmp_path):
    now=int(time.time())
    with anime.connect(tmp_path/'retention.db') as db:
        for days in (14,16):
            row=dict(source='测试',channel='anime',title='标题',excerpt='原稿',url=f'https://example.org/{days}',published_at=now-days*86400)
            anime.ingest(db,[row],now-days*86400,30)
            db.execute('INSERT INTO anime_ingest_batches VALUES (?,?,?,?)',(str(days),'hash',now-days*86400,'{}'))
        db.commit()
        anime.prune(db,now,15)
        assert [r[0] for r in db.execute('SELECT url FROM anime_articles')]==['https://example.org/14']
        assert [r[0] for r in db.execute('SELECT batch_id FROM anime_ingest_batches')]==['14']
        assert len(anime.feed_rows(db,now,15))==0  # unpublished rows do not leak into RSS


def test_monitor_deduplicates_alerts_and_reports_recovery_without_sending(tmp_path,monkeypatch,capsys):
    now=int(time.time())
    monkeypatch.setenv('ANIME_INTAKE_MODE','push');monkeypatch.delenv('ANIME_ALERT_WEBHOOK',raising=False)
    with anime.connect(tmp_path/'monitor.db') as db:
        anime_ingest.accept(db,raw_batch(now-7200),now-7200,15)
        db.execute("UPDATE anime_articles SET last_error='AI_HTTP_429'");db.commit()
        first=anime_ops.monitor(db,now)
        assert {x['key'] for x in first['events']}=={'queue_backlog','processing_failures'}
        assert first['delivery']=='not_configured'
        assert anime_ops.monitor(db,now+300)['events']==[]
        db.execute("UPDATE anime_articles SET result='{}',last_error=NULL");db.commit()
        resolved=anime_ops.monitor(db,now+600)
        assert resolved['active']==0 and all(e['event']=='resolved' for e in resolved['events'])
        assert anime_ops.monitor(db,now+900)['events']==[]
        assert 'AI_HTTP_429' not in capsys.readouterr().out  # counters, not payloads


def test_monitor_reports_stale_worker_and_backup(tmp_path):
    now=int(time.time())
    with anime.connect(tmp_path/'stale.db') as db:
        anime_ops.start_run(db,'worker',now-4000)
        db.execute('INSERT INTO anime_ops_backups VALUES (?,?,?,?)',('old.db',now-100000,now-100000,1));db.commit()
        snapshot=anime_ops.metrics(db,now)
        problems=anime_ops.evaluate(snapshot,now,now)
        assert {'worker_stale','backup_stale'}<=set(problems)


def test_webhook_failure_retries_and_never_logs_secret_url_or_token(tmp_path,monkeypatch,capsys):
    now=int(time.time());calls=[]
    monkeypatch.setenv('ANIME_ALERT_WEBHOOK','https://alerts.example.org/private-url-token')
    monkeypatch.setenv('ANIME_ALERT_WEBHOOK_TOKEN','private-header-token')
    from rss_pipeline import material
    monkeypatch.setattr(material,'_public_url',lambda url:None)
    def handler(req):
        calls.append(req)
        assert req.headers['Authorization']=='Bearer private-header-token'
        return httpx.Response(503 if len(calls)==1 else 204)
    with anime.connect(tmp_path/'delivery.db') as db,httpx.Client(transport=httpx.MockTransport(handler)) as client:
        anime_ops.start_run(db,'worker',now-4000)
        assert anime_ops.monitor(db,now,client)['delivery']=='failed'
        assert anime_ops.monitor(db,now+300,client)['delivery']=='sent'
        assert anime_ops.monitor(db,now+600,client)['delivery']=='idle'
        assert len(calls)==2
        output=capsys.readouterr().out
        assert 'private-url-token' not in output and 'private-header-token' not in output


def test_worker_exception_and_partial_failures_are_observable(tmp_path):
    now=int(time.time())
    with anime.connect(tmp_path/'worker.db') as db:
        with pytest.raises(ValueError):
            with anime_ops.track_worker(db,{}):raise ValueError('raw secret not recorded')
        row=db.execute("SELECT * FROM anime_ops_runs WHERE name='worker'").fetchone()
        assert row['status']=='failed' and 'raw secret' not in row['report']
        with anime_ops.track_worker(db,{'processed':1,'failed':0,'editorial':{'failed':2}}):pass
        assert db.execute("SELECT status FROM anime_ops_runs WHERE name='worker'").fetchone()[0]=='degraded'


def get_request(path,tmp_path,token):
    Handler=anime.make_handler(tmp_path/'http.db','https://feeds.example.org',15)
    h=Handler.__new__(Handler);h.path=path;h.headers=Message();h.headers['Authorization']='Bearer '+token
    h.wfile=io.BytesIO();statuses=[]
    h.send_response=statuses.append;h.send_header=lambda *args:None;h.end_headers=lambda:None
    h.do_GET()
    return statuses[0],json.loads(h.wfile.getvalue())


def test_status_and_ops_endpoints_require_auth_and_do_not_write(tmp_path,monkeypatch):
    monkeypatch.setenv('ANIME_INGEST_TOKEN','test-only')
    now=int(time.time())
    with anime.connect(tmp_path/'http.db') as db:anime_ingest.accept(db,raw_batch(now),now,15)
    assert get_request('/feeds/ingest/status?batchId=ops-batch',tmp_path,'wrong')[0]==401
    assert get_request('/feeds/ops',tmp_path,'wrong')[0]==401
    status,data=get_request('/feeds/ingest/status?batchId=ops-batch',tmp_path,'test-only')
    assert status==200 and data['counts']['queued']==5
    assert get_request('/feeds/ingest/status',tmp_path,'test-only')[0]==422
    assert get_request('/feeds/ingest/status?batchId=missing',tmp_path,'test-only')[0]==404
    status,data=get_request('/feeds/ops',tmp_path,'test-only')
    assert status==200 and data['retentionDays']==15
    with sqlite3.connect(tmp_path/'http.db') as db:
        assert db.execute('SELECT count(*) FROM anime_ops_monitor').fetchone()[0]==0


def test_takeover_queue_age_uses_actual_push_receipt_not_old_local_discovery(tmp_path,monkeypatch):
    now=int(time.time());monkeypatch.setenv('ANIME_INTAKE_MODE','push')
    with anime.connect(tmp_path/'takeover.db') as db:
        anime.ingest(db,[dict(source='旧本机源',title='旧标题',excerpt='摘要',channel='anime',url='https://example.org/news/0',published_at=now-7200)],now-7200,30)
        payload=raw_batch(now);payload['items']=payload['items'][:1]
        anime_ingest.accept(db,payload,now,15)
        queue=anime_ops.metrics(db,now+300)['queue']
        assert queue['oldestAgeSeconds']==300 and queue['oldestReceivedAt']==now
        assert 'queue_backlog' not in anime_ops.evaluate(anime_ops.metrics(db,now+300),now+300,now)
