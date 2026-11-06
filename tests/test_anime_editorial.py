import json
import time

import httpx
import pytest

from rss_pipeline import anime, anime_editorial


@pytest.fixture(autouse=True)
def isolate_research_in_editorial_tests(monkeypatch):
    monkeypatch.setattr(anime.anime_research, 'gather', lambda *args: {'names': [], 'sources': [], 'works': []})


def seed(db, now, n=3):
    anime.ingest(db, [dict(source='日本测试媒体', channel='anime', title=f'作品{i} 新情报',
        excerpt='来源摘要', published_at=now-i, url=f'https://example.org/news/{i}') for i in range(n)], now, 30)
    return [dict(r) for r in db.execute('SELECT * FROM anime_articles ORDER BY published_at DESC')]


def decision(identity, action='publish', score=85, duplicate=None):
    return dict(id=identity, decision=action, score=score, category='announcement',
                reason='新作企划公布，有明确新信息', duplicate_of=duplicate)


def transport_result(result, status=200):
    return httpx.Response(status, json={'status': 'completed', 'output': [{'content': [
        {'type': 'output_text', 'text': json.dumps(result)}]}]})


def test_editorial_gate_caches_decisions_and_prioritizes_value(tmp_path, monkeypatch):
    monkeypatch.setenv('OPENCODE_API_KEY', 'test-only')
    now = int(time.time())
    with anime.connect(tmp_path / 'editor.db') as db:
        rows = seed(db, now, 4)
        ids = [r['id'] for r in rows]
        result = {'decisions': [decision(ids[0], score=70), decision(ids[1], 'skip', 20),
                                decision(ids[2], score=95), decision(ids[3], 'hold', 50)]}
        calls = []
        def handler(req):
            calls.append(json.loads(req.content))
            assert 'Hacker News' in calls[-1]['instructions']
            return transport_result(result)
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            report = anime_editorial.review(db, client, now)
            assert report == dict(reviewed=4, approved=2, skipped=1, held=1, failed=0)
            anime_editorial.review(db, client, now+1)
            assert len(calls) == 1
            generated = []
            def enrich(client, item, material, scope):
                generated.append(item['id'])
                return {k: '正文' for k in anime.FIELDS}, {}, 'test'
            monkeypatch.setattr(anime, 'enrich', enrich)
            monkeypatch.setattr(anime, 'public_get', lambda *args: b'')
            anime.process(db, client, 10, now)
            assert generated == [ids[0], ids[2]]
        assert db.execute('SELECT count(*) FROM anime_articles WHERE result IS NOT NULL').fetchone()[0] == 2


def test_unreviewed_japanese_news_is_not_published_but_events_continue(tmp_path, monkeypatch):
    now = int(time.time())
    with anime.connect(tmp_path / 'gate.db') as db:
        seed(db, now, 1)
        anime.ingest(db, [dict(source='主办方', channel='events', title='漫展公告', excerpt='公告',
                            published_at=now, url='https://example.org/event')], now, 30)
        generated = []
        def enrich(client, item, material, scope):
            generated.append(item['channel'])
            return {k: '正文' for k in anime.FIELDS}, {}, 'test'
        monkeypatch.setattr(anime, 'enrich', enrich)
        monkeypatch.setattr(anime, 'public_get', lambda *args: b'')
        with httpx.Client() as client:
            assert anime.process(db, client, 3, now)['processed'] == 1
        assert generated == ['events']


@pytest.mark.parametrize('bad', ['missing', 'unknown', 'duplicate', 'low_score', 'self_duplicate',
                                'unknown_duplicate', 'bad_category', 'bool_score'])
