import json
import time

import httpx
import pytest

from rss_pipeline import anime, anime_ingest, anime_ops, codex_agent, local_translation


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    for key in ('ANIME_TRANSLATION_MODEL', 'TECH_TRANSLATION_MODEL', 'TRANSLATION_PORT',
                'ANIME_SITE_WEBHOOK_URL', 'ANIME_ALERT_WEBHOOK'):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv('ANIME_INTAKE_MODE', 'hybrid')


def inbound(now):
    stamp = anime.datetime.fromtimestamp(now, anime.timezone.utc).isoformat()
    return {'batchId': 'one', 'items': [
        {'id': 'a', 'channel': 'events', 'source': {'name': 'news', 'url': 'https://example.org/story'},
         'publishedAt': stamp, 'fetchedAt': stamp, 'titleOriginal': 'news', 'language': 'en',
         'contentText': 'upstream body'}]}


def article(now, url):
    return dict(url=url, channel='events', title='local', excerpt='local body',
                published_at=now, source='local')


def test_hybrid_protects_upstream_and_shares_slots(tmp_path, monkeypatch):
    now = int(time.time())
    with anime.connect(tmp_path/'news.db') as db:
        anime_ingest.accept(db, inbound(now), now, 15)
        assert anime.ingest(db, [article(now, 'https://EXAMPLE.org/story?utm_source=a'),
                                 article(now, 'https://example.org/other')], now, 15) == 1
        rows = anime.generation_queue(db, 2, now)
        assert [r['intake_mode'] for r in rows] == ['push', 'local']
        assert rows[0]['material'] == 'upstream body'
        assert anime.generation_queue(db, 0, now) == []
        monkeypatch.setenv('ANIME_INTAKE_MODE', 'push')
        assert len(anime.generation_queue(db, 2, now)) == 1


def test_hybrid_incoming_takeover_invalidates_inflight_work(tmp_path):
    now = int(time.time())
    with anime.connect(tmp_path/'news.db') as db:
        anime.ingest(db, [article(now, 'https://example.org/story?gclid=1')], now, 15)
        original, = anime.generation_queue(db, 2, now)
        anime_ingest.accept(db, inbound(now), now, 15)
        updated, = anime.generation_queue(db, 2, now)
        assert updated['id'] == original['id']
        assert updated['source_generation'] > original['source_generation']
        assert updated['material'] == 'upstream body'


def test_monitor_tracks_both_paths_independently(tmp_path, monkeypatch):
    now = int(time.time())
    with anime.connect(tmp_path/'news.db') as db:
        def problems(at):
            return anime_ops.evaluate(anime_ops.metrics(db, at), at, now - 86400)
        assert {'upstream_stale', 'collection_stale'} <= problems(now).keys()
        anime_ingest.accept(db, inbound(now), now, 15)
        assert 'upstream_stale' not in problems(now)
        assert 'collection_stale' in problems(now)
        db.execute("INSERT INTO anime_source_checks VALUES ('s',?,'ok',1)", (now,))
        assert 'collection_stale' not in problems(now)
        monkeypatch.setenv('ANIME_INTAKE_MODE', 'push')
        assert 'collection_stale' not in problems(now+86400)
        assert 'upstream_stale' in problems(now+86400)


def fake_model(monkeypatch, handler):
    original = httpx.Client
    def create(**kwargs):
        assert kwargs == {'trust_env': False, 'follow_redirects': False}
        return original(transport=httpx.MockTransport(handler), **kwargs)
    monkeypatch.setattr(local_translation.httpx, 'Client', create)


def answer(reason='stop'):
    return httpx.Response(200, json={'choices': [{'finish_reason': reason, 'message': {'content': '译文'}}]})


