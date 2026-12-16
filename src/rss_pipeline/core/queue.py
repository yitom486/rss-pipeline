"""Select identities first. Loading large article bodies is the adapter's job."""
from .domain import Intake, QueueRequest
from .ports import QueueIndex


def schedule(index: QueueIndex, request: QueueRequest) -> list[str]:
    limit = request.limit
    if not limit:
        return []
    if request.mode == Intake.PUSH:
        return index.upstream(limit)
    pushed = index.upstream(limit) if request.mode == Intake.HYBRID else []
    slots = limit - min(len(pushed), max(1, limit // 2))
    if not slots:
        return pushed[:limit]
    if request.channel == 'events':
        selected = index.ranked('events', slots)
    else:
        events = index.ranked('events', 1) if request.channel == 'all' else []
        fresh_slots = slots - int(bool(events) and slots > 1)
        yesterday = request.now - 86400
        selected = index.ranked('anime', fresh_slots, since=yesterday)
        if len(selected) < fresh_slots:
            selected.extend(index.ranked('anime', 1, before=yesterday))
        if len(selected) < slots:
            selected.extend(events)
    return pushed[:limit - len(selected)] + selected
