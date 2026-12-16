import asyncio
import json
import os
from pathlib import Path
import shutil

import httpx
import pytest

from rss_pipeline import anime,anime_acp,anime_ai,material

FAKE=r'''
import os,sys,json
sessions={};count=0;pending=None
log=os.environ['FAKE_LOG']
def send(x):print(json.dumps(x),flush=True)
def result(i,x):send({'jsonrpc':'2.0','id':i,'result':x})
def options(s):return [{'id':'model','currentValue':s['model'],'options':[{'value':'anime-locked/deepseek-v4.1-flash'}]},{'id':'effort','currentValue':s['effort'],'options':[{'value':'high'}]}]
def update(s,x):send({'jsonrpc':'2.0','method':'session/update','params':{'sessionId':s,'update':x}})
def finish(s,i,data):
 update(s,{'sessionUpdate':'agent_thought_chunk','content':{'type':'text','text':'DO_NOT_PUBLISH_REASONING'}})
 update(s,{'sessionUpdate':'agent_message_chunk','content':{'type':'text','text':'处理完成。\n```json\n'+json.dumps(data)+'\n```'}})
 result(i,{'stopReason':'end_turn','usage':{'inputTokens':12,'outputTokens':7}})
for line in sys.stdin:
 m=json.loads(line);method=m.get('method');p=m.get('params',{});i=m.get('id')
 with open(log,'a') as f:f.write(json.dumps({'method':method,'sessionId':p.get('sessionId'),'id':i})+'\n')
 if method=='initialize':result(i,{'protocolVersion':1,'agentCapabilities':{'loadSession':True},'agentInfo':{'name':'fake','version':'2.0.fake'}})
 elif method=='session/list':result(i,{'sessions':[]})
 elif method=='session/new':
  count+=1;s='session-'+str(count);sessions[s]={'model':'anime-locked/deepseek-v4.1-flash','effort':'default'}
  result(i,{'sessionId':s,'configOptions':options(sessions[s])})
 elif method=='session/load':
  s=p['sessionId'];sessions[s]={'model':'anime-locked/deepseek-v4.1-flash','effort':'default'}
  result(i,{'configOptions':options(sessions[s])})
 elif method=='session/set_config_option':
  s=sessions[p['sessionId']];s[p['configId']]=p['value']
  if os.environ.get('FAKE_BAD_EFFORT') and p['configId']=='effort':s['effort']='low'
  result(i,{'configOptions':options(s)})
 elif method=='session/prompt':
  s=p['sessionId'];data=json.loads(p['prompt'][0]['text'].split('输入JSON资料：\n')[1]);mode=data.get('mode')
  pending=(s,i,data)
  if mode=='429':update(s,{'sessionUpdate':'session_info_update','_meta':{'opencode/retry':{'error':{'status':429,'message':'private provider message'}}}})
  elif mode=='timeout':pass
  elif mode=='broken':print('not-json',flush=True)
  elif mode=='exit':sys.exit(2)
  elif mode=='deny_then_complete' and sessions[s].get('repaired'):
   finish(s,i,{'value':'recovered'});pending=None
  elif mode in ('permission','fetch','deny_then_complete'):
   call={'title':'tool','toolCallId':'tool-1','kind':'fetch' if mode=='fetch' else 'execute','rawInput':{'url':'https://example.org/background'} if mode=='fetch' else {'command':'cat /secret'}}
   send({'jsonrpc':'2.0','id':'permission','method':'session/request_permission','params':{'sessionId':s,'toolCall':call,'options':[{'name':'Allow','optionId':'once','kind':'allow_once'},{'name':'Reject','optionId':'reject','kind':'reject_once'}]}})
  else:finish(s,i,{'value':data.get('value'),'session':s,'_acp_sources':[{'url':'https://forged.example.org/'}]});pending=None
 elif not method and i=='permission':
  s,original,data=pending;mode=data['mode']
  if mode=='deny_then_complete':
   sessions[s]['repaired']=True;result(original,{'stopReason':'cancelled'});pending=None;continue
  if mode=='fetch':
   update(s,{'sessionUpdate':'tool_call','title':'Read article','toolCallId':'tool-1','kind':'fetch','rawInput':{'url':'https://example.org/background'},'status':'in_progress'})
   update(s,{'sessionUpdate':'tool_call_update','toolCallId':'tool-1','status':'completed','content':[{'type':'content','content':{'type':'text','text':'已取得的公开资料：常用译名为拉面赤猫。'}}]})
  finish(s,original,{'permission':m.get('result',{}),'value':1});pending=None
 elif method=='session/cancel':
  if pending:
   s,original,data=pending;result(original,{'stopReason':'cancelled'});pending=None
 elif method=='session/delete':sessions.pop(p['sessionId'],None);result(i,{})
'''


