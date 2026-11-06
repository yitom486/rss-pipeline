import json
import io
import time
import xml.etree.ElementTree as ET

import httpx
import pytest

from rss_pipeline import anime


@pytest.fixture(autouse=True)
def isolate_research_in_transport_tests(monkeypatch):
    monkeypatch.setattr(anime.anime_research, 'gather', lambda *args: {'names': [], 'sources': [], 'works': []})


def candidate(now, url='https://example.org/news/1', channel='anime'):
    return dict(url=url, source='Example', channel=channel, title='新作', excerpt='新作の情報', published_at=now)


def approve_pending(db, now):
    # These transport/publishing tests start after an editorial approval.
    db.execute('''INSERT INTO anime_editorial_reviews
        (article_id,decision,score,category,reason,model,reviewed_at)
        SELECT id,'publish',80,'announcement','测试已审核','test',?
        FROM anime_articles WHERE channel='anime' ''', (now,))
    db.commit()


def test_ingest_dates_dedup_retention(tmp_path):
    now = int(time.time())
    with anime.connect(tmp_path / 'test.db') as db:
        rows = [candidate(now), candidate(now), candidate(now - 31 * 86400, 'https://example.org/old'),
                candidate(now + 3600, 'https://example.org/future'), candidate(None, 'https://example.org/unknown')]
        assert anime.ingest(db, rows, now, 30) == 1
        assert anime.prune(db, now + 31 * 86400, 30) == 1
        assert db.execute('SELECT count(*) FROM anime_articles').fetchone()[0] == 0


@pytest.mark.parametrize('xml', [
    '<rss><channel><item><title>T</title><link>/news/1#part</link><pubDate>Wed, 04 Nov 2026 12:00:00 GMT</pubDate></item></channel></rss>',
    '<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>T</title><link href="/news/1#part"/><updated>2026-11-04T21:00:00+09:00</updated></entry></feed>',
    '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns="http://purl.org/rss/1.0/" xmlns:dc="http://purl.org/dc/elements/1.1/"><item><title>T</title><link>/news/1#part</link><dc:date>2026-11-04T12:00:00Z</dc:date></item></rdf:RDF>',
])
def test_feed_formats_and_timezones(xml):
    row, = anime.parse_feed(xml, {'name': 'X', 'url': 'https://example.org/feed', 'channel': 'anime'})
    assert row['url'] == 'https://example.org/news/1'
    assert row['published_at'] == anime.timestamp('2026-11-04T12:00:00Z')


def test_success_persistence_and_reader_content(tmp_path, monkeypatch):
    monkeypatch.setenv('OPENCODE_API_KEY', 'test-only')
    calls = []
    result = dict(title_zh='中文标题', summary='摘要 <script>alert(1)</script>\x01', background='背景', analysis='解读')
    def handler(req):
        if req.method == 'GET':
            return httpx.Response(403)
        payload = json.loads(req.content)
        calls.append(payload)
        assert payload['reasoning']['effort'] == 'high'
        assert req.headers['x-opencode-session'].startswith('ses_anime_')
        assert json.loads(payload['input'])['input_scope'] == 'feed_excerpt'
        return httpx.Response(200, json={'status': 'completed', 'output': [
            {'content': [{'type': 'output_text', 'text': json.dumps(result)}]}], 'usage': {'total_tokens': 10}})
    monkeypatch.setattr(anime, '_public_url', lambda url: None)
    now = int(time.time())
    with anime.connect(tmp_path / 'test.db') as db, httpx.Client(transport=httpx.MockTransport(handler)) as client:
        anime.ingest(db, [candidate(now)], now, 30)
        approve_pending(db, now)
        assert anime.process(db, client, 1, now) == {'processed': 1, 'failed': 0}
        assert anime.process(db, client, 1, now) == {'processed': 0, 'failed': 0}
        assert len(calls) == 1
        queued = db.execute('SELECT payload FROM anime_site_outbox').fetchall()
        assert len(queued) == 1
        assert json.loads(queued[0]['payload'])['article']['title'] == '中文标题'
        output = tmp_path / 'public'
        assert anime.publish(db, output, 'https://rss.example.org', now, 30) == 1
        root = ET.parse(output / 'anime.xml')
        item = root.find('./channel/item')
        assert item.findtext('title') == '中文标题'
        body = item.findtext('{' + anime.CONTENT + '}encoded')
        assert '<script>' not in body
        assert '背景与解读' in body and '未读取全文' in body
        assert 'AI 背景' not in body and '模型：' not in body
        assert ET.parse(output / 'events.xml').find('./channel/item') is None
        assert anime.publish(db, output, 'https://rss.example.org', now + 31 * 86400, 30) == 0
        assert ET.parse(output / 'anime.xml').find('./channel/item') is None


