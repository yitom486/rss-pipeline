"""Structural guards and offline contract tests for the production composition."""
import ast
from contextlib import closing
from pathlib import Path
import random
import threading
import time

import pytest

from rss_pipeline import anime, pipeline
from rss_pipeline.adapters import rss
from rss_pipeline.adapters.sqlite_delivery import DeliveryStore
from rss_pipeline.adapters.tech_sources import FeedReader, SQLiteHistory, fetch_workers
from rss_pipeline.core.domain import Source
from rss_pipeline.core.refresh import refresh
from rss_pipeline.core.translation import translate

ROOT = Path(__file__).parents[1] / 'src' / 'rss_pipeline'


def test_core_has_no_io_or_infrastructure_imports():
    allowed = {'collections', 'dataclasses', 'datetime', 'email', 'enum', 'hashlib',
               'ipaddress', 'json', 'typing', 'urllib', 'zoneinfo'}
    for path in (ROOT / 'core').rglob('*.py'):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom):
                if node.level:
                    assert node.level == 1, path
                else:
                    assert node.module.split('.')[0] in allowed, path
                    assert node.module != 'urllib.request', path
            elif isinstance(node, ast.Import):
                assert all(n.name.split('.')[0] in allowed and n.name != 'urllib.request'
                           for n in node.names), path
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in {'open', 'exec', '__import__', 'eval'}, path


def test_adapters_do_not_import_command_entrypoints():
    forbidden = {'anime', 'bot', 'pipeline', 'codex_agent'}
    for path in (ROOT / 'adapters').rglob('*.py'):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom):
                assert (node.module or '').split('.')[-1] not in forbidden, path
                if not node.module or node.module == 'rss_pipeline':
                    assert not forbidden.intersection(n.name for n in node.names), path
            elif isinstance(node, ast.Import):
                assert not forbidden.intersection(n.name.split('.')[-1] for n in node.names), path


def test_parallel_completion_does_not_reassign_duplicates():
    caller = threading.get_ident()
    barrier = threading.Barrier(2)
    release = threading.Event()
    def fetch(route, limit):
        barrier.wait(3)
        if route == 'first':
            assert release.wait(3)
        else:
            release.set()
        return [(route, 'same', '')]
    def progress(*args):
        assert threading.get_ident() == caller
    sources = [Source(x, x, 1) for x in ('first', 'second')]
    results = refresh(sources, FeedReader(fetch, progress, 2), None)
    assert results[0].stories[0].title == 'first'
    assert not results[1].stories


@pytest.mark.parametrize('value', ['0', '9', 'invalid'])
def test_fetch_workers_rejects_unbounded_settings(monkeypatch, value):
    monkeypatch.setenv('NEWS_FETCH_WORKERS', value)
    with pytest.raises(ValueError, match='NEWS_FETCH_WORKERS'):
        fetch_workers()


def test_history_uses_bounded_batches(database, article):
    from contextlib import contextmanager
    reads = []
    @contextmanager
    def connect():
        with database.conn() as c:
            c.set_trace_callback(reads.append)
            yield c
    known = SQLiteHistory(connect).known({'https://example.com/news'} | {str(n) for n in range(1000)})
    assert known == {'https://example.com/news'}
    assert len([sql for sql in reads if sql.startswith('SELECT url')]) == 3


def test_candidate_can_be_discarded_after_listing(database, article):
    with database.conn() as connection:
        store = DeliveryStore(connection)
        assert store.pending() == [article]
        with database.conn() as other:
            database.set_status(other, article, 'discarded')
        assert store.claim(article) is None


def test_delivery_commits_claim_and_handles_missing_receipt(database, article, monkeypatch):
    sends = []
    def send(*args, **kwargs):
        with database.conn() as reader:
            assert database.get_item(reader, article)['delivery_status'] == 'sending'
        sends.append(True)
        return {}
    monkeypatch.setattr(pipeline.telegram, 'send_rich_message', send)
    pipeline._deliver()
    pipeline._deliver()
    assert len(sends) == 1
    with database.conn() as reader:
        assert database.get_item(reader, article)['delivery_status'] == 'unknown'


def test_injected_translator_cannot_return_a_late_draft():
    class Slow:
        def translate(self, part, remaining):
            return 'late'
    ticks = iter([0, 1, 121])
    with pytest.raises(ValueError, match='translation_timeout'):
        translate('source', Slow(), lambda: next(ticks))


def test_custom_collector_has_independent_cadence(tmp_path):
    now = int(time.time())
    source = dict(name='sample', channel='events', kind='fixture', interval_seconds=120)
    def fixture(config):
        return [dict(source=config['name'], title='t', excerpt='e', channel='events',
                     url='https://example.org/x', published_at=now)]
    with closing(anime.connect(tmp_path/'news.db')) as db:
        def run(at, specs):
            return anime.collect(db, None, specs, at, 15, plugins={'fixture': fixture})
        with pytest.raises(ValueError, match='interval'):
            run(now, [source, dict(source, name='wrong', interval_seconds=0)])
        assert db.execute('SELECT count(*) FROM anime_source_checks').fetchone()[0] == 0
        added, results = run(now, [dict(source, name='bad', kind='missing'), source])
        assert added == 1 and results[0]['status'] == 'unknown_source_kind'
        assert run(now+119, [source])[1][0]['status'] == 'not_due'
        assert run(now+120, [source])[1][0]['status'] == 'ok'