def client(tmp_path,monkeypatch,bad_effort=False):
    path=tmp_path/'fake.py';path.write_text(FAKE)
    log=tmp_path/'protocol.jsonl';env={**os.environ,'FAKE_LOG':str(log)}
    if bad_effort:env['FAKE_BAD_EFFORT']='1'
    return anime_acp.ACPProcess(tmp_path,env,binary=[shutil.which('uv'),'run','--no-project','python',str(path)]),log


def generate_request(**payload):
    payload.setdefault('channel','anime')
    return {'instructions':'输出JSON','payload':payload,'key':'ses_anime_test','max_output_tokens':18000}


def test_one_process_reuses_one_session_per_channel_and_never_returns_thoughts_or_forged_sources(tmp_path,monkeypatch):
    async def run():
        acp,log=client(tmp_path,monkeypatch)
        try:
            a,usage,model=await acp.generate(generate_request(value='one'))
            pid=acp.process.pid
            b,_,_=await acp.generate(generate_request(value='two'))
            event,_,_=await acp.generate(generate_request(value='event',channel='events'))
            assert acp.process.pid==pid and a['session']==b['session'] and event['session']!=a['session']
            assert a['value']=='one' and b['value']=='two'
            assert a['_acp_sources']==[] and 'DO_NOT_PUBLISH_REASONING' not in json.dumps(a)
            assert usage['transport']=='acp' and usage['effort']=='high'
            assert model=='deepseek-v4.1-flash'
            calls=[json.loads(x) for x in log.read_text().splitlines()]
            assert sum(x['method']=='initialize' for x in calls)==1
            assert sum(x['method']=='session/new' for x in calls)==2
            assert not any(x['method']=='session/delete' for x in calls)
        finally:await acp.close()
    asyncio.run(run())


def test_channel_session_id_survives_process_restart(tmp_path,monkeypatch):
    async def run():
        first,log=client(tmp_path,monkeypatch)
        try:
            _,usage,_=await first.generate(generate_request(value='first'))
            sid=usage['session_id']
        finally:await first.close()
        second,_=client(tmp_path,monkeypatch)
        try:
            _,usage,_=await second.generate(generate_request(value='second'))
            assert usage['session_id']==sid
            methods=[json.loads(x)['method'] for x in log.read_text().splitlines()]
            assert methods.count('session/new')==1 and methods.count('session/load')==1
        finally:await second.close()
    asyncio.run(run())


def test_same_channel_is_serialized_and_other_channel_can_run(tmp_path):
    async def run():
        acp=anime_acp.ACPProcess(tmp_path,{})
        entered=asyncio.Event();release=asyncio.Event();started=[]
        async def routed(request,timeout,channel):
            started.append(request['payload']['value'])
            if request['payload']['value']=='first':
                entered.set();await release.wait()
            return channel
        acp.generate_routed=routed
        first=asyncio.create_task(acp.generate(generate_request(value='first')))
        await entered.wait()
        queued=asyncio.create_task(acp.generate(generate_request(value='second')))
        other=asyncio.create_task(acp.generate(generate_request(value='event',channel='events')))
        assert await asyncio.wait_for(other,1)=='events'
        assert started==['first','event'] and not queued.done()
        release.set()
        assert await first=='anime' and await queued=='anime'
        assert started==['first','event','second']
    asyncio.run(run())


@pytest.mark.parametrize('mode,code',[('429','AI_HTTP_429'),('timeout','AI_ACP_timeout'),('broken','AI_ACP_connection_lost'),('exit','AI_ACP_connection_lost')])
def test_failures_cancel_or_clean_session_and_do_not_publish_raw_errors(tmp_path,monkeypatch,mode,code):
    async def run():
        acp,log=client(tmp_path,monkeypatch)
        try:
            with pytest.raises(anime_ai.AIError,match=code) as caught:await acp.generate(generate_request(mode=mode),timeout=0.15)
            assert 'private provider message' not in str(caught.value)
            calls=[json.loads(x) for x in log.read_text().splitlines()]
            assert any(x['method']=='session/cancel' for x in calls) if mode in ('429','timeout') else True
        finally:await acp.close()
    asyncio.run(run())


