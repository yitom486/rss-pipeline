"""Python → installed SDK → offline native process. All homes and tools are test-only."""
import json
import os
import shutil
import threading

import pytest

from rss_pipeline import config
from rss_pipeline.clients import acp_bridge
from rss_pipeline.clients.codex import AppServer, CodexError


CODEX = r'''
import {createInterface} from 'node:readline'
import {appendFileSync} from 'node:fs'
const send = msg => console.log(JSON.stringify({jsonrpc:'2.0', ...msg}))
const done = (id,result) => send({id,result})
const notify = (method,params) => send({method,params})
const threadId = 'thread-a'
const turnId = 'turn-1'
const complete = status => notify('turn/completed',{threadId,turn:{id:turnId,status}})
appendFileSync('calls',JSON.stringify({args:process.argv.slice(2), secret:process.env.TELEGRAM_BOT_TOKEN})+'\n')
for await (const line of createInterface({input:process.stdin})) {
  const {method,params,id,result}=JSON.parse(line)
  appendFileSync('calls',JSON.stringify({method,params})+'\n')
  switch(method) {
    case 'initialize': done(id,{serverInfo:{name:'fake',version:'0.1'}}); break
    case 'initialized': break
    case 'model/list': done(id,{data:[{id:'local',model:'local'}],nextCursor:null});break
    case 'account/read': done(id,{requiresOpenaiAuth:false});break
    case 'thread/start': done(id,{thread:{id:threadId}}); break
    case 'thread/resume':
      if(params.threadId!==threadId) send({id,error:{code:-32000,message:'sensitive'}})
      else done(id,{thread:{id:threadId}})
      break
    case 'turn/start':
      done(id,{turn:{id:turnId}})
      for (const n of [1,1,2]) {
        const last = {inputTokens:10, cachedInputTokens:4, outputTokens:2, totalTokens:12, reasoningOutputTokens:1}
        const total = Object.fromEntries(Object.entries(last).map(([key,v])=>[key,v*n]))
        notify('thread/tokenUsage/updated',{threadId,turnId,tokenUsage:{last,total}})
      }
      if(params.input[0].text!=='cancel') send({method:'item/tool/call',id:55,params:{threadId,turnId,tool:'news_read_url',arguments:{url:'https://example.org'}}})
      break
    case 'turn/interrupt': done(id,{});complete('interrupted');break
    default:
      if(id===55 && result?.success) {
        notify('item/agentMessage/delta',{threadId:'other',turnId,delta:'wrong'})
        notify('item/agentMessage/delta',{threadId,turnId,delta:'ok'})
        complete('completed')
      } else if(id!=null) done(id,{})
  }
}
'''


@pytest.fixture
def codex(tmp_path, monkeypatch, request):
    bun = shutil.which('bun')
    assert bun
    binary = tmp_path/'codex'
    binary.write_text(f'#!{bun}\n'+CODEX)
    binary.chmod(0o700)
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('CODEX_HOME', str(tmp_path/'.codex'))
    monkeypatch.setenv('PATH', str(tmp_path)+os.pathsep+os.environ['PATH'])
    monkeypatch.setenv('TELEGRAM_BOT_TOKEN', 'never-pass')
    monkeypatch.setattr(config, 'CODEX_BIN', str(binary))
    monkeypatch.setattr(config, 'CODEX_CWD', str(tmp_path))
    monkeypatch.setenv('TECH_ACP_TRANSPORT', getattr(request, 'param', 'sdk'))
    tools = []
    api = AppServer(tool_handler=lambda *args: tools.append(args) or {'material':'source'})
    try:
        yield api, tools, lambda: [json.loads(r) for r in (tmp_path/'calls').read_text().splitlines()]
    finally:
        api.close()


def test_native_tools_and_thread_recovery(codex):
    api, tools, calls = codex
    assert api.sdk_version == '0.4.9'
    assert api.request('model/list')['data'][0]['id'] == 'local'
    spec = [{'name':'news_read_url','inputSchema':{'type':'object'}}]
    thread = api.create_thread(spec, ephemeral=True, model='local')['thread']['id']
    assert api.resume_thread(thread)['thread']['id'] == thread
    assert list(api.turn(thread, 'run', timeout=5, output_schema={'type':'object'})) == ['ok']
    assert tools == [(thread, 'news_read_url', {'url':'https://example.org'})]
    with pytest.raises(CodexError) as error:
        api.resume_thread('missing')
    assert 'sensitive' not in str(error.value)
    rows = calls()
    assert 'secret' not in rows[0] and 'features.shell_tool=false' in rows[0]['args']
    created, = [r['params'] for r in rows if r.get('method')=='thread/start']
    assert created['dynamicTools'] == spec and created['sandbox'] == 'read-only'
    assert next(r for r in rows if r.get('method')=='turn/start')['params']['outputSchema'] == {'type':'object'}


