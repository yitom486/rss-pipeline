"""Anime and exhibition source cadence, failure isolation and freshness rules."""
from .ports import CollectionStore, Collector


class SourceFailure(Exception):
    """One source failed. Only a safe, non-sensitive status code crosses this port."""


def next_check(channel, previous, now, interval):
    if not previous:
        return None
    checked, status = previous
    if status not in ('ok', 'stale', 'empty_feed'):
        interval = min(interval, 3600)
    tolerance = 45 if channel == 'anime' and interval == 900 else 0
    return checked + interval if checked + interval - tolerance > now else None


def collect(sources, reader: Collector, store: CollectionStore, now: int, retention: int, force=False):
    sources = list(sources)
    names = set()
    for source in sources:
        if not isinstance(source, dict) or not isinstance(source.get('name'), str) or not source['name'].strip():
            raise ValueError('missing source name')
        if not isinstance(source.get('kind', 'rss'), str):
            raise ValueError('invalid source kind')
        if source['name'] in names or source.get('channel') not in ('anime', 'events'):
            raise ValueError('duplicate source name or invalid channel')
        names.add(source['name'])
        interval = source.get('interval_seconds', 900)
        if type(interval) is not int or interval < 60:
            raise ValueError('invalid source interval_seconds')
    added, checks = 0, []
    for source in sources:
        name, channel = source['name'], source['channel']
        interval = source.get('interval_seconds', 43200 if channel == 'events' else 900)
        due = None if force else next_check(channel, store.last_check(name), now, interval)
        if due:
            checks.append({'source': name, 'status': 'not_due', 'next_check': due})
            continue
        try:
            items = reader.fetch(source)
        except SourceFailure as error:
            status, items = str(error), []
        else:
            status = 'ok' if items else 'empty_feed'
            if items and all(i['published_at'] is None or i['published_at'] < now - retention * 86400
                             for i in items):
                status = 'stale'
        added += store.save(name, now, retention, status, items)
        checks.append({'source': name, 'status': status, 'candidates': len(items)})
    return added, checks
