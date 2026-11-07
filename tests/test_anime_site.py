import hashlib
import hmac
import json
import sqlite3
import time

import httpx
import pytest

from rss_pipeline import anime,anime_site,anime_ingest,material


def published(db,now,path='one'):
    anime.ingest(db,[dict(source='测试媒体',url='https://source.example.org/'+path,channel='anime',title='原始标题',excerpt='摘要',published_at=now,language='ja')],now,15)
    result={'title_zh':'整理后的标题','summary':'第一段。\n\n第二段。','background':'已有背景。','analysis':'已有解读。','references':[]}
    db.execute("UPDATE anime_articles SET result=?,processed_at=?,input_scope='article',intake_mode='push',images=? WHERE url=?",
               (json.dumps(result,ensure_ascii=False),now,json.dumps([{'url':'https://cdn.example.org/cover.svg','alt':'封面'}]),'https://source.example.org/'+path));db.commit()
    return db.execute('SELECT * FROM anime_articles WHERE url=?',('https://source.example.org/'+path,)).fetchone()


def configured(monkeypatch):
    monkeypatch.setenv('ANIME_SITE_WEBHOOK_URL','https://website.example.org/api/news/ingest')
    monkeypatch.setenv('ANIME_SITE_WEBHOOK_TOKEN','site-secret-only')
    monkeypatch.setattr(material,'_public_url',lambda url:None)


def acknowledge(req,**extra):
    payload=json.loads(req.content)
    return httpx.Response(200,json={'ok':True,'eventId':payload['eventId'],'articleId':payload['article']['id'],'version':payload['version'],**extra})


def test_outbox_contains_finished_fields_images_and_deduplicates_same_version(tmp_path):
    now=int(time.time())
    with anime.connect(tmp_path/'outbox.db') as db:
        row=published(db,now)
        one=anime_site.enqueue(db,row,now,15);two=anime_site.enqueue(db,row,now+1,15);db.commit()
        assert one==two
        job=db.execute('SELECT * FROM anime_site_outbox').fetchone();payload=json.loads(job['payload']);article=payload['article']
        assert {'channel','title','sourceUrl','publishedAt','coverUrl','markdown','images'}<=article.keys()
        assert article['coverUrl'].endswith('.svg') and '## 背景与解读' in article['markdown'] and '<figure>' in article['html']
        assert article['expiresAt']==anime_site.iso(now+15*86400)
        assert payload['event']=='article.published'
        result=json.loads(row['result']);result['analysis']='更新后的解读'
        db.execute('UPDATE anime_articles SET result=? WHERE id=?',(json.dumps(result),row['id']))
        changed=db.execute('SELECT * FROM anime_articles WHERE id=?',(row['id'],)).fetchone()
        three=anime_site.enqueue(db,changed,now,15);db.commit()
        updated=db.execute('SELECT * FROM anime_site_outbox WHERE event_id=?',(three,)).fetchone()
        assert three!=one and updated['version']>job['version']
        assert json.loads(updated['payload'])['event']=='article.updated'


def test_outbox_and_article_commit_or_rollback_together(tmp_path):
    now=int(time.time())
    with anime.connect(tmp_path/'atomic.db') as db:
        row=published(db,now)
        db.execute('UPDATE anime_articles SET result=NULL WHERE id=?',(row['id'],));db.commit()
        db.execute('UPDATE anime_articles SET result=? WHERE id=?',(row['result'],row['id']))
        anime_site.enqueue(db,db.execute('SELECT * FROM anime_articles').fetchone(),now,15)
        db.rollback()
        assert db.execute('SELECT result FROM anime_articles').fetchone()[0] is None
        assert db.execute('SELECT count(*) FROM anime_site_outbox').fetchone()[0]==0


def test_no_destination_does_not_contact_network_or_block_results(tmp_path,monkeypatch):
    now=int(time.time());monkeypatch.delenv('ANIME_SITE_WEBHOOK_URL',raising=False)
    with anime.connect(tmp_path/'unconfigured.db') as db,httpx.Client(transport=httpx.MockTransport(lambda req:pytest.fail('No endpoint configured'))) as client:
        row=published(db,now);anime_site.enqueue(db,row,now,15);db.commit()
        assert anime_site.deliver_due(db,client,now)['state']=='awaiting_configuration'
        assert db.execute('SELECT result FROM anime_articles').fetchone()[0]==row['result']
        assert anime_site.article_status(db,row['id'])['state']=='awaiting_configuration'


