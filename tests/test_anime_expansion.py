import json
import sqlite3
import time
import xml.etree.ElementTree as ET

import httpx

from rss_pipeline import anime, anime_sources


def item(now, **kwargs):
    return dict(source='测试主办方', channel='events', title='测试动漫展',
                excerpt=kwargs.pop('excerpt', '展会公告'), published_at=now,
                url='https://example.org/event', **kwargs)


def test_event_revision_history_and_last_good_feed(tmp_path):
    now = int(time.time())
    before = dict(start=now + 86400, end=now + 172800, region='测试城', venue='甲馆', status='未开始')
    with anime.connect(tmp_path / 'test.db') as db:
        original = item(now, event_data=before)
        assert anime.ingest(db, [original], now, 30) == 1
        db.execute('UPDATE anime_articles SET result=?,model=?,input_scope=?,processed_at=?',
                   (json.dumps({k: '已发布' for k in anime.FIELDS}), 'test', 'event_listing', now))
        db.commit()
        old = dict(db.execute('SELECT * FROM anime_articles').fetchone())
        assert anime.ingest(db, [original], now + 100, 30) == 0
        changed = item(now, excerpt='换馆公告', event_data={**before, 'venue': '乙馆', 'status': '延期'})
        assert anime.ingest(db, [changed], now + 200, 30) == 1
        new = dict(db.execute('SELECT * FROM anime_articles').fetchone())
        assert new['id'] != old['id'] and new['revision'] == 2
        assert '甲馆 → 乙馆' in new['change_note'] and '延期' in new['change_note']
        assert new['result'] is None and new['published_at'] == now + 200
        assert new['source_published_at'] == now
        assert [r['id'] for r in anime.feed_rows(db, now + 201, 30)] == [old['id']]
        db.execute('UPDATE anime_articles SET result=?,model=?,input_scope=?,processed_at=?',
                   (json.dumps({k: '新摘要' for k in anime.FIELDS}), 'test', 'event_listing', now + 201))
        db.commit()
        rows = anime.feed_rows(db, now + 202, 30)
        assert len(rows) == 2
        root = ET.fromstring(anime.render_feed(rows, 'events', 'https://rss.example.org'))
        assert root.findtext('./channel/item/title').startswith('【资料更新】')
        assert '资料更新' in root.findtext('./channel/item/description')
        assert anime.prune(db, now + 31 * 86400, 30) == 2


def test_source_schedule_independent_from_processing(tmp_path, monkeypatch):
    now = int(time.time())
    sources = [dict(name='日本源', channel='anime', url='https://example.org/jp'),
               dict(name='国内源', channel='events', url='https://example.org/cn')]
    calls = []
    def get(client, url):
        calls.append(url)
        return b'<rss><channel/></rss>'
    monkeypatch.setattr(anime, 'public_get', get)
    with anime.connect(tmp_path / 'test.db') as db, httpx.Client() as client:
        anime.collect(db, client, sources, now, 30)
        assert len(calls) == 2
        anime.collect(db, client, sources, now + 900, 30)
        assert calls[-1] == 'https://example.org/jp' and len(calls) == 3
        anime.collect(db, client, [sources[1]], now + 43199, 30)
        assert len(calls) == 3
        anime.collect(db, client, [sources[1]], now + 43200, 30)
        assert len(calls) == 4
        anime.collect(db, client, [sources[1]], now + 43201, 30, force=True)
        assert len(calls) == 5


def test_fifteen_minute_timer_jitter_does_not_skip_a_source(tmp_path,monkeypatch):
    now=int(time.time());calls=[]
    monkeypatch.setattr(anime,'public_get',lambda client,url:(calls.append(url) or b'<rss><channel/></rss>'))
    sources=[dict(name='日本测试源',channel='anime',url='https://example.org/feed')]
    with anime.connect(tmp_path/'jitter.db') as db,httpx.Client() as client:
        anime.collect(db,client,sources,now,30)
        anime.collect(db,client,sources,now+600,30)
        assert len(calls)==1
        anime.collect(db,client,sources,now+899,30)
        assert len(calls)==2


def test_migrate_previous_database_and_preserve_success(tmp_path):
    path = tmp_path / 'old.db'
    with sqlite3.connect(path) as db:
        db.execute('''CREATE TABLE anime_articles (
            id TEXT PRIMARY KEY, url TEXT UNIQUE NOT NULL, source TEXT NOT NULL,
            channel TEXT NOT NULL,title TEXT NOT NULL,excerpt TEXT NOT NULL,
            published_at INTEGER,first_seen INTEGER NOT NULL,material TEXT,input_scope TEXT,
            result TEXT,model TEXT,processed_at INTEGER,attempts INTEGER NOT NULL DEFAULT 0,
            next_retry INTEGER NOT NULL DEFAULT 0,last_error TEXT,usage TEXT)''')
        db.execute("INSERT INTO anime_articles(id,url,source,channel,title,excerpt,published_at,first_seen,result) VALUES ('a','https://example.org','test','anime','原题','内容',1,1,'kept')")
    with anime.connect(path) as db:
        row = dict(db.execute('SELECT * FROM anime_articles').fetchone())
        assert row['language'] == 'ja' and row['result'] == 'kept'
        assert row['revision'] == 1
    with anime.connect(path) as db:
        assert db.execute('SELECT count(*) FROM anime_articles').fetchone()[0] == 1