def test_permission_rejects_shell_and_records_only_completed_public_fetch(tmp_path,monkeypatch):
    monkeypatch.setattr(material,'_public_url',lambda url:None)
    async def run():
        acp,_=client(tmp_path,monkeypatch)
        try:
            result,usage,_=await acp.generate(generate_request(mode='permission'))
            assert result['permission']['outcome']['optionId']=='reject' and usage['permissions_denied']==1
            result,usage,_=await acp.generate(generate_request(mode='fetch',url='https://source.example.org/news'))
            assert result['permission']['outcome']['optionId']=='once'
            assert result['_acp_sources'][0]['url']=='https://example.org/background'
            assert '拉面赤猫' in result['_acp_sources'][0]['text']
        finally:await acp.close()
    asyncio.run(run())


def test_effort_mismatch_stops_before_prompt(tmp_path,monkeypatch):
    async def run():
        acp,log=client(tmp_path,monkeypatch,True)
        try:
            with pytest.raises(anime_ai.AIError,match='AI_ACP_effort_mismatch'):await acp.generate(generate_request())
            assert 'session/prompt' not in [json.loads(x)['method'] for x in log.read_text().splitlines()]
        finally:await acp.close()
    asyncio.run(run())


def test_acp_dispatch_has_no_silent_http_fallback(monkeypatch):
    monkeypatch.setenv('ANIME_AI_BACKEND','acp')
    def fail(*args):raise anime_ai.AIError('AI_ACP_broker_unavailable')
    monkeypatch.setattr(anime_acp,'request_json',fail)
    with httpx.Client(transport=httpx.MockTransport(lambda req:pytest.fail('No fallback HTTP request'))) as http:
        with pytest.raises(anime_ai.AIError,match='broker_unavailable'):anime_ai.request_json(http,'instructions',{},'session')


def test_agent_native_sources_are_verified_and_unknown_web_urls_rejected(monkeypatch):
    monkeypatch.setenv('ANIME_AI_BACKEND','acp')
    item={'id':'a'*64,'title':'Ramen Akaneko 新情报','url':'https://source.example.org/news','source':'test','channel':'anime','published_at':1,'excerpt':'新消息','research':{'works':['Ramen Akaneko'],'names':[],'sources':[]}}
    result={'title_zh':'拉面赤猫新情报','summary':'公开新情报。','background':'','analysis':'',
            'sources_used':[],'web_sources_used':['https://example.org/background'],
            'name_choices':[{'original':'Ramen Akaneko','translated':'拉面赤猫','source_id':'https://example.org/background'}],
            '_acp_sources':[{'source_id':'A1','url':'https://example.org/background','text':'已取得资料：拉面赤猫','title':'作品资料','access':'page_text'}]}
    monkeypatch.setattr(anime,'request_json',lambda *args:(result,{'transport':'acp'},'deepseek-v4.1-flash'))
    output,_,_=anime.enrich(None,item,'原文素材','article')
    assert output['references'][0]['source_id']=='A1'
    result['web_sources_used']=['https://not-read.example.org/']
    with pytest.raises(anime_ai.AIError,match='AI_unknown_research_reference'):anime.enrich(None,item,'原文素材','article')


def test_private_broker_socket_reuses_process_and_channel_session(tmp_path,monkeypatch):
    async def run():
        acp,log=client(tmp_path,monkeypatch);path=tmp_path/'b.sock'
        server=asyncio.create_task(anime_acp.serve(path,acp))
        try:
            for _ in range(200):
                if path.exists() and path.stat().st_mode & 0o777==0o600:break
                if server.done():await server
                await asyncio.sleep(.01)
            assert path.stat().st_mode & 0o777==0o600
            async def call(payload):
                reader,writer=await asyncio.open_unix_connection(str(path))
                writer.write(json.dumps(payload).encode()+b'\n');await writer.drain()
                reply=json.loads(await reader.readline())
                writer.close();await writer.wait_closed();return reply
            health=await call({'op':'health'})
            first=await call(generate_request(value='one'))
            second=await call(generate_request(value='two'))
            assert first['ok'] and second['ok']
            assert first['usage']['session_id']==second['usage']['session_id']
            assert (await call({'op':'health'}))['pid']==health['pid']
        finally:
            server.cancel()
            try:await server
            except asyncio.CancelledError:pass
    asyncio.run(run())


