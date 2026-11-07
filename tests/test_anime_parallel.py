import json
import threading
import time

import pytest

from rss_pipeline import anime
from rss_pipeline.anime_ai import AIError


@pytest.mark.parametrize('fail_one',[False,True])
def test_three_lanes_use_private_connections_and_save_each_article_once(tmp_path,monkeypatch,fail_one):
    monkeypatch.setenv('ANIME_INTAKE_MODE','push')
    monkeypatch.delenv('ANIME_SITE_WEBHOOK_URL',raising=False)
    monkeypatch.setattr(anime.anime_research,'gather',lambda *args:{'names':[],'sources':[]})
    now=int(time.time());barrier=threading.Barrier(3);lock=threading.Lock()
    calls=[];threads=set();active=0;maximum=0
    def enrich(client,item,material,scope):
        nonlocal active,maximum
        with lock:
            calls.append(item['id']);threads.add(threading.get_ident());active+=1;maximum=max(maximum,active)
        try:
            barrier.wait(timeout=10)
            if fail_one and item['url'].endswith('/0'):raise AIError('AI_invalid_name_choice')
            return ({'title_zh':item['title'],'summary':'完整摘要','background':'背景','analysis':'解读'}, {},'unchanged-model')
        finally:
            with lock:active-=1
    monkeypatch.setattr(anime,'enrich',enrich)
    with anime.connect(tmp_path/'parallel.db') as db:
        anime.ingest(db,[dict(source='上游',channel='events' if i%2 else 'anime',title=f'标题{i}',
            url=f'https://source.example.org/{i}',excerpt='完整原稿',published_at=now) for i in range(6)],now,15)
        db.execute("UPDATE anime_articles SET intake_mode='push'");db.commit()
        result=anime.process_parallel(db,6,now)
        assert result=={'processed':5 if fail_one else 6,'failed':int(fail_one)}
        assert maximum==3 and len(threads)==3 and len(calls)==len(set(calls))==6
        assert db.execute('SELECT count(*) FROM anime_site_outbox').fetchone()[0]==result['processed']
        if fail_one:
            failed=db.execute('SELECT * FROM anime_articles WHERE result IS NULL').fetchone()
            assert failed['last_error']=='AI_invalid_name_choice' and failed['next_retry']>now


def test_global_cooldown_prevents_queued_lanes_starting_more_model_requests(tmp_path,monkeypatch):
    monkeypatch.setenv('ANIME_INTAKE_MODE','push');monkeypatch.delenv('ANIME_SITE_WEBHOOK_URL',raising=False)
    monkeypatch.setattr(anime.anime_research,'gather',lambda *args:{'names':[],'sources':[]})
    now=int(time.time());barrier=threading.Barrier(3);cooling=threading.Event();calls=[]
    original=anime.record_backoff
    def record(*args):
        result=original(*args);cooling.set();return result
    monkeypatch.setattr(anime,'record_backoff',record)
    def enrich(client,item,*args):
        calls.append(item['id']);barrier.wait(timeout=10)
        if item['id']==min(calls):raise AIError('AI_HTTP_429',120)
        assert cooling.wait(10)
        return ({'title_zh':'标题','summary':'摘要','background':'','analysis':''},{},'same')
    monkeypatch.setattr(anime,'enrich',enrich)
    with anime.connect(tmp_path/'cooldown.db') as db:
        anime.ingest(db,[dict(source='上游',channel='events',title='标题',url=f'https://example.org/{i}',
            excerpt='原稿',published_at=now) for i in range(6)],now,15)
        db.execute("UPDATE anime_articles SET intake_mode='push'");db.commit()
        result=anime.process_parallel(db,6,now)
        assert len(calls)==3 and result['processed']==2 and result['failed']==1
        assert result['deferred_until']>=now+120


def test_drain_keeps_refilling_lanes_past_batch_limit_while_one_article_is_slow(tmp_path,monkeypatch):
    monkeypatch.setenv('ANIME_INTAKE_MODE','push');monkeypatch.delenv('ANIME_SITE_WEBHOOK_URL',raising=False)
    monkeypatch.setattr(anime.anime_research,'gather',lambda *args:{'names':[],'sources':[]})
    now=int(time.time());released=threading.Event();lock=threading.Lock();calls=[]
    with anime.connect(tmp_path/'drain.db') as db:
        anime.ingest(db,[dict(source='上游',channel='events',title='标题',url=f'https://example.org/{i}',
            excerpt='原稿',published_at=now) for i in range(9)],now,15)
        db.execute("UPDATE anime_articles SET intake_mode='push'");db.commit()
        slow=anime.generation_queue(db,1,now)[0]['id']
        def enrich(client,item,*args):
            with lock:
                calls.append(item['id'])
                if len(calls)>=5:released.set()
            if item['id']==slow:assert released.wait(10)
            return ({'title_zh':'标题','summary':'摘要','background':'','analysis':''},{},'same')
        monkeypatch.setattr(anime,'enrich',enrich)
        result=anime.process_parallel(db,1,now,drain=True)
        assert result=={'processed':9,'failed':0,'stopReason':'queue_empty'}
        assert len(calls)==len(set(calls))==9
        assert db.execute('SELECT count(*) FROM anime_site_outbox').fetchone()[0]==9