def test_delivery_has_auth_stable_id_signature_and_confirmed_ack(tmp_path,monkeypatch):
    now=int(time.time());configured(monkeypatch)
    monkeypatch.setenv('ANIME_SITE_SIGNING_SECRET','signing-secret')
    calls=[]
    def handler(req):
        calls.append(req)
        payload=json.loads(req.content)
        assert req.headers['Authorization']=='Bearer site-secret-only'
        assert req.headers['Idempotency-Key']==payload['eventId']
        expected=hmac.new(b'signing-secret',str(now).encode()+b'.'+req.content,hashlib.sha256).hexdigest()
        assert req.headers['X-Anime-Signature']=='sha256='+expected
        return acknowledge(req)
    with anime.connect(tmp_path/'deliver.db') as db,httpx.Client(transport=httpx.MockTransport(handler)) as client:
        row=published(db,now);anime_site.enqueue(db,row,now,15);db.commit()
        assert anime_site.deliver_due(db,client,now)=={'delivered':1,'failed':0}
        assert anime_site.deliver_due(db,client,now+1)=={'delivered':0,'failed':0}
        assert anime_site.article_status(db,row['id'])['state']=='delivered'
        assert len(calls)==1


@pytest.mark.parametrize('failure',['429','500','bad_ack','redirect','timeout'])
def test_failure_is_persistent_and_retries_identical_event_without_regeneration(tmp_path,monkeypatch,failure,capsys):
    now=int(time.time());configured(monkeypatch);requests=[]
    def handler(req):
        requests.append(req)
        if len(requests)>1:return acknowledge(req)
        if failure=='429':return httpx.Response(429,headers={'Retry-After':'180'})
        if failure=='500':return httpx.Response(500,text='secret response body')
        if failure=='bad_ack':return httpx.Response(200,json={'ok':True,'eventId':'wrong'})
        if failure=='redirect':return httpx.Response(307,headers={'Location':'https://other.example.org/'})
        raise httpx.ReadTimeout('private url and token',request=req)
    with anime.connect(tmp_path/'retry.db') as db,httpx.Client(transport=httpx.MockTransport(handler)) as client:
        row=published(db,now);identity=anime_site.enqueue(db,row,now,15);db.commit()
        assert anime_site.deliver_due(db,client,now)['failed']==1
        next_retry=db.execute('SELECT next_retry FROM anime_site_outbox').fetchone()[0]
        assert next_retry>=now+(180 if failure=='429' else 30)
        if failure!='bad_ack':assert anime_site.deliver_due(db,client,now+1)['state']=='destination_cooldown'
        else:assert anime_site.deliver_due(db,client,now+1)=={'delivered':0,'failed':0}
        assert anime_site.deliver_due(db,client,next_retry)['delivered']==1
        assert requests[0].content==requests[1].content
        assert requests[0].headers['Idempotency-Key']==identity
        assert db.execute('SELECT result FROM anime_articles').fetchone()[0]==row['result']
        output=capsys.readouterr().out
        assert 'site-secret-only' not in output and 'secret response body' not in output and 'private url' not in output


def test_live_lease_blocks_concurrent_dispatch_then_recovers_after_crash(tmp_path,monkeypatch):
    now=int(time.time());configured(monkeypatch)
    with anime.connect(tmp_path/'lease.db') as db,httpx.Client(transport=httpx.MockTransport(acknowledge)) as client:
        row=published(db,now);anime_site.enqueue(db,row,now,15)
        db.execute('UPDATE anime_site_outbox SET lease_until=?',(now+120,));db.commit()
        assert anime_site.deliver_due(db,client,now)['delivered']==0
        assert anime_site.deliver_due(db,client,now+121)['delivered']==1


def test_expired_payloads_are_not_sent_and_are_pruned(tmp_path,monkeypatch):
    now=int(time.time());configured(monkeypatch)
    with anime.connect(tmp_path/'expiry.db') as db,httpx.Client(transport=httpx.MockTransport(lambda req:pytest.fail('Expired payload'))) as client:
        row=published(db,now);anime_site.enqueue(db,row,now,15);db.commit()
        assert anime_site.deliver_due(db,client,now+16*86400)['delivered']==0
        anime.prune(db,now+16*86400,15)
        assert db.execute('SELECT count(*) FROM anime_site_outbox').fetchone()[0]==0


def test_markdown_escapes_untrusted_text_instead_of_creating_arbitrary_links(tmp_path):
    now=int(time.time())
    with anime.connect(tmp_path/'markdown.db') as db:
        row=dict(published(db,now));result=json.loads(row['result'])
        result['summary']='![诱导](javascript:alert(1)) <script>alert(1)</script>'
        row['result']=json.dumps(result)
        markdown=anime_site.article_payload(row)['markdown']
        assert '![诱导]' not in markdown and '<script>' not in markdown


