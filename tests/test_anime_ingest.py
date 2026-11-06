import copy
import io
import json
import socket
import time
from datetime import datetime,timezone
from email.message import Message

import httpx
import pytest

from rss_pipeline import anime,anime_ingest,anime_media


def batch(now=None):
    now=now or int(time.time())
    stamp=datetime.fromtimestamp(now,timezone.utc).isoformat()
    return {'batchId':'batch-1','items':[{'id':'sha256:upstream','channel':'anime',
        'source':{'name':'上游测试媒体','site':'example.org','url':'https://EXAMPLE.org:443/story?utm_source=test#anchor'},
        'publishedAt':stamp,'fetchedAt':stamp,'titleOriginal':'続編制作決定','titleHintZh':'续篇公布',
        'language':'ja','excerptOriginal':'已公布制作决定','contentText':'正文事实。'*40,
        'coverUrl':'https://cdn.example.org/cover.jpg?signature=a%20b',
        'imageUrls':['https://cdn.example.org/cover.jpg?signature=a%20b',
                     {'url':'https://cdn.example.org/2.jpg','alt':'原图说明'}],
        'tags':['animation'],'raw':{'guid':'upstream-guid'}}]}


def test_batch_accepts_full_text_images_and_retries_idempotently(tmp_path):
    now=int(time.time());payload=batch(now)
    with anime.connect(tmp_path/'inbound.db') as db:
        receipt=anime_ingest.accept(db,payload,now,30)
        assert receipt['added']==1 and receipt['state']=='accepted'
        row=dict(db.execute('SELECT * FROM anime_articles').fetchone())
        assert row['url']=='https://example.org/story'
        assert row['material']==payload['items'][0]['contentText'] and row['input_scope']=='article'
        assert row['intake_mode']=='push' and json.loads(row['upstream_data'])['raw']['guid']=='upstream-guid'
        assert len(json.loads(row['images']))==2
        assert 'signature=a%20b' in json.loads(row['images'])[0]['url']
        assert anime_ingest.accept(db,copy.deepcopy(payload),now,30)['replayed'] is True
        second=copy.deepcopy(payload);second['batchId']='batch-2';second['items'][0]['id']='another-guid'
        assert anime_ingest.accept(db,second,now,30)['duplicates']==1
        assert db.execute('SELECT count(*) FROM anime_articles').fetchone()[0]==1
        changed=copy.deepcopy(payload);changed['items'][0]['titleOriginal']='changed'
        with pytest.raises(anime_ingest.BatchError,match='batchId_already_used'):anime_ingest.accept(db,changed,now,30)


@pytest.mark.parametrize('bad',['channel','date','private_url','private_image','too_many_images','missing_text','duplicate_url'])
def test_invalid_batch_writes_nothing(tmp_path,bad):
    now=int(time.time());payload=batch(now);row=payload['items'][0]
    if bad=='channel':row['channel']='other'
    if bad=='date':row['publishedAt']='2026-01-01T00:00:00'
    if bad=='private_url':row['source']['url']='http://127.0.0.1/news'
    if bad=='private_image':row['imageUrls']=['http://localhost/image.jpg']
    if bad=='too_many_images':row['imageUrls']=['https://example.org/a.jpg']*51
    if bad=='missing_text':row['contentText']=None;row['excerptOriginal']=None
    if bad=='duplicate_url':payload['items'].append(copy.deepcopy(row))
    with anime.connect(tmp_path/'invalid.db') as db:
        with pytest.raises(anime_ingest.BatchError):anime_ingest.accept(db,payload,now,30)
        assert db.execute('SELECT count(*) FROM anime_articles').fetchone()[0]==0
        assert db.execute('SELECT count(*) FROM anime_ingest_batches').fetchone()[0]==0


def test_channel_conflict_rolls_back_entire_batch(tmp_path):
    now=int(time.time());payload=batch(now)
    with anime.connect(tmp_path/'conflict.db') as db:
        anime_ingest.accept(db,payload,now,30)
        invalid=batch(now);invalid['batchId']='conflict'
        invalid['items'][0]['channel']='events'
        new=copy.deepcopy(payload['items'][0]);new['source']['url']='https://example.org/new'
        invalid['items'].insert(0,new)
        with pytest.raises(anime_ingest.BatchError,match='different_channel'):anime_ingest.accept(db,invalid,now,30)
        assert db.execute('SELECT count(*) FROM anime_articles').fetchone()[0]==1


