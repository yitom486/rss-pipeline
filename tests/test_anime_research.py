import json
import time

import httpx
import pytest

from rss_pipeline import anime, anime_research
from rss_pipeline.anime_ai import AIError, request_json


def item(now):
    return dict(id='x'*64,title='「架空の作品」続編制作決定',excerpt='シリーズ構成の新情報',
                source='test',channel='anime',language='ja',url='https://example.org/news',
                published_at=now,input_scope='article')


def answer(data):
    return httpx.Response(200,json={'status':'completed','output':[{'content':[{'type':'output_text','text':json.dumps(data,ensure_ascii=False)}]}]})


def test_deepseek_high_uses_existing_go_endpoint(monkeypatch):
    for key in ['ANIME_MODEL','ANIME_REASONING','OPENCODE_BASE_URL']:
        monkeypatch.delenv(key,raising=False)
    monkeypatch.setenv('OPENCODE_API_KEY','test-only')
    def handler(req):
        payload=json.loads(req.content)
        assert str(req.url)=='https://opencode.ai/inference/go/openai/v1/responses'
        assert payload['model']=='deepseek-v4.1-flash' and payload['reasoning']['effort']=='high'
        return answer({'ok':True})
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert request_json(client,'instructions',{},'test')[0]=={'ok':True}


def test_exact_title_matching_and_cache(tmp_path):
    now=int(time.time());calls=[]
    def handler(req):
        calls.append(req)
        return httpx.Response(200,json={'data':[
            {'id':1,'name':'架空の作品 第2期','name_cn':'架空作品 第二季'},
            {'id':2,'name':'架空の作品','name_cn':'架空作品'}]})
    with anime.connect(tmp_path/'names.db') as db,httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result=anime_research.conventional_name(db,client,'架空の作品',now)
        assert result['names'][0]['translated']=='架空作品' and result['names'][0]['match']=='exact'
        assert result['names'][0]['authority']=='community'
        assert result['names'][0]['url']=='https://bgm.tv/subject/2'
        assert anime_research.conventional_name(db,client,'架空の作品',now+100)==result
        assert len(calls)==1


def test_ambiguous_names_are_not_guessed(tmp_path):
    def handler(req):
        return httpx.Response(200,json={'data':[{'id':1,'name':'作品','name_cn':'译名甲'},
                                                 {'id':2,'name':'作品','name_cn':'译名乙'}]})
    with anime.connect(tmp_path/'ambiguous.db') as db,httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result=anime_research.conventional_name(db,client,'作品',int(time.time()))
    assert result=={'status':'ambiguous','names':[]}


def test_search_sse_and_negative_cache(tmp_path):
    calls=[]
    def handler(req):
        calls.append(req)
        if len(calls)==1:
            text='Title: 术语说明\nURL: https://example.org/glossary\nHighlights:\n系列构成是剧本统筹。'
            frame={'jsonrpc':'2.0','id':1,'result':{'content':[{'type':'text','text':text}]}}
            return httpx.Response(200,headers={'content-type':'text/event-stream'},text='event: message\ndata: '+json.dumps(frame)+'\n\n')
        return httpx.Response(429)
    now=int(time.time())
    with anime.connect(tmp_path/'search.db') as db,httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result=anime_research.web_search(db,client,'系列构成',now)
        assert result['results'][0]['url']=='https://example.org/glossary'
        assert anime_research.web_search(db,client,'系列构成',now+1)==result
        assert anime_research.web_search(db,client,'另一术语',now)['status']=='unavailable'
        anime_research.web_search(db,client,'另一术语',now+1)
        assert len(calls)==2


def test_gather_reuses_names_and_rejects_private_search_results(tmp_path,monkeypatch):
    now=int(time.time());value=item(now)
    monkeypatch.setattr(anime_research,'plan',lambda *args:({'works':['架空の作品'],
        'queries':[{'query':'系列构成','anchor':'シリーズ構成','purpose':'term'}]}, {},'test'))
    monkeypatch.setattr(anime_research,'conventional_name',lambda *args:{'status':'ok','names':[
        {'original':'架空の作品','translated':'架空作品','url':'https://bgm.tv/subject/2','authority':'community','match':'exact'}]})
    monkeypatch.setattr(anime_research,'web_search',lambda *args:{'status':'ok','results':[
        {'title':'Bad','url':'http://127.0.0.1/private','text':'internal'},
        {'title':'术语说明','url':'https://example.org/glossary','text':'检索摘要'}]})
    calls=[]
    def fetch(client,url):
        calls.append(url)
        if '127.0.0.1' in url:raise ValueError('private')
        return ('<article>'+('可核对的术语说明。'*30)+'</article>').encode()
    with anime.connect(tmp_path/'gather.db') as db,httpx.Client() as client:
        bundle=anime_research.gather(db,client,value,'正文',now,fetch)
        assert len(bundle['names'])==1 and len(bundle['sources'])==1
        assert bundle['sources'][0]['access']=='page_text'
        assert bundle['sources'][0]['source_id']=='R1'
        assert anime_research.gather(db,client,value,'正文',now+1,fetch)==bundle
        assert len(calls)==2


