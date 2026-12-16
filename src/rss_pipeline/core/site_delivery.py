"""Website retries use an immutable event ID and require a matching acknowledgement."""
from collections.abc import Callable

from .ports import SiteOutbox, SitePublisher


def dispatch(store: SiteOutbox, publisher: SitePublisher, clock: Callable[[], int],
             limit: int, attempts: int, retry_seconds: int):
    report = {'delivered': 0, 'failed': 0}
    for key in store.due(clock(), limit):
        started = clock()
        job = store.claim(key, started)
        if job is None:
            continue
        failure = publisher.send(job, started)
        finished = clock()
        if failure is None:
            if store.delivered(job, finished):
                report['delivered'] += 1
            continue
        delay = max(retry_seconds, min(86400, failure.retry_after))
        if store.failed(job, finished, failure, delay, job.attempts + 1 >= attempts):
            report['failed'] += 1
            if failure.shared:
                break
    return report
