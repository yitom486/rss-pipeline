"""Bounded JSON inference through the configured editorial backend."""
import json
import os
import re
import time
import hashlib
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

import httpx
from .anime_retry import RETRY_SECONDS
from .core.domain import AIError


def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS anime_provider_backoff (
        provider TEXT PRIMARY KEY, until_at INTEGER NOT NULL, reason TEXT NOT NULL)''')


def backend():
    name = os.getenv('ANIME_AI_BACKEND', 'http')
    if name not in ('http', 'acp', 'codex-native'):
        raise AIError('AI_unknown_backend')
    return name


def provider_key():
    if backend() == 'codex-native':
        return hashlib.sha256(('codex-native|' + os.getenv('ANIME_CODEX_MODEL', '').strip()).encode()).hexdigest()
    value=os.environ.get('OPENCODE_BASE_URL','https://opencode.ai/inference/go/openai/v1')+'|'+os.environ.get('ANIME_MODEL','deepseek-v4.1-flash')
    return hashlib.sha256(value.encode()).hexdigest()


def cooldown_until(db, now):
    row=db.execute('SELECT until_at FROM anime_provider_backoff WHERE provider=? AND until_at>?',
                   (provider_key(),now)).fetchone()
    return row['until_at'] if row else 0


def record_backoff(db, error, now):
    if str(error) not in ('AI_HTTP_429','AI_quota_exhausted'):
        return 0
    delay=max(RETRY_SECONDS,min(86400,int(error.retry_after or (3600 if str(error)=='AI_quota_exhausted' else RETRY_SECONDS))))
    until=max(cooldown_until(db,now),now+delay)
    db.execute('INSERT OR REPLACE INTO anime_provider_backoff VALUES (?,?,?)',(provider_key(),until,str(error)))
    db.commit()
    return until


def request_json(client, instructions, payload, session, max_output_tokens=4500):
    selected = backend()
    if selected == 'codex-native':
        from .clients.codex_editor import generate
        return generate(instructions, payload, max_output_tokens)
    if selected == 'acp':
        from .anime_acp import request_json as acp_request
        return acp_request(instructions,payload,session,max_output_tokens)
    key = os.environ.get('OPENCODE_API_KEY', '')
    if not key:
        raise AIError('missing_OPENCODE_API_KEY')
    model = os.environ.get('ANIME_MODEL', 'deepseek-v4.1-flash')
    base = os.environ.get('OPENCODE_BASE_URL', 'https://opencode.ai/inference/go/openai/v1')
    if urlsplit(base).scheme != 'https':
        raise AIError('AI_endpoint_requires_HTTPS')
    try:
        response = client.post(base.rstrip('/') + '/responses',
            headers={'Authorization': 'Bearer ' + key, 'x-opencode-session': session},
            json={'model': model, 'instructions': instructions,
                  'input': json.dumps(payload, ensure_ascii=False),
                  'reasoning': {'effort': os.environ.get('ANIME_REASONING', 'high')},
                  'max_output_tokens': max_output_tokens, 'store': False}, timeout=300)
    except httpx.HTTPError:
        raise AIError('AI_transport_error') from None
    if response.status_code != 200:
        retry=None
        if response.status_code==429:
            value=response.headers.get('retry-after','')
            try:
                retry=int(value) if value.isdigit() else max(0,int(parsedate_to_datetime(value).timestamp()-time.time()))
            except (ValueError,TypeError,OverflowError):
                pass
            code='AI_HTTP_429'
            try:
                error=response.json().get('error',{})
                message=error.get('message','') if isinstance(error,dict) else ''
                if any(term in message.lower() for term in ('usage limit exceeded','quota exceeded','insufficient quota','allowance exceeded')):
                    code='AI_quota_exhausted'
            except (ValueError,AttributeError):
                pass
            raise AIError(code,retry_after=retry)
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