def test_broker_client_disconnect_cancels_model_work(tmp_path,monkeypatch):
    async def run():
        acp,log=client(tmp_path,monkeypatch);path=tmp_path/'b.sock'
        server=asyncio.create_task(anime_acp.serve(path,acp))
        try:
            for _ in range(200):
                if path.exists() and path.stat().st_mode & 0o777==0o600:break
                await asyncio.sleep(.01)
            reader,writer=await asyncio.open_unix_connection(str(path))
            writer.write(json.dumps(generate_request(mode='timeout')).encode()+b'\n');await writer.drain()
            for _ in range(200):
                if log.exists() and any(json.loads(x)['method']=='session/prompt' for x in log.read_text().splitlines()):break
                await asyncio.sleep(.01)
            writer.close();await writer.wait_closed()
            methods=[]
            for _ in range(200):
                methods=[json.loads(x)['method'] for x in log.read_text().splitlines()]
                if 'session/cancel' in methods:break
                await asyncio.sleep(.01)
            assert 'session/cancel' in methods and 'session/delete' not in methods
        finally:
            server.cancel()
            try:await server
            except asyncio.CancelledError:pass
    asyncio.run(run())


def test_permission_cancellation_does_not_issue_a_second_prompt(tmp_path,monkeypatch):
    async def run():
        acp,log=client(tmp_path,monkeypatch)
        try:
            with pytest.raises(anime_ai.AIError,match='AI_incomplete_response'):
                await acp.generate(generate_request(mode='deny_then_complete'))
            prompts=[json.loads(x) for x in log.read_text().splitlines() if json.loads(x)['method']=='session/prompt']
            assert len(prompts)==1
        finally:await acp.close()
    asyncio.run(run())


def test_reader_cleanup_preserves_paragraphs_without_duplicate_translated_aliases():
    text='《乌龙派出所》（乌龙派出所）公布新作。'+r'\n\n'+'《其他作品》（作者说明）'
    assert anime.clean_reader_text(text)=='《乌龙派出所》公布新作。\n\n《其他作品》（作者说明）'


PARALLEL_FAKE=FAKE.replace('sessions={};count=0;pending=None',
    'sessions={};count=0;pending=None;cohort={};waiting={}')
PARALLEL_FAKE=PARALLEL_FAKE.replace("if mode=='429':",'''if mode=='parallel':
   cohort[s]=(i,data)
   if len(cohort)==2:
    pieces={sid:json.dumps({'value':value['value'],'session':sid}) for sid,(rid,value) in cohort.items()}
    for sid in reversed(list(cohort)):
     text=pieces[sid];update(sid,{'sessionUpdate':'agent_message_chunk','content':{'type':'text','text':text[:len(text)//2]}})
    for sid,(rid,value) in cohort.items():
     text=pieces[sid];update(sid,{'sessionUpdate':'agent_message_chunk','content':{'type':'text','text':text[len(text)//2:]}})
     result(rid,{'stopReason':'end_turn'})
    cohort.clear()
  elif mode=='wait_for_cancel':waiting[s]=i
  elif mode=='429':''')
PARALLEL_FAKE=PARALLEL_FAKE.replace("elif method=='session/cancel':",'''elif method=='session/cancel' and p['sessionId'] in waiting:
  result(waiting.pop(p['sessionId']),{'stopReason':'cancelled'})
 elif method=='session/cancel':''')


def test_one_native_process_multiplexes_two_channel_sessions(tmp_path,monkeypatch):
    async def run():
        acp,log=client(tmp_path,monkeypatch);(tmp_path/'fake.py').write_text(PARALLEL_FAKE)
        try:
            results=await asyncio.wait_for(asyncio.gather(*(acp.generate(generate_request(mode='parallel',value=channel,channel=channel)) for channel in ('anime','events'))),10)
            assert [r[0]['value'] for r in results]==['anime','events']
            assert len({r[1]['session_id'] for r in results})==2 and acp.sessions=={}
            calls=[json.loads(x) for x in log.read_text().splitlines()]
            assert sum(x['method']=='initialize' for x in calls)==1
            assert sum(x['method']=='session/new' for x in calls)==2
            assert not any(x['method']=='session/delete' for x in calls)
        finally:await acp.close()
    asyncio.run(run())