@pytest.mark.parametrize('response', [httpx.Response(429), httpx.Response(200, json={
    'status': 'incomplete', 'output': []}), httpx.Response(200, json={'status': 'completed',
    'output': [{'content': [{'type': 'output_text', 'text': '{}'}]}]})])
def test_failure_is_not_published_and_backs_off(tmp_path, monkeypatch, response):
    monkeypatch.setenv('OPENCODE_API_KEY', 'test-only')
    monkeypatch.setattr(anime, '_public_url', lambda url: None)
    calls = []
    def handler(req):
        if req.method == 'GET':
            return httpx.Response(403)
        calls.append(req)
        return response
    now = int(time.time())
    with anime.connect(tmp_path / 'test.db') as db, httpx.Client(transport=httpx.MockTransport(handler)) as client:
        anime.ingest(db, [candidate(now)], now, 30)
        approve_pending(db, now)
        assert anime.process(db, client, 1, now)['failed'] == 1
        assert anime.process(db, client, 1, now)['failed'] == 0
        row = db.execute('SELECT * FROM anime_articles').fetchone()
        assert row['result'] is None and row['next_retry'] == now + 300
        assert 'test-only' not in row['last_error']
        assert len(calls) == 1
        assert anime.publish(db, tmp_path / 'public', 'https://rss.example.org', now, 30) == 0


def test_redirect_to_private_host_rejected(monkeypatch):
    def check(url):
        if '127.0.0.1' in url:
            raise ValueError('private')
    monkeypatch.setattr(anime, '_public_url', check)
    calls = []
    def handler(req):
        calls.append(req)
        return httpx.Response(302, headers={'location': 'http://127.0.0.1/private'})
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ValueError):
            anime.public_get(client, 'https://example.org')
    assert len(calls) == 1


def test_one_broken_source_does_not_block_another(tmp_path, monkeypatch):
    monkeypatch.setattr(anime, '_public_url', lambda url: None)
    now = int(time.time())
    date = anime.format_datetime(anime.datetime.fromtimestamp(now, anime.timezone.utc))
    def handler(req):
        if req.url.host == 'broken.example.org':
            return httpx.Response(503)
        return httpx.Response(200, text=f'<rss><channel><item><title>News</title><link>https://example.org/1</link><pubDate>{date}</pubDate></item></channel></rss>')
    sources = [dict(name='Broken', url='https://broken.example.org', channel='anime'),
               dict(name='Working', url='https://example.org', channel='anime')]
    with anime.connect(tmp_path / 'test.db') as db, httpx.Client(transport=httpx.MockTransport(handler)) as client:
        count, checks = anime.collect(db, client, sources, now, 30)
        assert count == 1
        assert [c['status'] for c in checks] == ['source_HTTP_503', 'ok']


