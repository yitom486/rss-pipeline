import asyncio

import pytest

from rss_pipeline import anime_acp
from rss_pipeline.anime_ai import AIError


def test_429_never_switches_to_old_fallback(tmp_path, monkeypatch):
    monkeypatch.setenv('ANIME_FALLBACK_MODEL', 'muse-spark-1.3-contributor')
    async def run():
        acp = anime_acp.ACPProcess(tmp_path, {})
        calls = []
        async def once(request, timeout, model, channel):
            calls.append(model)
            raise AIError('AI_HTTP_429', 1800)
        acp.generate_once = once
        for _ in range(2):
            with pytest.raises(AIError, match='AI_HTTP_429'):
                await acp.generate({'payload': {'channel': 'anime'}})
        assert calls == ['deepseek-v4.1-flash'] * 2
        assert acp.fallback_model is None
    asyncio.run(run())


@pytest.mark.parametrize('model', ['muse-spark-1.3-contributor', 'gpt-6-luna'])
def test_explicit_override_is_rejected(tmp_path, model):
    async def run():
        acp = anime_acp.ACPProcess(tmp_path, {})
        with pytest.raises(AIError, match='AI_ACP_model_unavailable'):
            await acp.generate({'model_override': model, 'payload': {'channel': 'anime'}})
    asyncio.run(run())
