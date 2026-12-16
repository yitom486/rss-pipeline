"""Select the SDK bridge or the original transport, without fallback on failure."""
import json
import os
from pathlib import Path
import shutil

BRIDGE = Path(__file__).resolve().parents[3] / 'sidecars' / 'acp' / 'bridge.mjs'


def transport(channel):
    if channel not in ('anime', 'tech'):
        raise ValueError('invalid ACP channel')
    mode = os.getenv(channel.upper() + '_ACP_TRANSPORT', 'sdk')
    if mode not in ('sdk', 'direct'):
        raise ValueError('ACP transport must be sdk or direct')
    return mode


def installed_version():
    try:
        package = BRIDGE.parent / 'node_modules/@yitom/acp-client/package.json'
        return json.loads(package.read_text())['version']
    except (OSError, ValueError, TypeError, KeyError):
        return None


def preview(channel):
    mode = transport(channel)
    if mode == 'direct':
        return {'transport': 'direct'}
    version = installed_version()
    return {'transport': 'sdk', 'version': version,
            'installed': bool(shutil.which('bun') and BRIDGE.is_file() and version == '0.4.9')}


def command(channel, target, *, native=None):
    if transport(channel) == 'direct':
        return target
    bun = shutil.which('bun')
    if not bun or not BRIDGE.is_file() or installed_version() != '0.4.9':
        raise RuntimeError('ACP SDK unavailable: run bun install --frozen-lockfile in sidecars/acp')
    if native is None:
        native = channel == 'tech'
    runtime = 'codex-native' if native else 'opencode-v2'
    return [bun, '--no-env-file', '--no-install', str(BRIDGE), runtime, *target]
