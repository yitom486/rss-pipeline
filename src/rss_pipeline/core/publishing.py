"""Select a single published revision per identity and build channel views."""
from .ports import FeedOutput


def published(current, historical, versions):
    rows = list(current)
    seen = {r['id'] for r in rows}
    for old in historical:
        if old.get('result') and old['id'] not in seen:
            rows.append(old)
            seen.add(old['id'])
    for row in rows:
        if row['id'] in versions:
            row['delivery_version'] = versions[row['id']]
    return sorted(rows, key=lambda r: (r['published_at'], r['id']), reverse=True)


def publish_channels(rows: list[dict], output: FeedOutput) -> int:
    for channel in ('all', 'anime', 'events'):
        output.write(channel, rows if channel == 'all' else [r for r in rows if r['channel'] == channel])
    return len(rows)
