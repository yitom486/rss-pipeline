import copy
import json
import time

import httpx
import pytest

from rss_pipeline import anime,anime_rich,anime_media,anime_site,anime_ingest
from rss_pipeline.anime_ai import AIError


def example():
    now=int(time.time());url='https://cdn.example.org/story.jpg'
    pictures=[{'id':'visual','url':url,'alt':'新视觉图','captionOriginal':'新ビジュアル','creditOriginal':'© 原作・製作委員会'},
              {'url':'https://cdn.example.org/facebook.png','alt':'Facebook'},
              {'url':'https://cdn.example.org/no-context.jpg'},
              {'url':'https://cdn.example.org/advert.jpg','alt':'广告','origin':'advertisement'},
              {'url':'https://fbcdn.example.org/photo.jpg','captionOriginal':'本編場面写真'},
              {'url':'https://cdn.example.org/tiny.png','alt':'装饰','width':20}]
    upstream={'contentText':'原文事实','contentStatus':'full','version':1,'imageUrls':pictures,
              'contentBlocks':[{'type':'paragraph','text':'官方公布新视觉图。'},
                               {'type':'image','imageId':'visual'},
                               {'type':'paragraph','text':'同时公布上映安排。'}]}
    blocks=[{'type':'heading','text':'新视觉与上映安排'},
            {'type':'paragraph','text':'作品公布**新视觉图**，并说明后续安排。'},
            {'type':'image','image_id':anime_rich.image_id(url),'caption':'本次公布的新视觉图。'},
            {'type':'paragraph','text':'图片之后继续说明时间与制作信息。'},
            {'type':'list','ordered':False,'items':['原作信息','制作安排']},
            {'type':'table','headers':['项目','安排'],'rows':[['播出','2027年4月'],['地区','以公告为准']]}]
    result={'title_zh':'中文标题','summary':'作品公布新消息。同时公开后续安排。','background':'理解这次公布所需的背景。',
            'analysis':'本次说明明确了发布安排。','references':[],'body_blocks':blocks}
    return dict(id='a'*64,title='原始标题',url='https://source.example.org/news',source='报道媒体',
                channel='anime',language='ja',excerpt='原文简介',published_at=now,processed_at=now,first_seen=now,
                input_scope='article',images=json.dumps(pictures),upstream_data=json.dumps(upstream),
                result=json.dumps(result,ensure_ascii=False))


def test_image_candidates_drop_ui_and_unknown_images_preserve_evidence_and_cdn():
    pictures=anime_rich.candidates(example())
    assert len(pictures)==2
    assert pictures[0]['captionOriginal']=='新ビジュアル' and pictures[0]['creditOriginal'].startswith('©')
    assert pictures[0]['contextBefore']=='官方公布新视觉图。' and pictures[0]['sourcePosition']==1
    assert pictures[1]['url'].startswith('https://fbcdn.')


def test_markdown_and_rss_share_lead_body_inline_images_captions_and_tables():
    row=example();payload=anime_site.article_payload(row);md=payload['markdown'];markup=payload['html']
    assert md.startswith('> **资讯摘要**') and markup.startswith('<blockquote>')
    assert '**新视觉图**' in md and '<strong>新视觉图</strong>' in markup
    assert md.index('作品公布**')<md.index('![')<md.index('图片之后')<md.index('## 背景与解读')
    assert '| 项目 | 安排 |' in md and '<table>' in markup
    assert '<figcaption>本次公布的新视觉图。 · © 原作・製作委員会' in markup
    assert len(payload['images'])==1 and payload['coverUrl'].endswith('story.jpg')
    feed=anime.ET.fromstring(anime.render_feed([row],'anime','https://feed.example.org',15))
    item=feed.find('./channel/item')
    assert len(item.findall('{'+anime_media.MEDIA+'}content'))==1
    assert item.find('description').text==markup
    assert 'facebook.png' not in md and 'photo.jpg' not in md and 'no-context.jpg' not in markup


def test_rich_text_cannot_inject_html_or_arbitrary_markdown_image_links():
    row=example();result=json.loads(row['result'])
    result['body_blocks'][1]['text']='<script>alert(1)</script> ![诱导](javascript:alert(1)) **重点** `A*B`'
    row['result']=json.dumps(result)
    md,markup=anime_rich.render(row)
    assert '<script>' not in markup and '<script>' not in md
    assert '![诱导]' not in md and '<strong>重点</strong>' in markup and '`A*B`' in md


