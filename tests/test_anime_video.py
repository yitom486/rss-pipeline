import copy
import json
import time

import httpx
import pytest

from rss_pipeline import anime,anime_ingest,anime_rich,anime_site,anime_video
from rss_pipeline.anime_ai import AIError

YT='https://www.youtube.com/watch?v=M7lc1UVf-VE'
BV='https://www.bilibili.com/video/BV1B7411m7LV'


def batch(now,version=1,content='原稿正文内容。',batch_id='one'):
    stamp=anime.datetime.fromtimestamp(now,anime.timezone.utc).isoformat()
    return {'batchId':batch_id,'items':[{'id':'upstream','version':version,'channel':'anime',
        'source':{'name':'原媒体','url':'https://source.example.org/news'},'publishedAt':stamp,'fetchedAt':stamp,
        'titleOriginal':'原文标题','language':'ja','contentText':content,'excerptOriginal':'原简介','imageUrls':[]}]}


def finish(db,now,summary='上一版摘要'):
    result={'title_zh':'标题','summary':summary,'background':'','analysis':'',
            'body_blocks':[{'type':'paragraph','text':'已经整理好的正文。'}]}
    db.execute('UPDATE anime_articles SET result=?,processed_at=?,attempts=1',(json.dumps(result),now));db.commit()
    return db.execute('SELECT * FROM anime_articles').fetchone()


@pytest.mark.parametrize('url',[YT,'https://youtu.be/M7lc1UVf-VE?t=10',
    'https://www.youtube.com/embed/M7lc1UVf-VE','//www.youtube.com/embed/M7lc1UVf-VE',
    'https://www.youtube-nocookie.com/embed/M7lc1UVf-VE','https://youtube.com/shorts/M7lc1UVf-VE',
    'https://www.youtube.com/live/M7lc1UVf-VE'])
def test_youtube_forms_normalize_to_one_official_embed(url):
    assert anime_video.parse(url)['url']==YT
    assert anime_video.parse(url)['embedUrl'].startswith('https://www.youtube-nocookie.com/embed/')


@pytest.mark.parametrize('url',[BV,'https://player.bilibili.com/player.html?bvid=BV1B7411m7LV&autoplay=1'])
def test_bilibili_links_use_official_player_with_autoplay_off(url):
    assert anime_video.parse(url)['url']==BV
    assert anime_video.parse(url)['embedUrl'].endswith('&autoplay=0&danmaku=0')


@pytest.mark.parametrize('url',['https://youtube.com.evil.example/embed/M7lc1UVf-VE',
    'https://user:secret@youtube.com/watch?v=M7lc1UVf-VE','javascript:alert(1)',
    'https://www.youtube.com/watch?v=bad','https://player.bilibili.com/player.html?bvid=bad',
    'https://127.0.0.1/video/BV1B7411m7LV','https://youtube.com:444/embed/M7lc1UVf-VE'])
def test_unknown_targets_credentials_and_invalid_ids_never_become_iframes(url):
    assert anime_video.parse(url) is None


def test_plain_links_and_explicit_fields_deduplicate_without_copying_iframe_attributes():
    row={'material':'官方视频：'+YT+'，随后说明正文。 '+BV,'upstream_data':json.dumps({'videoUrls':[{'url':YT,'title':'官方视频'}],
        'contentBlocks':[{'type':'paragraph','text':'另一种地址：https://youtu.be/M7lc1UVf-VE'},
                         {'type':'video','url':BV}]})}
    videos=anime_video.candidates(row)
    assert len(videos)==2
    md,markup=anime_video.render({**videos[0],'embedUrl':'https://evil.example/'},'<script>bad</script>')
    assert 'evil.example' not in markup and '<script>' not in markup
    assert 'strict-origin-when-cross-origin' in markup and '到原平台观看' in md
    assert 'autoplay=0' in markup and '<iframe' in md


def test_video_block_placement_and_rss_link_fallback_share_canonical_source(tmp_path):
    now=int(time.time());payload=batch(now,content='介绍视频。 '+YT)
    with anime.connect(tmp_path/'render.db') as db:
        anime_ingest.accept(db,payload,now,15);row=dict(finish(db,now))
        video=anime_video.candidates(row)[0];result=json.loads(row['result'])
        result['body_blocks']=[{'type':'paragraph','text':'之前的说明'},
            {'type':'video','video_id':video['id'],'caption':'原报道预告'},
            {'type':'paragraph','text':'之后的说明'}]
        result['body_blocks']=anime_rich.validate(result['body_blocks'],[],[video]);row['result']=json.dumps(result)
        site=anime_site.article_payload(row)
        assert site['markdown'].index('之前')<site['markdown'].index('<iframe')<site['markdown'].index('之后')
        assert site['markdown'].count('<iframe')==1 and site['videos'][0]['url']==YT
        rss=anime.body_html(row)
        assert '<iframe' in rss and '到原平台观看' in rss
        assert '<iframe' not in anime.body_html(row,video_embeds=False)
        with pytest.raises(AIError,match='unknown_video'):anime_rich.validate([{'type':'paragraph','text':'事实'},
            {'type':'video','video_id':'invented'}],[],[video])


