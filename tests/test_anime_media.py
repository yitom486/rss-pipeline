import json
import time

import httpx
import pytest

from rss_pipeline import anime,anime_media,anime_web


def test_media_is_scoped_bounded_deduplicated_and_prefers_real_links():
    markup='''<meta property="og:image" content="https://cdn.example.org/cover.jpg">
    <img src="/unrelated.jpg"><article><img src="https://cdn.example.org/cover.jpg">
    <img src="/logo.png"><a href="/full.png"><img src="/thumb.png" alt="主视觉"></a>
    <img src="/placeholder.gif" data-src="/third.webp"><img src="/fourth.jpg"></article>'''
    images=anime_media.extract(markup,'https://example.org/news','Example')
    assert [x['url'] for x in images]==['https://cdn.example.org/cover.jpg','https://example.org/full.png','https://example.org/third.webp']
    assert images[0]['role']=='cover' and images[1]['alt']=='主视觉'


@pytest.mark.parametrize('url',['javascript:alert(1)','data:image/png;base64,x','http://127.0.0.1/x.jpg',
    'http://[::1]/x.jpg','https://user:password@example.org/x.jpg','https://localhost/x.jpg','https://a.internal/x.jpg'])
def test_invalid_image_targets_are_rejected(url):
    assert anime_media.safe_url(url)==''


def test_feed_contains_images_and_structured_media_without_changing_guid():
    now=int(time.time())
    row=dict(id='test',title='原始标题',source='Example',url='https://example.org/news',channel='anime',
        language='ja',input_scope='article',published_at=now,processed_at=now,
        result=json.dumps(dict(title_zh='标题',summary='摘要',background='背景',analysis='解读')),
        images=json.dumps([dict(url='https://cdn.example.org/picture.jpg',alt='<图注>',role='cover')]))
    raw=anime.render_feed([row],'anime','https://feeds.example.org',30)
    root=anime.ET.fromstring(raw);item=root.find('./channel/item')
    assert item.find('{'+anime_media.MEDIA+'}thumbnail').attrib['url']=='https://cdn.example.org/picture.jpg'
    assert item.find('{'+anime_media.MEDIA+'}content').attrib['medium']=='image'
    body=item.find('description').text
    assert '<figure>' in body and '&lt;图注&gt;' in body and '背景与解读' in body
    assert item.findtext('guid')=='urn:sha256:test'
    row['images']='[]'
    assert '<img ' not in anime.body_html(row)


def test_page_cache_and_host_pacing_reduce_repeated_requests(tmp_path,monkeypatch):
    calls=[];waits=[];now=time.time()
    monkeypatch.setattr(anime_web.time,'sleep',waits.append)
    with anime.connect(tmp_path/'cache.db') as db:
        def fetch(client,url):calls.append(url);return b'<article>body</article>'
        assert anime_web.get(db,None,'https://example.org/a',fetch,now=now)==b'<article>body</article>'
        anime_web.get(db,None,'https://example.org/a',fetch,now=now)
        anime_web.get(db,None,'https://example.org/b',fetch,now=now)
        assert len(calls)==2 and waits==[2]
        anime_web.get(db,None,'https://example.org/a',fetch,now=now+86401)
        assert len(calls)==3


def test_source_429_stops_other_pages_on_same_host_but_not_other_hosts(tmp_path):
    now=int(time.time());calls=[]
    with anime.connect(tmp_path/'source-limit.db') as db:
        def fetch(client,url):
            calls.append(url)
            if 'blocked' in url:
                response=httpx.Response(429,headers={'Retry-After':'1800'},request=httpx.Request('GET',url))
                response.raise_for_status()
            return b'ok'
        with pytest.raises(anime_web.SourceUnavailable,match='source_HTTP_429'):
            anime_web.get(db,None,'https://blocked.example.org/a',fetch,now=now)
        with pytest.raises(anime_web.SourceUnavailable,match='source_host_cooldown'):
            anime_web.get(db,None,'https://blocked.example.org/b',fetch,now=now)
        with pytest.raises(anime_web.SourceUnavailable,match='source_HTTP_429'):
            anime_web.get(db,None,'https://blocked.example.org/a',fetch,now=now)
        assert anime_web.get(db,None,'https://working.example.org/a',fetch,now=now)==b'ok'
        assert len(calls)==2
        state=db.execute('SELECT blocked_until,last_status FROM anime_host_requests WHERE host=?',('blocked.example.org',)).fetchone()
        assert state['blocked_until']>=now+1800 and state['last_status']=='source_HTTP_429'


def test_media_refresh_reuses_html_and_preserves_summary_scope_and_publication(tmp_path,monkeypatch):
    now=int(time.time());calls=[]
    with anime.connect(tmp_path/'refresh.db') as db:
        anime.ingest(db,[dict(url='https://example.org/a',source='Example',channel='anime',title='标题',excerpt='摘要',published_at=now)],now,30)
        result=json.dumps({k:'已有内容' for k in anime.FIELDS})
        db.execute("UPDATE anime_articles SET result=?,input_scope='feed_excerpt'",(result,))
        db.commit()
        def fetch(client,url):calls.append(url);return b'<meta property="og:image" content="https://example.org/pic.jpg">'
        monkeypatch.setattr(anime,'public_get',fetch)
        anime.cached_get(db,None,'https://example.org/a')
        assert anime.refresh_media(db,None,2)=={'updated':1,'failed':0}
        assert len(calls)==1
        row=db.execute('SELECT * FROM anime_articles').fetchone()
        assert row['result']==result and row['input_scope']=='feed_excerpt' and row['published_at']==now
        assert len(json.loads(row['images']))==1
        assert anime.refresh_media(db,None,2)['updated']==0


def test_only_article_images_are_selected_when_sidebar_uses_article_tags():
    markup='<article><img src="/story.jpg"><div class="related-post"><img src="/related.jpg"></div></article><article><img src="/sidebar.jpg"></article>'
    assert [x['url'] for x in anime_media.extract(markup,'https://example.org/news','Example')]==['https://example.org/story.jpg']
