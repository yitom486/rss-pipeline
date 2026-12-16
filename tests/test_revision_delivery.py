"""Offline races between incoming revisions, editor tasks and independent dispatchers."""
from contextlib import closing
from datetime import datetime, timezone
import json
import sqlite3
import time

import httpx
import pytest

from rss_pipeline import anime, anime_ingest, anime_ops, anime_research, anime_site, material
from rss_pipeline.adapters.sqlite_site import SQLiteSiteOutbox
from rss_pipeline.core.domain import SiteFailure


def article(now, version=1):
    stamp = datetime.fromtimestamp(now, timezone.utc).isoformat()
    return {'batchId': str(version), 'items': [{
        'id': 'a', 'channel': 'anime', 'version': version, 'titleOriginal': '作品',
        'language': 'ja', 'contentText': f'原文 {version}', 'publishedAt': stamp,
        'fetchedAt': stamp, 'source': {'name': 'test', 'url': 'https://example.org/story'},
    }]}


def draft(client, item, text, scope):
    return {'title_zh': '标题', 'summary': text, 'background': '', 'analysis': ''}, {}, 'test'


@pytest.fixture
def story(tmp_path, monkeypatch):
    monkeypatch.setenv('ANIME_INTAKE_MODE', 'push')
    monkeypatch.setenv('ANIME_AI_BACKEND', 'acp')
    monkeypatch.delenv('ANIME_SITE_WEBHOOK_URL', raising=False)
    monkeypatch.setattr(anime, 'enrich', draft)
    path = tmp_path / 'offline.db'
    now = int(time.time())
    with closing(anime.connect(path)) as db:
        anime_ingest.accept(db, article(now), now, 15)
        yield db, path, now


def replace_with_newer(path, now):
    with closing(anime.connect(path)) as upstream:
        anime_ingest.accept(upstream, article(now, 2), now, 15)
        upstream.execute("""INSERT INTO anime_article_research
            SELECT id,'{"marker":"new"}','test','{}',?,? FROM anime_articles""", (now, now + 60))
        upstream.commit()


@pytest.mark.parametrize('failure', [False, True])
def test_stale_completion_cannot_erase_later_evidence(story, monkeypatch, failure):
    db, path, now = story
    def delayed(*args):
        assert not db.in_transaction
        replace_with_newer(path, now)
        if failure:
            raise anime.AIError('AI_invalid_output_fields')
        return draft(*args)
    monkeypatch.setattr(anime, 'enrich', delayed)
    assert anime.process(db, None, 1, now)['superseded'] == 1
    assert json.loads(db.execute('SELECT bundle FROM anime_article_research').fetchone()[0]) == {'marker': 'new'}
    assert db.execute('SELECT attempts FROM anime_articles').fetchone()[0] == 0
    assert not db.execute('SELECT 1 FROM anime_site_outbox').fetchone()


def test_stale_research_does_not_overwrite_new_cache_or_invoke_editor(story, monkeypatch):
    db, path, now = story
    monkeypatch.setenv('ANIME_AI_BACKEND', 'http')
    def plan(*args):
        replace_with_newer(path, now)
        return {'works': [], 'queries': []}, {}, 'test'
    monkeypatch.setattr(anime_research, 'plan', plan)
    monkeypatch.setattr(anime, 'enrich', lambda *args: pytest.fail('stale inference'))
    assert anime.process(db, None, 1, now)['superseded'] == 1
    assert json.loads(db.execute('SELECT bundle FROM anime_article_research').fetchone()[0]) == {'marker': 'new'}


def test_enqueue_error_rolls_back_edition_and_evidence(story, monkeypatch):
    db, _, now = story
    enqueue = anime_site.enqueue
    def abort(*args):
        enqueue(*args)
        raise sqlite3.OperationalError('test')
    monkeypatch.setattr(anime_site, 'enqueue', abort)
    with pytest.raises(sqlite3.OperationalError):
        anime.process(db, None, 1, now)
    assert not db.in_transaction
    assert db.execute('SELECT result FROM anime_articles').fetchone()[0] is None
    assert not db.execute('SELECT 1 FROM anime_article_research').fetchone()
    assert not db.execute('SELECT 1 FROM anime_site_outbox').fetchone()


@pytest.mark.parametrize('original_succeeds', [True, False])
def test_reclaimed_event_ignores_stale_receipt(story, original_succeeds):
    db, path, now = story
    assert anime.process(db, None, 1, now)['processed'] == 1
    first = SQLiteSiteOutbox(db, 'd')
    key, = first.due(now, 1)
    expired = first.claim(key, now)
    with closing(anime.connect(path)) as other:
        second = SQLiteSiteOutbox(other, 'd')
        assert second.claim(key, now+119) is None
        current = second.claim(key, now+120)
        assert current.payload == expired.payload
        failure = SiteFailure('site_HTTP_429', 90)
        if original_succeeds:
            assert second.failed(current, now+121, failure, 90, False)
            assert not first.delivered(expired, now+122)
            assert first.blocked_until(now+122) == now+211
        else:
            assert second.delivered(current, now+121)
            assert not first.failed(expired, now+122, failure, 90, False)
            assert first.blocked_until(now+122) is None
    row = db.execute('SELECT * FROM anime_site_outbox').fetchone()
    assert row['attempts'] == 1
    assert (row['delivered_at'] is None) == original_succeeds
    assert db.execute('SELECT count(*) FROM anime_failure_log').fetchone()[0] == int(original_succeeds)


