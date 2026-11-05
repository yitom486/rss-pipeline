"""Bounded JSON inference through the user-configured OpenCode v2 gateway."""
import json
import os
import re
from urllib.parse import urlsplit

import httpx


class AIError(Exception):
    """Safe error code, never raw response bodies or credentials."""


def request_json(client, instructions, payload, session, max_output_tokens=4500):
    key = os.environ.get('OPENCODE_API_KEY', '')
    if not key:
        raise AIError('missing_OPENCODE_API_KEY')
    model = os.environ.get('ANIME_MODEL', 'muse-spark-1.3-contributor')
    base = os.environ.get('OPENCODE_BASE_URL', 'https://opencode.ai/inference/go/openai/v1')
    if urlsplit(base).scheme != 'https':
        raise AIError('AI_endpoint_requires_HTTPS')
    try:
        response = client.post(base.rstrip('/') + '/responses',
            headers={'Authorization': 'Bearer ' + key, 'x-opencode-session': session},
            json={'model': model, 'instructions': instructions,
                  'input': json.dumps(payload, ensure_ascii=False),
                  'reasoning': {'effort': os.environ.get('ANIME_REASONING', 'medium')},
                  'max_output_tokens': max_output_tokens, 'store': False}, timeout=120)
    except httpx.HTTPError:
        raise AIError('AI_transport_error') from None
    if response.status_code != 200:
        raise AIError('AI_HTTP_' + str(response.status_code))
    try:
        data = response.json()
        if data.get('status') != 'completed':
            raise AIError('AI_incomplete_response')
        text = ''.join(c.get('text', '') for o in data.get('output', [])
                       for c in o.get('content', []) if c.get('type') == 'output_text')
        text = re.sub(r'^```(?:json)?\s*|\s*```$', '', text.strip())
        result = json.loads(text)
        if not isinstance(result, dict):
            raise AIError('AI_invalid_JSON')
        return result, data.get('usage', {}), model
    except (ValueError, KeyError, TypeError, AttributeError):
        raise AIError('AI_invalid_JSON') from None