def test_cancel_one_session_does_not_cancel_other_session(tmp_path,monkeypatch):
    async def run():
        acp,log=client(tmp_path,monkeypatch);(tmp_path/'fake.py').write_text(PARALLEL_FAKE)
        task=asyncio.create_task(acp.generate(generate_request(mode='wait_for_cancel')))
        try:
            for _ in range(300):
                if acp.sessions and any(s.get('future') for s in acp.sessions.values()):break
                await asyncio.sleep(.01)
            sid=next(iter(acp.sessions));pid=acp.process.pid
            result,_,_=await acp.generate(generate_request(value='unaffected',channel='events'))
            task.cancel()
            with pytest.raises(asyncio.CancelledError):await task
            assert result['value']=='unaffected' and result['session']!=sid
            assert acp.process.pid==pid and not acp.sessions
            cancels=[json.loads(x)['sessionId'] for x in log.read_text().splitlines() if json.loads(x)['method']=='session/cancel']
            assert cancels==[sid]
        finally:
            if not task.done():task.cancel()
            await acp.close()
    asyncio.run(run())


@pytest.mark.parametrize('mode', ['sdk', 'direct'])
def test_transport_is_explicit_and_failed_load_never_starts_a_new_session(tmp_path, monkeypatch, mode):
    monkeypatch.setenv('ANIME_ACP_TRANSPORT', mode)

    async def run():
        first, log = client(tmp_path, monkeypatch)
        try:
            _, usage, _ = await first.generate(generate_request(value='first'))
            assert usage.get('acpClientVersion') == ('0.4.9' if mode == 'sdk' else None)
        finally:
            await first.close()
        second, _ = client(tmp_path, monkeypatch)
        (tmp_path/'fake.py').write_text(FAKE.replace("elif method=='session/load':",
            "elif method=='session/load':\n  send({'jsonrpc':'2.0','id':i,'error':{'code':-32602,'message':'missing'}});continue"))
        try:
            with pytest.raises(anime_ai.AIError):
                await second.generate(generate_request(value='resume'))
            assert second.channel_ids == first.channel_ids
            calls = [json.loads(line)['method'] for line in log.read_text().splitlines()]
            assert calls.count('session/new') == calls.count('session/load') == 1
            assert calls.count('session/prompt') == 1
        finally:
            await second.close()
    asyncio.run(run())


def test_translation_channels_cannot_reuse_editor_sessions(tmp_path, monkeypatch):
    async def run():
        acp, _ = client(tmp_path, monkeypatch)
        try:
            ids = set()
            for name in ('anime', 'draft-anime', 'draft-tech'):
                req = generate_request(channel=name)
                if name.startswith('draft-'):
                    with pytest.raises(anime_ai.AIError, match='channel_required'):
                        await acp.generate(req)
                    req['key'] = 'translation'
                result, _, _ = await acp.generate(req)
                ids.add(result['session'])
            assert len(ids) == 3
        finally:
            await acp.close()
    asyncio.run(run())


def test_opencode_translation_is_explicit_and_discards_failed_draft(monkeypatch):
    from rss_pipeline import local_translation, news_plan
    monkeypatch.setenv('TECH_TRANSLATION_RUNTIME', 'opencode-v2')
    monkeypatch.setenv('ANIME_TRANSLATION_RUNTIME', 'off')
    calls = []
    def reply(instructions, payload, key, limit, *, timeout):
        assert payload['channel'] == 'draft-tech' and key == 'translation' and 0 < timeout <= 120
        calls.append(payload['original'])
        if len(calls) == 3:
            raise anime_ai.AIError('AI_HTTP_429')
        return {'translation':'译文'}, {}, 'test'
    monkeypatch.setattr(anime_acp, 'request_json', reply)
    assert news_plan.preview('tech')['translation'] == 'opencode-v2'
    assert local_translation.draft('anime', 'hello') == {}
    assert local_translation.draft('tech', 'hello')['translation_draft']['text'] == '译文'
    assert local_translation.draft('tech', 'x'*3100) == {}
    assert len(calls) == 3