def test_invalid_editorial_batch_approves_nothing_and_backs_off(tmp_path, monkeypatch, bad):
    monkeypatch.setenv('OPENCODE_API_KEY', 'test-only')
    now = int(time.time())
    with anime.connect(tmp_path / 'bad.db') as db:
        rows = seed(db, now, 2)
        ids = [r['id'] for r in rows]
        decisions = [decision(i) for i in ids]
        if bad == 'missing': decisions.pop()
        if bad == 'unknown': decisions[0]['id'] = 'unknown'
        if bad == 'duplicate': decisions[1]['id'] = ids[0]
        if bad == 'low_score': decisions[0]['score'] = 10
        if bad == 'self_duplicate': decisions[0]['duplicate_of'] = ids[0]
        if bad == 'unknown_duplicate': decisions[0]['duplicate_of'] = 'unknown'
        if bad == 'bad_category': decisions[0]['category'] = []
        if bad == 'bool_score': decisions[0]['score'] = True
        calls = []
        def handler(req):
            calls.append(req)
            return transport_result({'decisions': decisions})
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            report = anime_editorial.review(db, client, now)
            assert report['failed'] == 2 and report['approved'] == 0
            assert anime_editorial.review(db, client, now+1)['reviewed'] == 0
            assert len(calls) == 1
        assert db.execute("SELECT count(*) FROM anime_editorial_reviews WHERE decision='publish'").fetchone()[0] == 0
        assert {r[0] for r in db.execute('SELECT next_retry FROM anime_editorial_reviews')} == {now+300}


def test_duplicate_suppression_and_recent_context(tmp_path, monkeypatch):
    monkeypatch.setenv('OPENCODE_API_KEY', 'test-only')
    now = int(time.time())
    with anime.connect(tmp_path / 'dups.db') as db:
        rows = seed(db, now, 3)
        existing = rows[2]['id']
        db.execute('UPDATE anime_articles SET result=?,processed_at=? WHERE id=?', ('{}', now, existing))
        db.commit()
        def handler(req):
            data = json.loads(json.loads(req.content)['input'])
            assert data['recent_published'][0]['id'] == existing
            return transport_result({'decisions': [decision(rows[0]['id'], 'skip', 85, existing),
                                                   decision(rows[1]['id'], 'publish', 90)]})
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            result = anime_editorial.review(db, client, now)
        assert result['approved'] == 1 and result['skipped'] == 1
        assert db.execute('SELECT duplicate_of FROM anime_editorial_reviews WHERE article_id=?',
                          (rows[0]['id'],)).fetchone()[0] == existing


def test_api_failure_retries_then_recovers(tmp_path, monkeypatch):
    monkeypatch.setenv('OPENCODE_API_KEY', 'test-only')
    now = int(time.time())
    with anime.connect(tmp_path / 'recover.db') as db:
        row, = seed(db, now, 1)
        calls = []
        def handler(req):
            calls.append(req)
            return (httpx.Response(429) if len(calls)==1 else
                    transport_result({'decisions': [decision(row['id'])]}))
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            assert anime_editorial.review(db, client, now)['failed'] == 1
            assert anime_editorial.review(db, client, now+300)['approved'] == 1
        r = db.execute('SELECT * FROM anime_editorial_reviews').fetchone()
        assert r['attempts'] == 2 and r['last_error'] is None


def test_all_skipped_is_valid_and_does_not_force_a_post(tmp_path, monkeypatch):
    monkeypatch.setenv('OPENCODE_API_KEY', 'test-only')
    now = int(time.time())
    with anime.connect(tmp_path / 'skip.db') as db:
        rows = seed(db, now, 2)
        def handler(req):
            return transport_result({'decisions': [decision(r['id'], 'skip', 20) for r in rows]})
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            assert anime_editorial.review(db, client, now)['skipped'] == 2
            assert anime.process(db, client, 3, now)['processed'] == 0