def test_verified_common_name_is_used_and_models_are_not_rendered(tmp_path,monkeypatch):
    monkeypatch.setenv('OPENCODE_API_KEY','test-only')
    now=int(time.time());value=item(now)
    value['research']={'works':['架空の作品'],'names':[{'original':'架空の作品','translated':'架空作品',
        'source_id':'N1','url':'https://bgm.tv/subject/2','authority':'community'}],'sources':[]}
    data={'title_zh':'《架空の作品》续作确定','summary':'《架空の作品》发布新消息。\n\n目前只公布了制作决定。',
          'background':'','analysis':'尚未公布播出时间，现在还无法据此判断何时开播。','sources_used':[], 'name_choices':[]}
    with httpx.Client(transport=httpx.MockTransport(lambda req:answer(data))) as client:
        result,usage,model=anime.enrich(client,value,'正文','article')
    assert result['title_zh']=='《架空作品》续作确定'
    assert result['references'][0]['url']=='https://bgm.tv/subject/2'
    row={**value,'result':json.dumps(result,ensure_ascii=False),'model':'private-model-name','processed_at':now}
    body=anime.body_html(row)
    assert '背景与解读' in body and '参考资料' in body and '常用译名参考' in body
    assert 'private-model-name' not in body and 'AI 生成' not in body and '模型：' not in body
    assert '</p><p>目前只公布' in body


@pytest.mark.parametrize('bad', ['unknown_source','unverified_name'])
def test_unknown_fact_sources_rejected_but_editorial_name_translation_allowed(monkeypatch,bad):
    monkeypatch.setenv('OPENCODE_API_KEY','test-only')
    value=item(int(time.time()))
    value['research']={'works':['架空の作品'],'names':[], 'sources':[
        {'source_id':'R1','url':'https://example.org/1','title':'作品资料','text':'原文资料里只有架空作品这个名字'}]}
    data=dict(title_zh='标题',summary='摘要',background='',analysis='',sources_used=[],name_choices=[])
    if bad=='unknown_source':data['sources_used']=['R999']
    else:data['name_choices']=[{'original':'架空の作品','translated':'作品的自然直译','source_id':'R1'}]
    with httpx.Client(transport=httpx.MockTransport(lambda req:answer(data))) as client:
        if bad=='unknown_source':
            with pytest.raises(AIError):anime.enrich(client,value,'正文','article')
        else:
            result,_,_=anime.enrich(client,value,'正文','article')
            assert result['name_choices'][0]['verification']=='editorial_translation'
            assert result['references']==[]


def test_chinese_event_list_does_not_trigger_irrelevant_research(tmp_path):
    now=int(time.time());value={**item(now),'channel':'events','input_scope':'event_listing'}
    with anime.connect(tmp_path/'events.db') as db,httpx.Client(transport=httpx.MockTransport(
        lambda req:pytest.fail('No model or search call is needed for a Chinese event listing'))) as client:
        assert anime_research.gather(db,client,value,'场馆与时间',now,lambda *args:None)['status']=='not_needed'


@pytest.mark.parametrize('text',['作为AI，我认为这部作品值得期待。','模型：deepseek-v4.1-flash',
                               'AI认为这次更新很重要。','AI 认为这次更新很重要。','模型认为需要观察。',
                               '本文内容由 AI 生成。','本次解读由 DeepSeek 提供。'])
def test_identity_boilerplate_is_not_published(monkeypatch,text):
    monkeypatch.setenv('OPENCODE_API_KEY','test-only')
    data=dict(title_zh='标题',summary='摘要',background='',analysis=text)
    with httpx.Client(transport=httpx.MockTransport(lambda req:answer(data))) as client:
        with pytest.raises(AIError,match='AI_invalid_reader_voice'):
            anime.enrich(client,item(int(time.time())),'正文','article')


def test_english_original_and_punctuation_alias_use_verified_chinese_name(monkeypatch):
    monkeypatch.setenv('OPENCODE_API_KEY','test-only')
    value=item(int(time.time()))
    value['title']='Cyberpunk: Edgerunners 2 announces production'
    value['research']={'works':[], 'names':[], 'sources':[{'source_id':'R1',
        'url':'https://example.org/official','title':'官方资料','text':'赛博朋克：边缘行者 2 已公布制作决定。'}]}
    data=dict(title_zh='赛博朋克：边缘行者 2 公布制作决定',summary='制作决定已公布。',
        background='',analysis='',sources_used=['R1'],name_choices=[{
            'original':'Cyberpunk Edgerunners 2','translated':'赛博朋克：边缘行者 2','source_id':'R1'}])
    with httpx.Client(transport=httpx.MockTransport(lambda req:answer(data))) as client:
        result,_,_=anime.enrich(client,value,'原始报道','article')
    assert result['name_choices'][0]['translated']=='赛博朋克：边缘行者 2'


def test_retry_after_is_honored_without_exposing_response(monkeypatch):
    monkeypatch.setenv('OPENCODE_API_KEY','test-only')
    with httpx.Client(transport=httpx.MockTransport(lambda req:httpx.Response(429,
            headers={'Retry-After':'180'},json={'error':{'message':'private details'}}))) as client:
        with pytest.raises(AIError) as caught:request_json(client,'test',{},'test')
    assert str(caught.value)=='AI_HTTP_429' and caught.value.retry_after==180