def request(tmp_path,monkeypatch,payload,token='test-token',length=None):
    monkeypatch.setenv('ANIME_INGEST_TOKEN','test-token')
    handler=anime.make_handler(tmp_path/'http.db','https://feeds.example.org',30).__new__(anime.make_handler(tmp_path/'http.db','https://feeds.example.org',30))
    raw=json.dumps(payload).encode()
    handler.path='/feeds/ingest';handler.headers=Message()
    handler.headers['Authorization']='Bearer '+token
    handler.headers['Content-Type']='application/json'
    handler.headers['Content-Length']=str(len(raw) if length is None else length)
    handler.rfile=io.BytesIO(raw);handler.wfile=io.BytesIO()
    class Connection:
        def settimeout(self,n):pass
    handler.connection=Connection()
    statuses=[]
    handler.send_response=statuses.append;handler.send_header=lambda *args:None;handler.end_headers=lambda:None
    handler.do_POST()
    return statuses[0],json.loads(handler.wfile.getvalue())


def test_http_auth_limits_and_batch_ack(tmp_path,monkeypatch):
    payload=batch()
    assert request(tmp_path,monkeypatch,payload,token='wrong')[0]==401
    assert not (tmp_path/'http.db').exists()
    assert request(tmp_path,monkeypatch,payload,length=anime_ingest.MAX_BYTES+1)[0]==413
    assert request(tmp_path,monkeypatch,payload)[0]==202
    assert request(tmp_path,monkeypatch,payload)[0]==200


def test_pushed_images_are_not_truncated_to_local_three_image_limit(tmp_path):
    now=int(time.time());payload=batch(now)
    payload['items'][0]['imageUrls']=[f'https://cdn.example.org/{i}.jpg' for i in range(8)]
    with anime.connect(tmp_path/'images.db') as db:
        anime_ingest.accept(db,payload,now,30)
        row=dict(db.execute('SELECT * FROM anime_articles').fetchone())
        row['result']=json.dumps({k:'正文' for k in anime.FIELDS});row['processed_at']=now
        root=anime.ET.fromstring(anime.render_feed([row],'anime','https://feeds.example.org',30))
        assert len(root.findall('./channel/item/{'+anime_media.MEDIA+'}content'))==9
        assert root.find('./channel/item/description').text.count('<img ')==9


def test_push_mode_processes_excerpt_without_fetching_original(tmp_path,monkeypatch):
    now=int(time.time());payload=batch(now);payload['items'][0]['contentText']=None
    monkeypatch.setenv('ANIME_INTAKE_MODE','push')
    monkeypatch.setattr(anime,'public_get',lambda *args:pytest.fail('Push workflow must not fetch original pages'))
    monkeypatch.setattr(anime.anime_research,'gather',lambda *args:{'names':[],'sources':[]})
    monkeypatch.setattr(anime,'enrich',lambda *args:({k:'已整理' for k in anime.FIELDS},{},'same-model'))
    with anime.connect(tmp_path/'push.db') as db,httpx.Client() as client:
        anime_ingest.accept(db,payload,now,30)
        assert anime.process(db,client,1,now)['processed']==1
        assert db.execute('SELECT input_scope FROM anime_articles').fetchone()[0]=='feed_excerpt'


def test_push_processes_all_topics_without_scoring_or_channel_caps(tmp_path,monkeypatch):
    from rss_pipeline import anime_editorial
    monkeypatch.setenv('ANIME_INTAKE_MODE','push');now=int(time.time())
    payload=batch(now);original=payload['items'][0]
    payload['items']=[]
    for i in range(6):
        item=copy.deepcopy(original);item['source']['url']=f'https://example.org/story/{i}'
        item['channel']='events' if i<3 else 'anime';payload['items'].append(item)
    with anime.connect(tmp_path/'unfiltered.db') as db:
        anime_ingest.accept(db,payload,now,15)
        decisions=['skip','hold','error','publish','skip','hold']
        for row,decision in zip(db.execute('SELECT id FROM anime_articles ORDER BY id').fetchall(),decisions):
            db.execute('INSERT INTO anime_editorial_reviews(article_id,decision,score,reviewed_at) VALUES (?,?,0,?)',(row['id'],decision,now))
        db.commit()
        queue=anime.generation_queue(db,6,now)
        assert len(queue)==6 and sum(r['channel']=='events' for r in queue)==3
        with httpx.Client(transport=httpx.MockTransport(lambda req:pytest.fail('No editorial request allowed'))) as client:
            assert anime_editorial.review(db,client,now)['reviewed']==0
        db.execute('UPDATE anime_articles SET next_retry=? WHERE id=?',(now+60,queue[0]['id']));db.commit()
        assert len(anime.generation_queue(db,6,now))==5


def test_push_workflow_holds_local_backlog(tmp_path,monkeypatch):
    now=int(time.time());payload=batch(now)
    monkeypatch.setenv('ANIME_INTAKE_MODE','push')
    with anime.connect(tmp_path/'isolation.db') as db:
        local=dict(url='https://local.example.org/news',source='原本地来源',title='本地积压',excerpt='摘要',published_at=now,channel='anime')
        anime.ingest(db,[local],now,30)
        anime_ingest.accept(db,payload,now,30)
        db.execute("INSERT INTO anime_editorial_reviews(article_id,decision,score,reviewed_at) SELECT id,'publish',70,? FROM anime_articles",(now,));db.commit()
        assert [r['url'] for r in anime.generation_queue(db,6,now)]==['https://example.org/story']