def test_already_selected_context_prevents_cross_batch_duplicate(tmp_path, monkeypatch):
    monkeypatch.setenv('OPENCODE_API_KEY', 'test-only')
    now = int(time.time())
    with anime.connect(tmp_path / 'selected.db') as db:
        rows = seed(db, now, 2)
        chosen = rows[0]['id']
        db.execute('''INSERT INTO anime_editorial_reviews
            (article_id,decision,score,category,reason,model,reviewed_at)
            VALUES (?,'publish',90,'announcement','已入选','test',?)''', (chosen,now))
        db.commit()
        def handler(req):
            data = json.loads(json.loads(req.content)['input'])
            assert data['recent_selected'][0]['id'] == chosen
            return transport_result({'decisions': [decision(rows[1]['id'], 'skip', 80, chosen)]})
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            assert anime_editorial.review(db, client, now)['skipped'] == 1


def test_editorial_batch_includes_older_official_source(tmp_path, monkeypatch):
    monkeypatch.setenv('OPENCODE_API_KEY', 'test-only')
    now = int(time.time())
    with anime.connect(tmp_path / 'sources.db') as db:
        seed(db, now, 10)
        anime.ingest(db,[dict(source='官方发行方',source_type='official',channel='anime',
            title='官方新企划',excerpt='官方公告',published_at=now-86400,url='https://publisher.example.org/1')],now,30)
        def handler(req):
            candidates = json.loads(json.loads(req.content)['input'])['candidates']
            assert len(candidates) == 2
            assert {r['source'] for r in candidates} == {'日本测试媒体','官方发行方'}
            return transport_result({'decisions': [decision(r['id'],'skip',40) for r in candidates]})
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            assert anime_editorial.review(db,client,now,2)['reviewed'] == 2


def test_broader_policy_rechecks_recent_skips_but_preserves_duplicates_and_cache(tmp_path,monkeypatch):
    monkeypatch.setenv('OPENCODE_API_KEY','test-only')
    now=int(time.time())
    with anime.connect(tmp_path/'broader.db') as db:
        rows=seed(db,now,4)
        for row in rows:
            db.execute("INSERT INTO anime_editorial_reviews(article_id,decision,score,reason,reviewed_at) VALUES (?,'skip',45,'旧规则跳过',?)",(row['id'],now))
        db.execute('UPDATE anime_editorial_reviews SET duplicate_of=? WHERE article_id=?',(rows[3]['id'],rows[1]['id']))
        db.execute('UPDATE anime_articles SET published_at=? WHERE id=?',(now-2*86400,rows[2]['id']))
        db.execute('UPDATE anime_editorial_reviews SET policy_version=? WHERE article_id=?',(anime_editorial.POLICY_VERSION,rows[3]['id']))
        db.commit()
        calls=[]
        def handler(req):
            payload=json.loads(json.loads(req.content)['input'])
            assert [r['id'] for r in payload['candidates']]==[rows[0]['id']]
            calls.append(1)
            result=decision(rows[0]['id'],score=60)
            result.update(category='promotion',reason='主题咖啡店新增绘图、明确举办时间和地点，可作轻资讯')
            return transport_result({'decisions':[result]})
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            assert anime_editorial.review(db,client,now)['approved']==1
            assert anime_editorial.review(db,client,now)['reviewed']==0
        assert len(calls)==1
        assert [r['id'] for r in anime.generation_queue(db,6,now)]==[rows[0]['id']]
        row=db.execute('SELECT policy_version FROM anime_editorial_reviews WHERE article_id=?',(rows[0]['id'],)).fetchone()
        assert row[0]==anime_editorial.POLICY_VERSION


def test_policy_migration_preserves_existing_review(tmp_path):
    with anime.connect(tmp_path/'migration.db') as db:
        row,=seed(db,int(time.time()),1)
        db.execute('ALTER TABLE anime_editorial_reviews DROP COLUMN policy_version')
        db.execute("INSERT INTO anime_editorial_reviews(article_id,decision,reviewed_at) VALUES (?,'skip',0)",(row['id'],))
        anime_editorial.schema(db)
        anime_editorial.schema(db)
        review=db.execute('SELECT * FROM anime_editorial_reviews').fetchone()
        assert review['decision']=='skip' and review['policy_version']==1
