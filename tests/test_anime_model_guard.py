import asyncio
import json
import struct

import httpx
import pytest

from rss_pipeline import anime_acp, anime_model_guard as guard
from rss_pipeline.anime_ai import AIError


@pytest.mark.parametrize('body', [b'{"model":"gpt-6-luna"}', b'{"model":"muse-spark-1.3-contributor"}',
                                  b'{"model":"deepseek-v4.1-flash","model":"gpt-6-luna"}', b'{}'])
def test_disallowed_or_ambiguous_models_rejected(body):
    with pytest.raises(ValueError):
        guard.validate_body(body)


def test_fixed_config_and_agents(monkeypatch):
    monkeypatch.setenv('ANIME_FALLBACK_MODEL', 'muse-spark-1.3-contributor')
    cfg = anime_acp.configuration(guard.MODEL)
    assert list(cfg['providers']['anime-locked']['models']) == [guard.MODEL]
    for name in ('title', 'summary', 'compaction', 'anime-editor'):
        assert cfg['agents'][name]['model'] == 'anime-locked/deepseek-v4.1-flash#high'
    with pytest.raises(AIError, match='AI_model_not_allowed'):
        anime_acp.configuration('gpt-6-luna')


def test_relay_refuses_disallowed_model_before_upstream(tmp_path):
    async def run():
        calls = []
        async def upstream(request):
            calls.append(json.loads(request.content))
            return httpx.Response(200, text='allowed')
        async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as client:
            server = await asyncio.start_unix_server(lambda r, w: guard.relay(r, w, client, 'fake'), str(tmp_path/'relay.sock'))
            async with server:
                for model, expected in [('gpt-6-luna', 502), (guard.MODEL, 200)]:
                    reader, writer = await asyncio.open_unix_connection(str(tmp_path/'relay.sock'))
                    payload = json.dumps({'body': json.dumps({'model': model}), 'session': 'ses_test'}).encode()
                    writer.write(struct.pack('!I', len(payload)) + payload)
                    await writer.drain()
                    assert f' {expected} '.encode() in await reader.read()
                    writer.close()
                    await writer.wait_closed()
            assert calls == [{'model': guard.MODEL, 'reasoning': {'effort': 'high'}}]
    asyncio.run(run())
