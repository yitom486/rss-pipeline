"""Offline preview of one process's settings. Never start jobs or print destinations."""
import argparse
import json
import os
from pathlib import Path

from . import local_translation
from .clients import acp_bridge
from .core.domain import Intake
from .adapters.tech_sources import fetch_workers


def intake_mode():
    mode = os.getenv('ANIME_INTAKE_MODE', 'local')
    if mode not in Intake:
        raise ValueError('ANIME_INTAKE_MODE must be push, local or hybrid')
    return mode


def preview(channel):
    try:
        draft = local_translation.settings(channel)
    except ValueError:
        raise ValueError('invalid translation settings') from None
    result = {'channel': channel, 'translation': 'loopback' if draft else 'off'}
    if draft and draft[1] is None:
        result['translation'] = draft[0]
    if channel == 'tech':
        return dict(result, agent=acp_bridge.preview('tech'), runtime='codex-native', collector='codex', publisher='telegram', fetchWorkers=fetch_workers(),
                    telegramConfigured=bool(os.getenv('TELEGRAM_BOT_TOKEN') and os.getenv('TELEGRAM_CHAT_ID')))
    mode = intake_mode()
    backend = os.getenv('ANIME_AI_BACKEND', 'http')
    if backend not in ('http', 'acp', 'codex-native'):
        raise ValueError('unknown ANIME_AI_BACKEND')
    if backend in ('acp', 'codex-native'):
        result['agent'] = acp_bridge.preview('anime')
    return dict(result, intake=mode, collectionAllowed=mode != 'push', editor=backend,
                ingestTokenConfigured=bool(os.getenv('ANIME_INGEST_TOKEN')),
                rss=True, websiteConfigured=bool(os.getenv('ANIME_SITE_WEBHOOK_URL')
                                                 and os.getenv('ANIME_SITE_WEBHOOK_TOKEN')))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('channel', choices=['anime', 'tech'])
    parser.add_argument('--env-file', type=Path)
    args = parser.parse_args()
    if args.env_file:
        if not args.env_file.is_file():
            parser.error('missing configuration file')
        from .anime_env import load_env
        load_env(args.env_file)
    try:
        print(json.dumps(preview(args.channel), indent=2))
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