def test_publish_renders_once_and_skips_unchanged_files(tmp_path, monkeypatch):
    now = int(time.time())
    with closing(anime.connect(tmp_path/'news.db')) as db:
        anime.ingest(db, [dict(url='https://example.org/one', channel='events', title='t',
            source='news', excerpt='e', published_at=now)], now, 15)
        db.execute("""UPDATE anime_articles SET result='{"summary":"s","background":"","analysis":""}',
                   processed_at=?""", (now,))
        db.commit()
        calls = []
        monkeypatch.setattr(rss, 'body_html', lambda row: calls.append(row['id']) or '<p>Body</p>')
        anime.publish(db, tmp_path, 'https://example.org', now, 15)
        assert len(calls) == 1
        monkeypatch.setattr(rss, 'atomic_write', lambda *args: pytest.fail('unnecessary rewrite'))
        anime.publish(db, tmp_path, 'https://example.org', now, 15)
        assert len(calls) == 2


def test_optimized_queue_matches_reference_for_all_modes(tmp_path, monkeypatch):
    rng = random.Random(112)
    now = int(time.time())
    with closing(anime.connect(tmp_path/'queue.db')) as db:
        for i in range(160):
            db.execute("""INSERT INTO anime_articles(id,url,source,channel,title,excerpt,published_at,
                first_seen,intake_mode,archived_at,next_retry,attempts,queue_at)
                VALUES (?,?, 's',?,'t','e',?,?,?,?,?,?,?)""",
                (str(i), str(i), rng.choice(['events','anime']), now-rng.choice([0, 50, 86400, 86500]),
                 now-i, rng.choice(['local','push']), now if i%13==0 else None,
                 now+1 if i%9==0 else 0, i%4, now-i//2))
            db.execute("""INSERT INTO anime_editorial_reviews
                (article_id,decision,score,category,reason,model,reviewed_at)
                VALUES (?,?,?,'announcement','reason','test',?)""",
                (str(i), rng.choice(['publish','skip']), rng.choice([54,55,90]), now))
        # A caller's open transaction must survive queue reads.
        for mode in ('push','hybrid','local'):
            monkeypatch.setenv('ANIME_INTAKE_MODE', mode)
            for channel in ('all','anime','events'):
                for limit in (0,1,2,3,6,20):
                    rows = db.execute("""SELECT a.*,r.score FROM anime_articles a
                        JOIN anime_editorial_reviews r ON a.id=r.article_id
                        WHERE a.archived_at IS NULL AND a.attempts<3 AND a.next_retry<=?
                        AND (?='all' OR channel=?) AND (a.intake_mode='push' OR a.channel!='anime'
                        OR (r.score>=55 AND r.decision='publish'))
                        ORDER BY a.published_at DESC,r.score DESC,a.id""", (now,channel,channel)).fetchall()
                    pushed = sorted((r for r in rows if r['intake_mode']=='push'),
                                    key=lambda r: (r['queue_at'], r['id']))
                    if mode == 'push':
                        expected = pushed[:limit]
                    else:
                        if mode == 'local':
                            pushed = []
                        else:
                            rows = [r for r in rows if r['intake_mode']=='local']
                        size = max(0, limit-min(len(pushed), max(1,limit//2)))
                        fresh = [r for r in rows if r['channel']=='anime' and r['published_at']>=now-86400]
                        old = [r for r in rows if r['channel']=='anime' and r['published_at']<now-86400]
                        events = [r for r in rows if r['channel']=='events']
                        n = size-int(bool(events) and size>1)
                        local = events[:size] if channel=='events' else ((fresh+old[:1])[:n]+events[:1])[:size]
                        expected = pushed[:limit-len(local)] + local
                    actual = anime.generation_queue(db,limit,now,channel)
                    assert [r['id'] for r in actual] == [r['id'] for r in expected], (mode,channel,limit)
                    assert db.in_transaction


@pytest.mark.parametrize('payload', [None, {}, {'ok': True}, {'ok': True, 'result': {'message_id': 8}}])
def test_incomplete_native_ack_is_never_replayed(database, article, monkeypatch, payload):
    from rss_pipeline.clients import native_rich
    import httpx
    monkeypatch.setattr(native_rich.config, 'TELEGRAM_BOT_TOKEN', 'test-token')
    monkeypatch.setattr(native_rich.config, 'TELEGRAM_CHAT_ID', '123')
    calls = []
    def post(*args, **kwargs):
        calls.append(True)
        return httpx.Response(200, json=payload) if payload is not None else httpx.Response(200, text='null')
    monkeypatch.setattr(native_rich.http, 'post', post)
    pipeline._deliver()
    pipeline._deliver()
    assert len(calls) == 1
    with database.conn() as c:
        assert database.get_item(c, article)['delivery_status'] == 'unknown'