def test_worker_batch_format_retries_stable_guid_and_requires_matching_ack(tmp_path,monkeypatch):
    now=int(time.time());configured(monkeypatch)
    monkeypatch.setenv('ANIME_SITE_WEBHOOK_FORMAT','batch_v1')
    calls=[]
    def handler(req):
        payload=json.loads(req.content);calls.append(payload)
        assert len(payload['items'])==1
        item=payload['items'][0]
        assert item['guid']==item['id']
        assert item['link']==item['sourceUrl']
        assert '资讯摘要' in item['contentHtml'] and '背景与解读' in item['contentMarkdown']
        assert item['images'][0]['url'].endswith('.svg')
        return httpx.Response(200,json={'ok':True,'received':1,'skipped':0,
            'batchId':'wrong' if len(calls)==1 else payload['batchId']})
    with anime.connect(tmp_path/'worker.db') as db,httpx.Client(transport=httpx.MockTransport(handler)) as client:
        row=published(db,now);anime_site.enqueue(db,row,now,15);db.commit()
        assert anime_site.deliver_due(db,client,now)['failed']==1
        assert anime_site.deliver_due(db,client,now+60)['delivered']==1
        assert calls[0]==calls[1]


@pytest.mark.parametrize('ack',[{'ok':True},{'ok':True,'received':0,'batchId':'test'},
                                {'ok':False,'received':1,'batchId':'test'}])
def test_worker_incomplete_or_failed_ack_not_accepted(monkeypatch,ack):
    monkeypatch.setenv('ANIME_SITE_WEBHOOK_FORMAT','batch_v1')
    assert not anime_site.valid_ack(ack,{'event_id':'test'})


def test_worker_omits_missing_cover_instead_of_sending_null(tmp_path,monkeypatch):
    monkeypatch.setenv('ANIME_SITE_WEBHOOK_FORMAT','batch_v1');now=int(time.time())
    with anime.connect(tmp_path/'no-cover.db') as db:
        row=dict(published(db,now));row['images']='[]'
        anime_site.enqueue(db,row,now,15);db.commit()
        job=db.execute('SELECT * FROM anime_site_outbox').fetchone()
        item=json.loads(anime_site.wire_payload(job))['items'][0]
        assert 'coverUrl' not in item and item['images']==[]


def test_site_delivery_archives_after_three_attempts_and_keeps_snapshot(tmp_path,monkeypatch):
    now=int(time.time());configured(monkeypatch);calls=[]
    def fail(req):calls.append(req.content);return httpx.Response(500)
    with anime.connect(tmp_path/'three.db') as db,httpx.Client(transport=httpx.MockTransport(fail)) as client:
        row=published(db,now);anime_site.enqueue(db,row,now,15);db.commit()
        for attempt in range(1,4):
            assert anime_site.deliver_due(db,client,now)['failed']==1
            job=db.execute('SELECT * FROM anime_site_outbox').fetchone()
            assert job['attempts']==attempt
            now=job['next_retry'] or now+1
        assert job['archived_at'] is not None and job['delivered_at'] is None
        assert len(calls)==3 and len(set(calls))==1
        assert anime_site.deliver_due(db,client,now+86400)['delivered']==0 and len(calls)==3
        state=anime_site.status(db,now)
        assert state['pending']==state['retrying']==0 and state['archived']==1
        assert anime_site.article_status(db,row['id'])['state']=='archived_failed'
        assert db.execute('SELECT count(*) FROM anime_failure_log').fetchone()[0]==3


def test_invalid_single_delivery_does_not_block_following_article(tmp_path,monkeypatch):
    now=int(time.time());configured(monkeypatch);seen=[]
    def handler(req):
        seen.append(json.loads(req.content)['article']['sourceUrl'])
        if seen[-1].endswith('/bad'):return httpx.Response(422,json={'error':'invalid article'})
        return acknowledge(req)
    with anime.connect(tmp_path/'local-failure.db') as db,httpx.Client(transport=httpx.MockTransport(handler)) as client:
        bad=published(db,now,'bad');anime_site.enqueue(db,bad,now,15)
        good=published(db,now+1,'good');anime_site.enqueue(db,good,now+1,15);db.commit()
        assert anime_site.deliver_due(db,client,now+2)=={'delivered':1,'failed':1}
        assert len(seen)==2
        job=db.execute('SELECT * FROM anime_site_outbox WHERE article_id=?',(bad['id'],)).fetchone()
        assert job['attempts']==1 and job['next_retry']==now+32
