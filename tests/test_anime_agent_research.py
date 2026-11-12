import json
import time
import asyncio

import httpx

from rss_pipeline import anime,anime_acp,anime_research_tools


def test_acp_article_is_given_to_agent_once_without_separate_planning(tmp_path,monkeypatch):
    monkeypatch.setenv('ANIME_AI_BACKEND','acp')
    monkeypatch.setenv('ANIME_INTAKE_MODE','push')
    monkeypatch.delenv('ANIME_SITE_WEBHOOK_URL',raising=False)
    def forbidden(*args,**kwargs):raise AssertionError('separate research planning was called')
    monkeypatch.setattr(anime.anime_research,'gather',forbidden)
    calls=[]
    def request(client,instructions,payload,key,max_output_tokens):
        calls.append((payload['channel'],key))
        return ({'title_zh':'测试','summary':'摘要','background':'','analysis':'',
                 'sources_used':[],'web_sources_used':[],'name_choices':[],'_acp_sources':[]}, {}, 'deepseek-v4.1-flash')
    monkeypatch.setattr(anime,'request_json',request)
    now=int(time.time())
    with anime.connect(tmp_path/'offline.db') as db,httpx.Client() as client:
        anime.ingest(db,[{'source':'test','channel':'anime','title':'测试','url':'https://example.org/news',
                          'excerpt':'原稿','published_at':now,'material':'原稿','input_scope':'article'}],now,15)
        db.execute("update anime_articles set intake_mode='push'");db.commit()
        assert anime.process(db,client,1,now)['processed']==1
        assert len(calls)==1 and calls[0][0]=='anime'


def test_agent_tool_results_become_observed_evidence(tmp_path):
    acp=anime_acp.ACPProcess(tmp_path,{})
    payload={'kind':'read','status':'ok','sources':[{'url':'https://example.org/source',
              'title':'Source','text':'Verified text','access':'page_text'}]}
    active={'tools':{'1':{'status':'completed','content':[{'type':'content','content':
        {'type':'text','text':json.dumps(payload)}}]}}}
    result=acp.sources(active)
    assert len(result)==1 and result[0]['url']=='https://example.org/source'
    assert result[0]['text']=='Verified text' and result[0]['access']=='page_text'


def test_research_tool_requires_known_bounded_arguments():
    for name,args in [('search',{'query':''}),('name',{'title':'x'*151}),('read',{'url':'x','extra':'x'})]:
        try:anime_research_tools.lookup(name,args)
        except ValueError:pass
        else:raise AssertionError('invalid input accepted')


def test_startup_waits_for_the_current_process_tool_connection(tmp_path,monkeypatch):
    async def run():
        monkeypatch.setenv('ANIME_RESEARCH_REQUIRED','1')
        log=tmp_path/'data/opencode/log/opencode.log';log.parent.mkdir(parents=True)
        log.write_text('message="mcp connected" server=anime_research tools=3\n')
        acp=anime_acp.ACPProcess(tmp_path,{'XDG_DATA_HOME':str(tmp_path/'data')})
        acp.log_offset=log.stat().st_size
        pending=asyncio.create_task(acp.wait_research_ready())
        await asyncio.sleep(.25)
        assert not pending.done()
        with log.open('a') as f:f.write('message="mcp connected" server=anime_research tools=3\n')
        await asyncio.wait_for(pending,2)
        assert acp.research_ready
    asyncio.run(run())