def test_off_by_default_and_private_tech_reads_stay_private(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail('unexpected translation')
    fake_model(monkeypatch, forbidden)
    assert local_translation.draft('anime', 'text') == {}
    monkeypatch.setenv('ANIME_TRANSLATION_MODEL', 'local')
    assert local_translation.draft('anime', '中文', 'zh-CN') == {}
    monkeypatch.setenv('TECH_TRANSLATION_MODEL', 'local')
    monkeypatch.setattr(codex_agent, '_progress', lambda *args: None)
    monkeypatch.setattr(codex_agent.material, 'fetch_material', lambda url: 'source')
    url = 'https://example.org/a'
    binding = {'chat_id': 'u', 'session_id': 's', 'candidates': {url: ('a', 'b')}}
    monkeypatch.setitem(codex_agent._bindings, 't', binding)
    assert 'translation_draft' not in codex_agent._tool('t', 'news_read_url', {'url': url})
    binding['collector'] = True
    monkeypatch.setattr(local_translation, 'draft', lambda channel, text: {'translation_draft': channel})
    response = codex_agent._tool('t', 'news_read_url', {'url': url})
    assert response['translation_draft'] == 'tech'
    assert binding['read_urls'][url] == 'source'


@pytest.mark.parametrize('failure', ['length', 'timeout', 'redirect', 'bad_json', 'ok'])
def test_translation_chunks_are_all_or_nothing(monkeypatch, failure, capsys):
    monkeypatch.setenv('ANIME_TRANSLATION_MODEL', 'test')
    monkeypatch.setenv('TRANSLATION_PORT', '19191')
    parts = []
    def handler(req):
        assert str(req.url) == 'http://127.0.0.1:19191/v1/chat/completions'
        assert 'authorization' not in req.headers
        parts.append(json.loads(req.content)['messages'][1]['content'])
        if len(parts) > 1:
            if failure == 'timeout':
                raise httpx.ReadTimeout('private-error')
            if failure == 'redirect':
                return httpx.Response(307, headers={'location': 'https://example.org'})
            if failure == 'bad_json':
                return httpx.Response(200, text='private-error')
            if failure == 'length':
                return answer('length')
        return answer()
    fake_model(monkeypatch, handler)
    text = 'A' * 2900 + '。' + 'B' * 200
    result = local_translation.draft('anime', text, 'ja')
    assert ''.join(parts) == text
    if failure == 'ok':
        assert result['translation_draft']['text'] == '译文\n译文'
    else:
        assert result == {}
        assert 'private-error' not in capsys.readouterr().out


def test_anime_keeps_source_and_draft_separate(monkeypatch):
    monkeypatch.setenv('ANIME_TRANSLATION_MODEL', 'local')
    fake_model(monkeypatch, lambda req: answer())
    def capture(client, instructions, payload, *args):
        assert payload['translation_draft']['text'] == '译文'
        assert payload['material'] == 'original'
        raise anime.AIError('captured')
    monkeypatch.setattr(anime, 'request_json', capture)
    item = dict(article(1, 'https://example.org/s'), language='en', id='abc')
    with pytest.raises(anime.AIError, match='captured'):
        anime.enrich(None, item, 'original', 'article')


def test_preview_hides_secrets_and_checks_modes(monkeypatch):
    from rss_pipeline.news_plan import preview
    for key in ('TELEGRAM_CHAT_ID', 'TELEGRAM_BOT_TOKEN', 'ANIME_SITE_WEBHOOK_URL',
                'ANIME_SITE_WEBHOOK_TOKEN', 'ANIME_TRANSLATION_MODEL', 'ANIME_INGEST_TOKEN'):
        monkeypatch.setenv(key, 'sensitive')
    assert preview('tech')['translation'] == 'off'
    assert preview('anime')['translation'] == 'loopback'
    assert 'sensitive' not in json.dumps([preview('tech'), preview('anime')])
    for mode in ('local', 'hybrid', 'push'):
        monkeypatch.setenv('ANIME_INTAKE_MODE', mode)
        assert preview('anime')['collectionAllowed'] == (mode != 'push')
    monkeypatch.setenv('ANIME_INTAKE_MODE', 'typo')
    with pytest.raises(ValueError):
        preview('anime')


def test_host_rss_and_external_batch_share_one_queue(tmp_path, monkeypatch):
    now = int(time.time())
    stamp = anime.datetime.fromtimestamp(now, anime.timezone.utc).isoformat()
    feed = f"""<rss><channel><item><title>Local event</title>
        <link>https://example.org/local</link><pubDate>{stamp}</pubDate>
        <description>Event news</description></item></channel></rss>"""
    monkeypatch.setattr(anime, 'cached_get', lambda *a, **kw: feed.encode())
    sources = [{'channel': 'events', 'name': 'local', 'url': 'https://example.org/rss'}]
    with anime.connect(tmp_path/'news.db') as db:
        assert anime.collect(db, None, sources, now, 15)[0] == 1
        anime_ingest.accept(db, inbound(now), now, 15)
        assert {row['intake_mode'] for row in anime.generation_queue(db, 2, now)} == {'local', 'push'}
        assert anime.collect(db, None, sources, now, 15, force=True)[0] == 0
        db.execute("UPDATE anime_articles SET result='{}' WHERE intake_mode='push'")
        monkeypatch.setattr(anime, 'cached_get', lambda *args: pytest.fail('upstream re-fetch'))
        assert anime.refresh_media(db, None, 1)['updated'] == 0