def test_resending_archived_url_does_not_reset_budget_or_destroy_failure_input(tmp_path,monkeypatch):
    now=int(time.time());payload=batch(now)
    with anime.connect(tmp_path/'archived-ingest.db') as db:
        anime_ingest.accept(db,payload,now,15)
        db.execute("UPDATE anime_articles SET attempts=3,last_error='AI_unverified_name_choice'");db.commit()
        anime.archive_exhausted(db,now)
        original=db.execute('SELECT * FROM anime_articles').fetchone()
        payload['batchId']='new-batch';payload['items'][0]['contentText']='更新的原稿'
        anime_ingest.accept(db,payload,now+1,15)
        row=db.execute('SELECT * FROM anime_articles').fetchone()
        assert row['attempts']==3 and row['archived_at']==now
        assert row['last_error']=='AI_unverified_name_choice' and row['material']==original['material']
        history=db.execute('SELECT count(*) FROM anime_failure_log').fetchone()[0]
        monkeypatch.setattr('sys.argv',['anime','requeue','--db',str(tmp_path/'archived-ingest.db'),
            '--env-file',str(tmp_path/'no-env'),'--article-id',row['id']])
        anime.main()
        reset=db.execute('SELECT * FROM anime_articles').fetchone()
        assert reset['archived_at'] is None and reset['attempts']==0 and reset['next_retry']==0
        assert db.execute('SELECT count(*) FROM anime_failure_log').fetchone()[0]==history


def test_upstream_takeover_rechecks_pending_local_skip_once(tmp_path):
    now=int(time.time());payload=batch(now)
    with anime.connect(tmp_path/'takeover.db') as db:
        anime.ingest(db,[dict(url='https://example.org/story',source='旧来源',title='旧标题',excerpt='旧摘要',published_at=now,channel='anime')],now,30)
        identity=db.execute('SELECT id FROM anime_articles').fetchone()[0]
        db.execute("INSERT INTO anime_editorial_reviews(article_id,decision,reviewed_at) VALUES (?,'skip',?)",(identity,now));db.commit()
        anime_ingest.accept(db,payload,now,30)
        assert db.execute('SELECT count(*) FROM anime_editorial_reviews').fetchone()[0]==0
        assert db.execute('SELECT title FROM anime_articles').fetchone()[0]==payload['items'][0]['titleOriginal']
        db.execute("INSERT INTO anime_editorial_reviews(article_id,decision,reviewed_at) VALUES (?,'skip',?)",(identity,now));db.commit()
        payload['batchId']='same-article-new-batch'
        anime_ingest.accept(db,payload,now,30)
        assert db.execute('SELECT decision FROM anime_editorial_reviews').fetchone()[0]=='skip'


def test_background_research_cannot_refetch_pushed_original(tmp_path,monkeypatch):
    monkeypatch.setenv('ANIME_INTAKE_MODE','push')
    monkeypatch.setattr(anime,'public_get',lambda *args:pytest.fail('No original refetch'))
    with anime.connect(tmp_path/'research.db') as db:
        with pytest.raises(ValueError,match='upstream_managed'):
            anime.research_get(db,None,'https://example.org/news?utm_source=search',{'url':'https://example.org/news','intake_mode':'push'})


def test_svg_cover_and_inline_images_survive_ingestion_and_rss(tmp_path):
    now=int(time.time());payload=batch(now)
    svg='https://cdn.example.org/work-logo.SVG?signature=a%20b'
    payload['items'][0]['coverUrl']=svg
    payload['items'][0]['imageUrls']=[{'url':svg,'alt':'官方作品标志'},'https://cdn.example.org/visual.svg','https://cdn.example.org/fallback.png']
    with anime.connect(tmp_path/'svg.db') as db:
        assert anime_ingest.accept(db,payload,now,30)['added']==1
        row=dict(db.execute('SELECT * FROM anime_articles').fetchone())
        row.update(result=json.dumps({k:'正文' for k in anime.FIELDS}),processed_at=now)
        body=anime.body_html(row)
        assert body.count('<img ')==3 and svg in body and '<svg' not in body
        root=anime.ET.fromstring(anime.render_feed([row],'anime','https://feeds.example.org',30))
        media=root.findall('./channel/item/{'+anime_media.MEDIA+'}content')
        assert len(media)==3 and media[0].attrib['type']=='image/svg+xml'
        assert media[1].attrib['type']=='image/svg+xml'
        assert root.find('./channel/item/{'+anime_media.MEDIA+'}thumbnail').attrib['url']==svg