def test_processing_stops_after_three_total_attempts_and_preserves_failure_history(tmp_path,monkeypatch):
    from rss_pipeline import anime_ops
    import httpx
    monkeypatch.setenv('ANIME_INTAKE_MODE','push');monkeypatch.delenv('ANIME_SITE_WEBHOOK_URL',raising=False)
    monkeypatch.setattr(anime.anime_research,'gather',lambda *args:{'names':[],'sources':[]})
    calls=[]
    def fail(*args):calls.append(1);raise AIError('AI_unverified_name_choice')
    monkeypatch.setattr(anime,'enrich',fail);now=int(time.time())
    with anime.connect(tmp_path/'archive.db') as db,httpx.Client() as client:
        anime.ingest(db,[dict(source='上游',channel='events',title='标题',url='https://example.org/one',excerpt='待排查原稿',published_at=now)],now,15)
        db.execute("UPDATE anime_articles SET intake_mode='push'");db.commit()
        for attempt in range(1,4):
            assert anime.process(db,client,1,now)['failed']==1
            row=db.execute('SELECT * FROM anime_articles').fetchone()
            assert row['attempts']==attempt and row['excerpt']=='待排查原稿'
            now=row['next_retry'] or now+1
        assert row['archived_at'] is not None and row['result'] is None
        assert anime.process(db,client,1,now+86400)=={'processed':0,'failed':0}
        assert len(calls)==3
        assert [r['attempt'] for r in db.execute('SELECT * FROM anime_failure_log ORDER BY id')]==[1,2,3]
        queue=anime_ops.metrics(db,int(time.time()))['queue']
        assert queue['pending']==0 and queue['retrying']==0 and queue['archived']==1


def test_historical_exhausted_jobs_archived_once_without_another_model_call(tmp_path):
    now=int(time.time())
    with anime.connect(tmp_path/'legacy.db') as db:
        anime.ingest(db,[dict(source='上游',channel='events',title='标题',url='https://example.org/old',excerpt='原稿',published_at=now)],now,15)
        db.execute("UPDATE anime_articles SET attempts=7,last_error='AI_HTTP_429',intake_mode='push'");db.commit()
        assert anime.archive_exhausted(db,now)==1
        assert anime.archive_exhausted(db,now+1)==0
        assert db.execute('SELECT attempts FROM anime_articles').fetchone()[0]==7
        assert db.execute('SELECT count(*) FROM anime_failure_log').fetchone()[0]==1


def test_failed_article_waits_from_completion_and_rejoins_behind_waiting_articles(tmp_path,monkeypatch):
    monkeypatch.setenv('ANIME_INTAKE_MODE','push')
    now=int(time.time())
    with anime.connect(tmp_path/'fair.db') as db:
        anime.ingest(db,[dict(source='上游',channel='events',title='标题',url=f'https://example.org/{i}',
            excerpt='原稿',published_at=now) for i in range(3)],now,15)
        db.execute("UPDATE anime_articles SET intake_mode='push'");db.commit()
        first=anime.generation_queue(db,3,now)[0]['id']
        monkeypatch.setattr(anime.time,'time',lambda:now+100)
        assert anime.record_processing_failure(db,first,'AI_invalid_output',now)
        row=db.execute('SELECT * FROM anime_articles WHERE id=?',(first,)).fetchone()
        assert row['next_retry']==now+130 and row['attempts']==1
        assert first not in [r['id'] for r in anime.generation_queue(db,3,now+129)]
        assert [r['id'] for r in anime.generation_queue(db,3,now+130)][-1]==first


def test_drain_retries_without_blocking_following_jobs_and_archives_on_third_failure(tmp_path,monkeypatch):
    monkeypatch.setenv('ANIME_INTAKE_MODE','push');monkeypatch.delenv('ANIME_SITE_WEBHOOK_URL',raising=False)
    monkeypatch.setattr(anime.anime_research,'gather',lambda *args:{'names':[],'sources':[]})
    # Use a shorter interval only in this test; production's 30 seconds is checked above.
    monkeypatch.setattr(anime.anime_retry,'RETRY_SECONDS',1)
    now=int(time.time());calls=[]
    with anime.connect(tmp_path/'continue.db') as db:
        anime.ingest(db,[dict(source='上游',channel='events',title='标题',url=f'https://example.org/{i}',
            excerpt='原稿',published_at=now) for i in range(5)],now,15)
        db.execute("UPDATE anime_articles SET intake_mode='push'");db.commit()
        first=anime.generation_queue(db,1,now)[0]['id']
        def enrich(client,item,*args):
            calls.append(item['id'])
            if item['id']==first:raise AIError('AI_invalid_output')
            return ({'title_zh':'标题','summary':'摘要','background':'','analysis':''},{},'same')
        monkeypatch.setattr(anime,'enrich',enrich)
        result=anime.process_parallel(db,1,now,workers=1,drain=True)
        assert result=={'processed':4,'failed':3,'stopReason':'queue_empty'}
        assert calls[0]==first and first not in calls[1:5] and calls[5:]==[first,first]
        row=db.execute('SELECT * FROM anime_articles WHERE id=?',(first,)).fetchone()
        assert row['archived_at'] and row['attempts']==3
