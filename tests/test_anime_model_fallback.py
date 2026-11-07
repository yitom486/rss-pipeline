import asyncio
import json
import time
from pathlib import Path

import httpx
import pytest

from rss_pipeline import anime,anime_acp
from rss_pipeline.anime_ai import AIError

FALLBACK='muse-spark-1.3-contributor'


def router(tmp_path,monkeypatch):
    monkeypatch.setenv('ANIME_FALLBACK_MODEL',FALLBACK)
    monkeypatch.setenv('ANIME_MODEL_ROUTING_STATE',str(tmp_path/'routing.json'))
    return anime_acp.ACPProcess(tmp_path,{})


def test_429_switches_next_attempt_without_hidden_extra_inference_and_survives_restart(tmp_path,monkeypatch):
    async def run():
        acp=router(tmp_path,monkeypatch);calls=[]
        async def once(request,timeout,model):
            calls.append(model)
            if model==acp.model:raise AIError('AI_HTTP_429',1800)
            return {'ok':True},{'effort':'high'},model
        acp.generate_once=once
        with pytest.raises(AIError,match='primary_429_fallback_ready'):await acp.generate({})
        assert calls==[acp.model] and acp.primary_until>=int(time.time())+1799
        restored=router(tmp_path,monkeypatch);restored.generate_once=once
        result,usage,model=await restored.generate({})
        assert result['ok'] and model==FALLBACK and usage['routing']=='fallback'
        assert calls==[acp.model,FALLBACK] and acp.model=='deepseek-v4.1-flash'
        assert (tmp_path/'routing.json').stat().st_mode & 0o777==0o600
    asyncio.run(run())


def test_non_rate_error_does_not_switch_models(tmp_path,monkeypatch):
    async def run():
        acp=router(tmp_path,monkeypatch)
        async def once(*args):raise AIError('AI_invalid_JSON')
        acp.generate_once=once
        with pytest.raises(AIError,match='invalid_JSON'):await acp.generate({})
        assert acp.primary_until==0
    asyncio.run(run())


def test_fallback_rate_limit_cools_both_without_ping_pong(tmp_path,monkeypatch):
    async def run():
        acp=router(tmp_path,monkeypatch);acp.primary_until=int(time.time())+900;calls=[]
        async def once(request,timeout,model):calls.append(model);raise AIError('AI_HTTP_429',300)
        acp.generate_once=once
        with pytest.raises(AIError,match='HTTP_429'):await acp.generate({})
        with pytest.raises(AIError,match='models_cooling_down'):await acp.generate({})
        assert calls==[FALLBACK]
    asyncio.run(run())


def test_only_one_primary_recovery_probe_and_other_sessions_keep_fallback(tmp_path,monkeypatch):
    async def run():
        acp=router(tmp_path,monkeypatch);acp.primary_until=int(time.time())-1
        entered=asyncio.Event();release=asyncio.Event();calls=[]
        async def once(request,timeout,model):
            calls.append(model)
            if model==acp.model:entered.set();await release.wait()
            return {'ok':True},{},model
        acp.generate_once=once
        first=asyncio.create_task(acp.generate({}));await entered.wait()
        a,b=await asyncio.gather(acp.generate({}),acp.generate({}))
        assert a[2]==b[2]==FALLBACK
        release.set();await first
        assert calls.count(acp.model)==1 and acp.primary_until==0 and not acp.probing_primary
    asyncio.run(run())


def test_inflight_old_primary_success_cannot_cancel_new_failover(tmp_path,monkeypatch):
    async def run():
        acp=router(tmp_path,monkeypatch);entered=asyncio.Event();release=asyncio.Event()
        async def once(request,timeout,model):
            if request.get('fail'):raise AIError('AI_HTTP_429')
            entered.set();await release.wait();return {},{},model
        acp.generate_once=once
        old=asyncio.create_task(acp.generate({}));await entered.wait()
        with pytest.raises(AIError):await acp.generate({'fail':True})
        until=acp.primary_until;release.set();await old
        assert acp.primary_until==until
    asyncio.run(run())


def test_failover_request_counts_once_and_model_cooldown_does_not_consume_an_attempt(tmp_path,monkeypatch):
    monkeypatch.setenv('ANIME_INTAKE_MODE','push');monkeypatch.delenv('ANIME_SITE_WEBHOOK_URL',raising=False)
    monkeypatch.setattr(anime.anime_research,'gather',lambda *args:{'names':[],'sources':[]})
    now=int(time.time());calls=[]
    def enrich(*args):
        calls.append(1)
        if len(calls)==1:raise AIError('AI_primary_429_fallback_ready',1)
        return {'title_zh':'标题','summary':'摘要','background':'','analysis':''},{'effort':'high'},FALLBACK
    monkeypatch.setattr(anime,'enrich',enrich)
    with anime.connect(tmp_path/'budget.db') as db,httpx.Client() as client:
        anime.ingest(db,[dict(source='上游',channel='anime',title='原文',url='https://example.org/one',excerpt='原稿',published_at=now)],now,15)
        db.execute("UPDATE anime_articles SET intake_mode='push'");db.commit()
        assert anime.process(db,client,1,now)['failed']==1
        row=db.execute('SELECT * FROM anime_articles').fetchone()
        assert row['attempts']==1 and row['next_retry']>=now+30
        assert anime.process(db,client,1,row['next_retry'])['processed']==1
        assert db.execute('SELECT model,attempts FROM anime_articles').fetchone()['model']==FALLBACK
        db.execute('UPDATE anime_articles SET result=NULL,attempts=0,next_retry=0');db.commit()
        def cooling(*args):raise AIError('AI_models_cooling_down',120)
        monkeypatch.setattr(anime,'enrich',cooling)
        assert anime.process(db,client,1,now+3)['deferred_until']>now
        assert db.execute('SELECT attempts FROM anime_articles').fetchone()[0]==0
