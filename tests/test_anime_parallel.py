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
