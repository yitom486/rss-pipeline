"""Run network calls in a bounded pool. Only the calling thread accesses the owner or SQLite."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import os

from ..core.domain import Story, SourceResult


def fetch_workers():
    try:
        value = int(os.getenv('NEWS_FETCH_WORKERS', '4'))
    except ValueError:
        raise ValueError('NEWS_FETCH_WORKERS must be an integer from 1 to 8') from None
    if not 1 <= value <= 8:
        raise ValueError('NEWS_FETCH_WORKERS must be an integer from 1 to 8')
    return value


class FeedReader:
    def __init__(self, fetch, progress, workers):
        self.fetch = fetch
        self.progress = progress
        self.workers = workers

    def _one(self, source):
        try:
            rows = self.fetch(source.route, source.limit)
            return SourceResult(source, tuple(Story(*row) for row in rows))
        except Exception:
            # Never expose exceptions containing a private feed URL.
            return SourceResult(source, failed=True)

    def read(self, sources):
        if not sources:
            return
        with ThreadPoolExecutor(max_workers=min(self.workers, len(sources)),
                                thread_name_prefix='news-source') as pool:
            pending = []
            for source in sources:
                self.progress(f'正在获取 {source.name}')
                pending.append(pool.submit(self._one, source))
            for future in as_completed(pending):
                result = future.result()
                if result.failed:
                    self.progress(f'{result.source.name} 获取失败，其他来源继续处理', 'failed')
                else:
                    self.progress(f'{result.source.name} 已返回 {len(result.stories)} 条候选')
                yield result


class SQLiteHistory:
    def __init__(self, connect):
        self.connect = connect

    def known(self, urls):
        keys = list(urls)
        known = set()
        with self.connect() as db:
            for start in range(0, len(keys), 500):
                batch = keys[start:start + 500]
                marks = ','.join('?' for _ in batch)
                known.update(row[0] for row in db.execute(
                    f'SELECT url FROM items WHERE url IN ({marks})', batch))
        return known
