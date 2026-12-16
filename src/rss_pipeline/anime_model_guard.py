"""Fail-closed, DeepSeek-only relay for the isolated anime ACP process."""
from __future__ import annotations

import asyncio
from contextlib import suppress
import json
import os
from pathlib import Path
import re
import struct

import httpx

MODEL = 'deepseek-v4.1-flash'
UPSTREAM = 'https://opencode.ai/inference/go/openai/v1/responses'
GUARD_SOCKET = '/run/anime-rss-model-guard/guard.sock'
PORT = 18761
MAX_BODY = 2 * 1024 * 1024


def validate_body(raw):
    def unique(pairs):
        out = {}
        for key, value in pairs:
            if key in out:
                raise ValueError('duplicate JSON key')
            out[key] = value
        return out
    value = json.loads(raw, object_pairs_hook=unique)
    if not isinstance(value, dict) or value.get('model') != MODEL:
        raise ValueError('model is not permitted')
    reasoning = value.get('reasoning') or {}
    if not isinstance(reasoning, dict):
        raise ValueError('invalid reasoning')
    reasoning['effort'] = 'high'
    value['reasoning'] = reasoning
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode()


async def read_body(reader, headers):
    if headers.get('transfer-encoding', '').lower() == 'chunked':
        body = bytearray()
        while True:
            line = await reader.readline()
            size = int(line.split(b';', 1)[0].strip(), 16)
            if size == 0:
                while (await reader.readline()).strip():
                    pass
                break
            if len(body) + size > MAX_BODY:
                raise ValueError('body too large')
            body.extend(await reader.readexactly(size))
            if await reader.readexactly(2) != b'\r\n':
                raise ValueError('invalid chunk')
        return bytes(body)
    size = int(headers.get('content-length', '-1'))
    if size < 0 or size > MAX_BODY:
        raise ValueError('invalid content length')
    return await reader.readexactly(size)


async def listener(reader, writer, socket_path=GUARD_SOCKET):
    remote = None
    try:
        head = await asyncio.wait_for(reader.readuntil(b'\r\n\r\n'), 15)
        lines = head.decode('latin1').split('\r\n')
        if lines[0].split()[:2] != ['POST', '/v1/responses']:
            raise ValueError('invalid route')
        headers = {}
        for line in lines[1:]:
            if line:
                key, value = line.split(':', 1)
                key = key.strip().lower()
                if key in headers:
                    raise ValueError('duplicate header')
                headers[key] = value.strip()
        raw = validate_body(await read_body(reader, headers))
        session = headers.get('x-opencode-session', '')
        if not re.fullmatch(r'[A-Za-z0-9_-]{0,128}', session):
            raise ValueError('invalid session')
        envelope = json.dumps({'body': raw.decode(), 'session': session}).encode()
        if len(envelope) > MAX_BODY:
            raise ValueError('body too large')
        relay_reader, remote = await asyncio.open_unix_connection(socket_path)
        remote.write(struct.pack('!I', len(envelope)) + envelope)
        await remote.drain()
        while chunk := await relay_reader.read(65536):
            writer.write(chunk)
            await writer.drain()
    except (ValueError, KeyError, json.JSONDecodeError, OSError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, asyncio.TimeoutError):
        with suppress(OSError):
            writer.write(b'HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n')
            await writer.drain()
    finally:
        if remote:
            remote.close()
            with suppress(OSError):
                await remote.wait_closed()
        writer.close()
        with suppress(OSError):
            await writer.wait_closed()


async def relay(reader, writer, client, api_key):
    try:
        size = struct.unpack('!I', await asyncio.wait_for(reader.readexactly(4), 15))[0]
        if size > MAX_BODY:
            raise ValueError('body too large')
        envelope = json.loads(await asyncio.wait_for(reader.readexactly(size), 15))
        session = envelope.get('session', '')
        if not isinstance(session, str) or not re.fullmatch(r'[A-Za-z0-9_-]{0,128}', session):
            raise ValueError('invalid session')
        body = validate_body(envelope['body'])
        data=json.loads(body)
        tools=data.get('tools',[])
        tool_names=[str(t.get('name') or (t.get('function') or {}).get('name') or '') for t in tools if isinstance(t,dict)] if isinstance(tools,list) else []
        print(json.dumps({'event':'model_request_allowed','model':MODEL,'effort':'high','session_id':session,
                          'tool_names':tool_names}), flush=True)
        headers = {
            'Authorization': 'Bearer ' + api_key, 'Content-Type': 'application/json',
            'Accept': 'text/event-stream, application/json', 'Accept-Encoding': 'identity',
        }
        if session:
            headers['x-opencode-session'] = session
        async with client.stream('POST', UPSTREAM, content=body, headers=headers) as response:
            content_type = response.headers.get('content-type', 'application/json').replace('\r', '').replace('\n', '')
            writer.write(f'HTTP/1.1 {response.status_code} Response\r\nContent-Type: {content_type}\r\nConnection: close\r\n\r\n'.encode())
            await writer.drain()
            async for chunk in response.aiter_raw():
                writer.write(chunk)
                await writer.drain()
    except (KeyError, TypeError, ValueError, json.JSONDecodeError, OSError, httpx.HTTPError, asyncio.IncompleteReadError, asyncio.TimeoutError):
        with suppress(OSError):
            writer.write(b'HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n')
            await writer.drain()
    finally:
        writer.close()
        with suppress(OSError):
            await writer.wait_closed()


async def serve_guard():
    from .anime_env import load_env
    load_env(Path('/root/.config/anime-rss/env'))
    key = os.environ.get('OPENCODE_API_KEY')
    if not key:
        raise SystemExit('missing_OPENCODE_API_KEY')
    path = Path(GUARD_SOCKET)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    async with httpx.AsyncClient(timeout=httpx.Timeout(600, connect=30), trust_env=False) as client:
        server = await asyncio.start_unix_server(lambda r, w: relay(r, w, client, key), str(path), limit=MAX_BODY + 8192)
        path.chmod(0o600)
        try:
            async with server:
                await server.serve_forever()
        finally:
            path.unlink(missing_ok=True)


if __name__ == '__main__':
    asyncio.run(serve_guard())