def test_higher_source_version_adds_video_without_model_or_guid_change(tmp_path):
    now=int(time.time())
    with anime.connect(tmp_path/'media-update.db') as db:
        anime_ingest.accept(db,batch(now),now,15);old=finish(db,now)
        anime_site.enqueue(db,old,now,15);db.commit()
        update=batch(now,2,'原稿正文内容。\n'+YT,'two')
        receipt=anime_ingest.accept(db,update,now+1,15);row=db.execute('SELECT * FROM anime_articles').fetchone()
        assert receipt['mediaUpdated']==1 and receipt['updated']==0
        assert row['id']==old['id'] and row['published_at']==old['published_at'] and row['result']==old['result']
        assert row['attempts']==1 and '<iframe' in anime_site.article_payload(row)['markdown']
        versions=db.execute('SELECT version FROM anime_site_outbox ORDER BY version').fetchall()
        assert len(versions)==2 and versions[1][0]>versions[0][0]
        feed=anime.ET.fromstring(anime.render_feed(anime.feed_rows(db,now+1,15),'anime','https://feed.example.org',15))
        assert feed.findtext('./channel/item/{'+anime.NEWS+'}version')==str(versions[-1][0])
        before_generation=row['source_generation']
        replay=copy.deepcopy(update);replay['batchId']='three';replay['items'][0]['fetchedAt']=anime.datetime.fromtimestamp(now+2,anime.timezone.utc).isoformat()
        assert anime_ingest.accept(db,replay,now+2,15)['duplicates']==1
        assert db.execute('SELECT source_generation FROM anime_articles').fetchone()[0]==before_generation
        stale=batch(now,1,'过时原稿','stale')
        assert anime_ingest.accept(db,stale,now+3,15)['staleSkipped']==1
        assert len(anime_video.candidates(db.execute('SELECT * FROM anime_articles').fetchone()))==1


def test_same_source_version_conflict_is_atomic(tmp_path):
    now=int(time.time())
    with anime.connect(tmp_path/'conflict.db') as db:
        anime_ingest.accept(db,batch(now),now,15)
        changed=batch(now,1,'偷偷改了正文','conflict')
        with pytest.raises(anime_ingest.BatchError,match='same_version'):anime_ingest.accept(db,changed,now+1,15)
        assert db.execute('SELECT material FROM anime_articles').fetchone()[0]=='原稿正文内容。'
        assert db.execute('SELECT count(*) FROM anime_ingest_batches').fetchone()[0]==1


def test_full_revision_keeps_last_good_feed_and_rejects_late_old_model_output(tmp_path,monkeypatch):
    now=int(time.time());path=tmp_path/'revision.db'
    monkeypatch.setenv('ANIME_INTAKE_MODE','push');monkeypatch.delenv('ANIME_SITE_WEBHOOK_URL',raising=False)
    monkeypatch.setattr(anime.anime_research,'gather',lambda *args:{'names':[],'sources':[]})
    with anime.connect(path) as db,httpx.Client() as client:
        anime_ingest.accept(db,batch(now),now,15);old=finish(db,now)
        assert anime_ingest.accept(db,batch(now,2,'第二版事实','two'),now+1,15)['updated']==1
        assert db.execute('SELECT result FROM anime_articles').fetchone()[0] is None
        assert len(anime.feed_rows(db,now+1,15))==1 and anime.feed_rows(db,now+1,15)[0]['id']==old['id']
        def outdated(*args):
            with anime.connect(path) as upstream:anime_ingest.accept(upstream,batch(now,3,'第三版事实','three'),now+2,15)
            return {'title_zh':'旧任务','summary':'第二版过时结果','background':'','analysis':''},{},'same'
        monkeypatch.setattr(anime,'enrich',outdated)
        result=anime.process(db,client,1,now+2)
        assert result['processed']==0 and result['superseded']==1
        current=db.execute('SELECT * FROM anime_articles').fetchone()
        assert current['result'] is None and current['material']=='第三版事实' and current['attempts']==0
        monkeypatch.setattr(anime,'enrich',lambda *args:({'title_zh':'最新任务','summary':'第三版结果','background':'','analysis':''},{},'same'))
        assert anime.process(db,client,1,now+3)['processed']==1
        rows=anime.feed_rows(db,now+3,15)
        assert len(rows)==1 and rows[0]['id']==old['id'] and '第三版结果' in rows[0]['result']