def test_chinese_title_is_not_translated(monkeypatch):
    monkeypatch.setenv('OPENCODE_API_KEY', 'test-only')
    observed = []
    def handler(req):
        payload = json.loads(req.content)
        observed.append(json.loads(payload['input']))
        return httpx.Response(200, json={'status': 'completed', 'output': [{'content': [
            {'type': 'output_text', 'text': json.dumps({k: '模型重写' for k in anime.FIELDS})}]}]})
    value = item(int(time.time()), language='zh')
    value['id'] = 'test'
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result, _, _ = anime.enrich(client, value, '正文', 'article')
    assert observed[0]['language'] == 'zh'
    assert result['title_zh'] == '测试动漫展'


def test_listing_parsers_preserve_dates_and_provenance_without_price():
    now = anime.timestamp('2026-11-05T00:00:00Z')
    src = dict(name='聚合测试', url='https://example.org/', channel='events')
    page = '''<table><tbody><tr><td><div class="con-title-container" id="title-123">
      <strong>测试城动漫展</strong><small>测试省·测试城</small></div></td>
      <td>2026-11-07 至 2026-11-08</td><td><div class="venue-text">测试馆</div></td>
      <td>99999元</td><td>未开始</td></tr></tbody></table>'''
    row, = anime_sources.yunmanzhan(page, src, now)
    assert row['url'].endswith('/#title-123')
    assert row['published_at'] == now and row['publication_kind'] == 'discovery'
    assert row['event_data']['start'] == anime.timestamp('2026-11-06T16:00:00Z')
    assert '99999' not in row['material'] and '尚未逐项向主办方核实' in row['material']
    assert anime_sources.yunmanzhan(page, src, now + 10 * 86400) == []
    assert anime_sources.yunmanzhan(page.replace('动漫展', '家居展'), src, now) == []
    page = '''<div class="hd-card"><a class="hd-name" href="/article-123-1.html">测试同人ONLY展</a>
      <div class="hd-meta"><div>📅2026-11-07 09:00 ~ 2026-11-08 17:00</div>
      <div>📍测试城 · 测试场馆</div><div>票价：99999元</div></div><span class="hd-tag">即将开始</span></div>'''
    row, = anime_sources.gxdm(page, src, now)
    assert row['url'] == 'https://example.org/article-123-1.html'
    assert row['event_data']['venue'] == '测试场馆'
    assert '99999' not in row['material']


def test_comiday_old_items_are_not_new_announcements():
    source = dict(name='ComiDay 官方', url='https://comiday.org/', channel='events')
    page = '<ul><li><h2><a href="/?act=article&amp;id=123">同人展报名</a></h2><p>报名说明</p><time>2026-04-30</time></li></ul>'
    rows = anime_sources.comiday(page, source, int(time.time()))
    assert rows[0]['published_at'] == anime.timestamp('2026-04-29T16:00:00Z')
    assert rows[0]['url'] == 'https://comiday.org/?act=article&id=123'


def test_pagination_is_bounded_to_same_source():
    src = dict(url='https://www.gxdm.net/activity/', kind='gxdm', pages=3)
    data = '''<a href="?status=ongoing&amp;page=2">2</a>
      <a href="?page=3">3</a><a href="?page=4">4</a>
      <a href="https://other.example.org/activity/?page=2">external</a>
      <a href="/admin/?page=2">unrelated</a><a href="?city=x&amp;page=2">city</a>'''
    assert anime_sources.next_pages(data, src) == [
        'https://www.gxdm.net/activity/?status=ongoing&page=2',
        'https://www.gxdm.net/activity/?page=3']


def test_detail_failure_does_not_create_false_revision(tmp_path):
    now = int(time.time())
    with anime.connect(tmp_path / 'test.db') as db:
        anime.ingest(db, [item(now, material='同一正文', input_scope='article')], now, 30)
        assert anime.ingest(db, [item(now)], now + 100, 30) == 0
        assert db.execute('SELECT revision FROM anime_articles').fetchone()[0] == 1


def test_new_revision_has_its_own_thirty_day_window(tmp_path):
    now = int(time.time())
    with anime.connect(tmp_path / 'test.db') as db:
        anime.ingest(db, [item(now)], now, 30)
        anime.ingest(db, [item(now, excerpt='改期')], now + 29 * 86400, 30)
        assert anime.prune(db, now + 31 * 86400, 30) == 1
        assert db.execute('SELECT count(*) FROM anime_articles').fetchone()[0] == 1