def test_shared_cooldown_survives_concurrent_success(story):
    db, _, now = story
    anime.process(db, None, 1, now)
    other = article(now, 2)
    other['items'][0]['source']['url'] = 'https://example.org/other'
    anime_ingest.accept(db, other, now, 15)
    anime.process(db, None, 1, now)
    store = SQLiteSiteOutbox(db, 'dest')
    a, b = [store.claim(key, now) for key in store.due(now, 2)]
    assert store.failed(a, now, SiteFailure('site_HTTP_429'), 60, False)
    assert store.delivered(b, now + 1)
    assert store.blocked_until(now + 2) == now + 60


@pytest.mark.parametrize('received', [True, 1.0, '1', None])
def test_invalid_batch_count_is_not_confirmation(monkeypatch, received):
    monkeypatch.setenv('ANIME_SITE_WEBHOOK_FORMAT', 'batch_v1')
    assert not anime_site.valid_ack({'ok': True, 'received': received, 'batchId': 'x'}, {'event_id': 'x'})


def test_offline_end_to_end_recovery(story, monkeypatch):
    db, _, now = story
    monkeypatch.delenv('ANIME_ALERT_WEBHOOK', raising=False)
    monkeypatch.setenv('ANIME_SITE_WEBHOOK_URL', 'https://example.org/feeds/push')
    monkeypatch.setenv('ANIME_SITE_WEBHOOK_TOKEN', 'test')
    monkeypatch.setenv('ANIME_SITE_WEBHOOK_FORMAT', 'batch_v1')
    monkeypatch.setattr(material, '_public_url', lambda url: None)
    received = []
    def send(req):
        assert not db.in_transaction
        received.append(req.content)
        if len(received) == 1:
            return httpx.Response(429, headers={'Retry-After': '120'})
        return httpx.Response(200, json={'ok': True, 'batchId': json.loads(req.content)['batchId'], 'received': 1})
    with httpx.Client(transport=httpx.MockTransport(send)) as client:
        assert anime.process(db, client, 1, now)['processed'] == 1
        assert anime_site.deliver_due(db, client, now+10)['state'] == 'destination_cooldown'
        assert anime_site.deliver_due(db, client, now+150)['delivered'] == 1
    assert len(received) == 2 and received[0] == received[1]
    assert len(anime.feed_rows(db, now, 15)) == 1
    assert anime_ingest.accept(db, article(now), now+200, 15)['replayed']
    later = now + 86401
    anime_ops.monitor(db, later)
    sql = "SELECT resolved_at FROM anime_ops_alerts WHERE key='upstream_stale'"
    assert db.execute(sql).fetchone()[0] is None
    anime_ingest.accept(db, article(later, 2), later, 15)
    anime_ops.monitor(db, later+1)
    assert db.execute(sql).fetchone()[0] == later+1


@pytest.mark.parametrize('archive', [True, False])
def test_same_article_waits_while_other_articles_continue(story, archive):
    db, _, now = story
    anime.process(db, None, 1, now)
    store = SQLiteSiteOutbox(db, 'dest')
    first, = store.due(now, 10)
    old = store.claim(first, now)
    anime_ingest.accept(db, article(now, 2), now, 15)
    anime.process(db, None, 1, now)
    latest = db.execute('SELECT event_id FROM anime_site_outbox ORDER BY version DESC LIMIT 1').fetchone()[0]
    assert first != latest
    assert store.claim(latest, now) is None
    assert store.failed(old, now, SiteFailure('site_HTTP_422'), 30, False)
    other = article(now, 3)
    other['items'][0]['source']['url'] = 'https://example.org/another'
    anime_ingest.accept(db, other, now, 15)
    anime.process(db, None, 1, now)
    unrelated, = store.due(now+1, 10)
    assert unrelated not in (first, latest)
    assert store.delivered(store.claim(unrelated, now+1), now+1)
    assert not store.due(now+29, 10)
    assert store.due(now+30, 10) == [first]
    retry = store.claim(first, now+30)
    if archive:
        assert store.failed(retry, now+30, SiteFailure('site_HTTP_422'), 30, False)
        assert store.failed(store.claim(first, now+60), now+60, SiteFailure('site_HTTP_422'), 30, True)
    else:
        assert store.delivered(retry, now+30)
    assert store.due(now+61, 10) == [latest]