@pytest.mark.parametrize('codex', ['sdk', 'direct'], indirect=True)
def test_native_interrupt(codex):
    api, _, calls = codex
    thread = api.create_thread()['thread']['id']
    stop = threading.Event()
    stop.set()
    assert list(api.turn(thread, 'cancel', cancel_event=stop, timeout=5)) == []
    assert len([r for r in calls() if r.get('method')=='turn/interrupt']) == 1


def test_explicit_rollback_and_bad_config(monkeypatch):
    monkeypatch.setenv('TECH_ACP_TRANSPORT', 'direct')
    assert acp_bridge.command('tech', ['agent']) == ['agent']
    monkeypatch.setenv('TECH_ACP_TRANSPORT', 'typo')
    with pytest.raises(ValueError):
        acp_bridge.command('tech', ['agent'])


def test_sdk_turn_usage_deduplicates_total_snapshots(codex):
    api, _, _ = codex
    thread = api.create_thread()['thread']['id']
    events = list(api.turn(thread, 'run', timeout=5, emit_activity=True))
    cost, = [e for e in events if isinstance(e, dict) and e['event'] == 'token_usage']
    assert '输入 12，缓存读取 8，输出 4' in cost['message']


def test_missing_sdk_does_not_start_direct_transport(monkeypatch):
    monkeypatch.setenv('TECH_ACP_TRANSPORT', 'sdk')
    monkeypatch.setattr(acp_bridge, 'installed_version', lambda: None)
    assert not acp_bridge.preview('tech')['installed']
    with pytest.raises(RuntimeError, match='ACP SDK unavailable'):
        acp_bridge.command('tech', ['agent'])


@pytest.mark.parametrize('mode', ['sdk', 'direct'])
def test_anime_native_editor_is_ephemeral_and_separate(tmp_path, monkeypatch, mode):
    from rss_pipeline import anime_ai, news_plan
    monkeypatch.setenv('ANIME_AI_BACKEND', 'http')
    original = anime_ai.provider_key()
    monkeypatch.setenv('ANIME_AI_BACKEND', 'codex-native')
    monkeypatch.setenv('ANIME_CODEX_MODEL', 'editor')
    monkeypatch.setenv('ANIME_ACP_TRANSPORT', mode)
    monkeypatch.setenv('TECH_ACP_TRANSPORT', 'invalid')
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('CODEX_HOME', str(tmp_path))
    monkeypatch.setenv('ANIME_SITE_WEBHOOK_TOKEN', 'private')
    binary = tmp_path/'fake-codex'
    code = CODEX.replace("'calls'", "process.env.HOME+'/calls'").replace(
        'process.env.TELEGRAM_BOT_TOKEN', 'process.env.ANIME_SITE_WEBHOOK_TOKEN').replace(
        "if(params.input[0].text!=='cancel')", """if (params.input[0].text.startsWith('{')) {
          notify('item/agentMessage/delta',{threadId,turnId,delta:JSON.parse(params.input[0].text).answer})
          complete('completed')
        } else if(params.input[0].text!=='cancel')""")
    binary.write_text(f"#!{shutil.which('bun')}\n"+code)
    binary.chmod(0o700)
    monkeypatch.setenv('ANIME_CODEX_BIN', str(binary))
    assert original != anime_ai.provider_key()
    assert news_plan.preview('anime')['agent']['transport'] == mode
    result, usage, model = anime_ai.request_json(None, '编辑', {'answer':'{"title":"标题","_acp_sources":[1]}'}, 'test')
    assert result == {'title':'标题'} and model == 'editor'
    assert usage.get('acpClientVersion') == ('0.4.9' if mode == 'sdk' else None)
    rows = [json.loads(r) for r in (tmp_path/'calls').read_text().splitlines()]
    assert 'secret' not in rows[0]
    start, = [r['params'] for r in rows if r.get('method') == 'thread/start']
    assert start['ephemeral'] and start['sandbox']=='read-only' and not os.path.exists(start['cwd'])
    assert 'dynamicTools' not in start and '编辑' in start['developerInstructions']
    turn, = [r['params'] for r in rows if r.get('method') == 'turn/start']
    assert [i['type'] for i in turn['input']] == ['text']
    with pytest.raises(anime_ai.AIError, match='AI_invalid_JSON'):
        anime_ai.request_json(None, '编辑', {'answer':'invalid'}, 'test')


def test_bad_backend_never_falls_through_to_http(monkeypatch):
    from rss_pipeline import anime_ai
    monkeypatch.setenv('ANIME_AI_BACKEND', 'typo')
    with pytest.raises(anime_ai.AIError, match='AI_unknown_backend'):
        anime_ai.request_json(None, '', {}, 'test')