def test_http_feed_conditional_requests_and_live_expiry(tmp_path, monkeypatch):
    now = int(time.time())
    db_path = tmp_path / 'web.db'
    with anime.connect(db_path) as db:
        anime.ingest(db, [candidate(now)], now, 30)
        db.execute('UPDATE anime_articles SET result=?,model=?,input_scope=?,processed_at=?',
                   (json.dumps(dict(title_zh='标题', summary='摘要', background='背景', analysis='解读')),
                    'test', 'article', now))
        db.commit()
    handlers = []
    class Server:
        def __init__(self, address, handler):
            handlers.append(handler)
        def serve_forever(self):
            pass
    monkeypatch.setattr(anime, 'ThreadingHTTPServer', Server)
    anime.serve(db_path, 'https://rss.example.org/feeds', 30, '127.0.0.1', 8787)
    def request(path, headers=None):
        h = handlers[0].__new__(handlers[0])
        h.path, h.headers, h.wfile = path, headers or {}, io.BytesIO()
        codes, response_headers = [], {}
        h.send_response = codes.append
        h.send_header = response_headers.__setitem__
        h.end_headers = lambda: None
        h.send_error = lambda code, *args: codes.append(code)
        h.do_GET()
        return codes[0], response_headers, h.wfile.getvalue()
    code, headers, body = request('/feeds/anime.xml')
    assert code == 200 and headers['Content-Type'].startswith('application/rss+xml')
    assert ET.fromstring(body).find('./channel/item') is not None
    assert request('/feeds/anime.xml', {'If-None-Match': headers['ETag']})[0] == 304
    assert request('/anime.db')[0] == 404
    monkeypatch.setattr(anime.time, 'time', lambda: now + 31 * 86400)
    code, _, body = request('/feeds/anime.xml')
    assert code == 200 and ET.fromstring(body).find('./channel/item') is None


def test_chinajoy_official_visitor_flow_filters_and_chinese_timezone():
    def handler(req):
        if req.url.path == '/v2/login/guest':
            return httpx.Response(200, json={'code': 1, 'data': 'visitor-test'})
        if req.url.path == '/cjcms/token':
            assert req.headers['Authorization'] == 'visitor-test'
            return httpx.Response(200, json={'code': 1, 'data': 'cms-test'})
        assert req.headers['Authorization'] == 'cms-test'
        assert req.url.params['catalogID'] == '19095'
        return httpx.Response(200, json={'status': 1, 'data': {'data': [
            dict(id=123, title='福州 ComicJoy 动漫展', summary='活动公告', publishDate='2026-11-04 20:00:00.0'),
            dict(id=124, title='游戏开发者专访', summary='访谈', publishDate='2026-11-04 20:00:00.0'),
            dict(id=125, title='ChinaJoy 大赛招募', summary='报名', publishDate='2026-11-04 20:00:00.0'),
        ]}})
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        rows = anime.chinajoy_candidates(client, next(s for s in anime.DEFAULT_SOURCES if s.get('kind') == 'chinajoy'))
    assert len(rows) == 2
    assert rows[0]['published_at'] == anime.timestamp('2026-11-04T12:00:00Z')
    assert rows[0]['url'] != rows[1]['url']
    assert '#/navStation/homeNewsDetail?id=123' in rows[0]['url']


def test_channel_processing_fairness(tmp_path, monkeypatch):
    now = int(time.time())
    with anime.connect(tmp_path / 'fair.db') as db:
        anime.ingest(db, [candidate(now, 'https://example.org/a1'), candidate(now - 1, 'https://example.org/a2'),
                          candidate(now - 2, 'https://example.org/a3'),
                          candidate(now - 86400, 'https://example.org/e1', 'events')], now, 30)
        approve_pending(db, now)
        processed = []
        def fake_enrich(client, item, material, scope):
            processed.append(item['channel'])
            return {k: '测试' for k in anime.FIELDS}, {}, 'test'
        monkeypatch.setattr(anime, 'enrich', fake_enrich)
        monkeypatch.setattr(anime, 'public_get', lambda *args: b'')
        with httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(403))) as client:
            anime.process(db, client, 2, now)
        assert processed == ['anime', 'events']