@pytest.mark.parametrize('bad',[
    [{'type':'image','image_id':'invented'}],
    [{'type':'table','headers':['A','B'],'rows':[['only-one']]}],
    [{'type':'raw_html','html':'<iframe></iframe>'}],
    [{'type':'heading','text':'没有正文'}],
])
def test_invalid_blocks_and_unknown_images_are_rejected(bad):
    with pytest.raises(AIError):anime_rich.validate(bad,anime_rich.candidates(example()))


def test_context_can_place_an_image_but_cannot_justify_invented_visual_caption():
    candidates=[{'id':'i','alt':'','captionOriginal':'','contextBefore':'原文谈及本次活动'}]
    blocks=anime_rich.validate([{'type':'paragraph','text':'活动安排。'},
        {'type':'image','image_id':'i','caption':'画面中的三位演员身穿红衣。'}],candidates)
    assert blocks[1]['caption']==''


def test_ingest_preserves_rich_metadata_and_partial_scope(tmp_path):
    row=example();raw=json.loads(row['upstream_data'])
    timestamp=anime.datetime.fromtimestamp(row['published_at'],anime.timezone.utc).isoformat()
    item={**raw,'id':'upstream','channel':'anime','source':{'name':row['source'],'url':row['url']},
          'titleOriginal':row['title'],'language':'ja','publishedAt':timestamp,'fetchedAt':timestamp,
          'contentStatus':'partial','coverUrl':'https://cdn.example.org/story.jpg'}
    with anime.connect(tmp_path/'rich-ingest.db') as db:
        anime_ingest.accept(db,{'batchId':'rich','items':[item]},row['published_at'],15)
        stored=db.execute('SELECT * FROM anime_articles').fetchone();images=json.loads(stored['images'])
        assert stored['input_scope']=='article_partial' and images[0]['id']=='visual'
        assert images[0]['creditOriginal'].startswith('©') and len(images)==6
        prepared=anime_rich.candidates(stored)
        assert prepared[0]['contextAfter']=='同时公布上映安排。'


def test_model_receives_image_evidence_and_body_voice_validation_applies(monkeypatch):
    row=example();result=json.loads(row['result']);seen=[]
    def reply(client,prompt,payload,*args):
        seen.append(payload);return copy.deepcopy(result),{},'unchanged-model'
    monkeypatch.setattr(anime,'request_json',reply)
    output,_,_=anime.enrich(None,row,'原文事实','article')
    assert output['body_blocks'] and seen[0]['image_candidates'][0]['captionOriginal']=='新ビジュアル'
    result['body_blocks'][1]['text']='AI认为这值得期待。'
    with pytest.raises(AIError,match='invalid_reader_voice'):anime.enrich(None,row,'原文事实','article')


def test_required_rich_body_cannot_silently_fall_back_to_summary(monkeypatch):
    monkeypatch.setenv('ANIME_RICH_REQUIRED','1');result=json.loads(example()['result']);result.pop('body_blocks')
    monkeypatch.setattr(anime,'request_json',lambda *args:(result,{},'same-model'))
    with pytest.raises(AIError,match='missing_article_body'):anime.enrich(None,example(),'原文事实','article')


def test_long_upstream_material_is_not_cut_at_old_thirty_thousand_character_limit(tmp_path,monkeypatch):
    monkeypatch.setenv('ANIME_INTAKE_MODE','push');monkeypatch.delenv('ANIME_SITE_WEBHOOK_URL',raising=False)
    monkeypatch.setattr(anime.anime_research,'gather',lambda *args:{'names':[],'sources':[]})
    material='原稿信息。'*7000+'文末必要的上映日期';now=int(time.time());seen=[]
    def enrich(client,item,text,scope):
        seen.append(text)
        return {'title_zh':'标题','summary':'导读','background':'','analysis':''},{},'same'
    monkeypatch.setattr(anime,'enrich',enrich)
    with anime.connect(tmp_path/'long.db') as db,httpx.Client() as client:
        anime.ingest(db,[dict(source='上游',channel='anime',title='标题',url='https://example.org/long',excerpt='简介',published_at=now)],now,15)
        db.execute("UPDATE anime_articles SET intake_mode='push',material=?,input_scope='article'",(material,));db.commit()
        assert anime.process(db,client,1,now)['processed']==1
        assert seen==[material] and len(seen[0])>30000
