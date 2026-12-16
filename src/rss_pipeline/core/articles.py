"""Stable article identities, source dates and event revision descriptions."""
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import hashlib
import json
from zoneinfo import ZoneInfo

CN = ZoneInfo('Asia/Shanghai')


def timestamp(value, default_tz=timezone.utc):
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        try:
            dt = parsedate_to_datetime(value)
        except (ValueError, TypeError):
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=default_tz)
    return int(dt.timestamp())


def fingerprint(item):
    event = item.get('event_data')
    if isinstance(event, str):
        event = json.loads(event)
    if event:
        event = {k: v for k, v in event.items() if k != 'source_page'}
    # First-observed timestamps and scraped counters never create a revision.
    payload = {'title': item['title'], 'excerpt': item['excerpt'], 'event': event}
    if item.get('input_scope') == 'article' and item['channel'] == 'events':
        payload['material'] = item.get('material')
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def describe_change(old, new):
    before = json.loads(old.get('event_data') or 'null') or {}
    after = new.get('event_data') or {}
    changes = []
    labels = {'start': '开始时间', 'end': '结束时间', 'region': '地区', 'venue': '场馆', 'status': '状态'}
    for field, label in labels.items():
        if before.get(field) != after.get(field):
            left, right = before.get(field), after.get(field)
            if field in ('start', 'end'):
                left = datetime.fromtimestamp(left, CN).isoformat() if left else '未注明'
                right = datetime.fromtimestamp(right, CN).isoformat() if right else '未注明'
            changes.append(f'{label}：{left or "未注明"} → {right or "未注明"}')
    if old['title'] != new['title']:
        changes.append('标题发生变化')
    return '；'.join(changes) or '来源摘要或正文有更新，详见原始链接'