def test_rewrite_failure_preserves_published_content_and_guid(tmp_path,monkeypatch):
    now=int(time.time())
    with anime.connect(tmp_path/'rewrite.db') as db:
        anime.ingest(db,[candidate(now)],now,30)
        original=json.dumps({k:'旧内容' for k in anime.FIELDS})
        db.execute("UPDATE anime_articles SET result=?,model='old-model',processed_at=?,input_scope='feed_excerpt'",(original,now))
        db.commit()
        identity=db.execute('SELECT id FROM anime_articles').fetchone()[0]
        monkeypatch.setattr(anime,'public_get',lambda *args:b'<article>new material</article>')
        def fail(*args):raise anime.AIError('AI_HTTP_429')
        monkeypatch.setattr(anime,'enrich',fail)
        with httpx.Client() as client:
            assert anime.process(db,client,1,now+10,article_id=identity)['failed']==1
        row=db.execute('SELECT * FROM anime_articles').fetchone()
        assert row['result']==original and row['model']=='old-model' and row['id']==identity
        assert row['input_scope']=='feed_excerpt'


def test_fresh_news_precedes_high_scoring_backlog(tmp_path):
    now=int(time.time())
    with anime.connect(tmp_path/'queue.db') as db:
        anime.ingest(db,[candidate(now,'https://example.org/fresh'),
            candidate(now-7*86400,'https://example.org/old'),
            candidate(now-8*86400,'https://example.org/older'),
            candidate(now,'https://example.org/event','events')],now,30)
        approve_pending(db,now)
        db.execute("UPDATE anime_editorial_reviews SET score=99")
        db.execute("UPDATE anime_editorial_reviews SET score=66 WHERE article_id=(SELECT id FROM anime_articles WHERE url LIKE '%/fresh')")
        rows=anime.generation_queue(db,6,now)
        assert [r['url'].split('/')[-1] for r in rows]==['fresh','old','event']


def test_provider_rate_limit_stops_batch_and_defers_other_stages(tmp_path,monkeypatch):
    now=int(time.time());calls=[]
    with anime.connect(tmp_path/'backoff.db') as db:
        anime.ingest(db,[candidate(now,'https://example.org/1'),candidate(now-1,'https://example.org/2')],now,30)
        approve_pending(db,now)
        monkeypatch.setattr(anime,'public_get',lambda *args:b'')
        def fail(*args):
            calls.append(1)
            raise anime.AIError('AI_HTTP_429',retry_after=120)
        monkeypatch.setattr(anime,'enrich',fail)
        with httpx.Client() as client:
            result=anime.process(db,client,2,now)
            assert result['failed']==1 and result['deferred_until']>=now+120
            assert anime.process(db,client,2,now)['failed']==0
            assert anime.anime_editorial.review(db,client,now)['deferred_until']>=now+120
        assert len(calls)==1
        assert db.execute('SELECT sum(attempts) FROM anime_articles').fetchone()[0]==1


def test_collection_can_run_while_processing_lock_is_held(tmp_path,monkeypatch,capsys):
    import fcntl
    import sys
    path=tmp_path/'locks.db'
    sources=tmp_path/'sources.json';sources.write_text('[]')
    common=['--db',str(path),'--env-file',str(tmp_path/'missing-env'),'--output',str(tmp_path/'out')]
    with path.with_suffix('.process.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
        monkeypatch.setattr(sys,'argv',['anime','work',*common])
        anime.main()
        assert json.loads(capsys.readouterr().out)['stage']=='process'
        monkeypatch.setattr(sys,'argv',['anime','collect',*common,'--sources',str(sources)])
        anime.main()
        assert json.loads(capsys.readouterr().out)['added']==0


def test_cached_excerpt_is_retried_as_detail_instead_of_reused(tmp_path,monkeypatch):
    now=int(time.time());seen=[]
    with anime.connect(tmp_path/'detail-retry.db') as db:
        anime.ingest(db,[candidate(now)],now,30);approve_pending(db,now)
        db.execute("UPDATE anime_articles SET material=excerpt,input_scope='feed_excerpt'")
        def fetch(*args):return ('<article>'+('真实报道正文。'*60)+'</article>').encode()
        def enrich(client,item,material,scope):
            seen.append((scope,material))
            return {k:'正文' for k in anime.FIELDS},{},'test'
        monkeypatch.setattr(anime,'public_get',fetch);monkeypatch.setattr(anime,'enrich',enrich)
        with httpx.Client() as client:assert anime.process(db,client,1,now)['processed']==1
        assert seen[0][0]=='article' and '真实报道正文' in seen[0][1]
