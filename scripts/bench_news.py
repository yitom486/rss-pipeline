"""Offline comparative benchmark. No application database, model or network."""
import json
import os
from pathlib import Path
from statistics import median
import tempfile
from contextlib import closing
from time import perf_counter, sleep
import tracemalloc
from unittest.mock import patch

from rss_pipeline import anime, codex_agent, config

NOW = 1800000000


def measure(fn):
    fn()
    samples = []
    for _ in range(7):
        start = perf_counter()
        fn()
        samples.append(1000 * (perf_counter() - start))
    tracemalloc.start()
    fn()
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    return {'median_ms': round(median(samples), 2), 'peak_python_kib': round(peak / 1024)}


def main():
    with tempfile.TemporaryDirectory() as folder, closing(anime.connect(Path(folder)/'bench.db')) as db:
        db.executemany("""INSERT INTO anime_articles
            (id,url,source,title,channel,excerpt,published_at,first_seen,material,intake_mode)
            VALUES (?,?, 'test','news','events','text',?,?,?,?)""",
            ((str(i), f'https://example.org/{i}', NOW-i, NOW-i, 'x'*8192,
              'local' if i%2 else 'push') for i in range(2400)))
        db.commit()
        results = {}
        for mode in ('local','hybrid','push'):
            with patch.dict(os.environ, ANIME_INTAKE_MODE=mode):
                results[mode] = measure(lambda: anime.generation_queue(db, 6, NOW, 'events'))
        db.execute("UPDATE anime_articles SET result='{}',material=NULL")
        db.executemany("INSERT INTO anime_article_versions VALUES (?, '', 'events',?,?,?,?)",
                       ((str(i), NOW, NOW, json.dumps({'id': str(i), 'result': '{}'}), NOW)
                        for i in range(1200)))
        db.commit()
        results['history'] = measure(lambda: anime.feed_rows(db, NOW, 15))

    def fetch(route, limit):
        sleep(.01)
        return [('sample', route, 'text')]

    sources = [(str(i), f'https://{i}.example.org/', 1) for i in range(10)]
    with patch.object(config, 'SOURCES', sources), patch.object(codex_agent.feeds, 'fetch', fetch), \
            patch.object(codex_agent, '_progress'), patch.dict(os.environ, NEWS_FETCH_WORKERS='4'), \
            patch.dict(codex_agent._bindings, bench={'chat_id': 'test', 'session_id': None}):
        results['tech_10x10ms'] = measure(lambda: codex_agent._tool('bench', 'news_refresh', {}))
    print(json.dumps(results))


if __name__ == '__main__':
    main()
