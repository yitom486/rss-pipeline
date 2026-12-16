"""Initialize the anime database, open worker connections and apply retention."""
import sqlite3

from .. import anime_editorial, anime_ingest, anime_ops, anime_research, anime_retry, anime_site, anime_web
from ..anime_ai import schema as ai_schema
from . import sqlite_queue


def worker_connection(path):
    # Only used after the parent has initialized the file and WAL.
    db = sqlite3.connect(path.resolve().as_uri() + '?mode=rw', uri=True, timeout=30)
    db.row_factory = sqlite3.Row
    return db


def connect(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=30)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA journal_mode=WAL')
    db.executescript('''
        CREATE TABLE IF NOT EXISTS anime_articles (
          id TEXT PRIMARY KEY, url TEXT UNIQUE NOT NULL, source TEXT NOT NULL,
          channel TEXT NOT NULL, title TEXT NOT NULL, excerpt TEXT NOT NULL,
          published_at INTEGER, first_seen INTEGER NOT NULL, material TEXT,
          input_scope TEXT, result TEXT, model TEXT, processed_at INTEGER,
          attempts INTEGER NOT NULL DEFAULT 0, next_retry INTEGER NOT NULL DEFAULT 0,
          last_error TEXT, usage TEXT
        );
        CREATE TABLE IF NOT EXISTS anime_source_checks (
          source TEXT PRIMARY KEY, checked_at INTEGER, status TEXT, candidates INTEGER
        );
    ''')
    columns = {r[1] for r in db.execute('PRAGMA table_info(anime_articles)')}
    migrations = {'language': "TEXT NOT NULL DEFAULT 'zh'", 'content_hash': 'TEXT',
                  'event_data': 'TEXT', 'publication_kind': "TEXT NOT NULL DEFAULT 'article'",
                  'revision': 'INTEGER NOT NULL DEFAULT 1', 'change_note': 'TEXT',
                  'source_published_at': 'INTEGER', 'source_type': 'TEXT', 'images': "TEXT NOT NULL DEFAULT '[]'", 'media_checked_at':'INTEGER NOT NULL DEFAULT 0',
                  'intake_mode':"TEXT NOT NULL DEFAULT 'local'", 'upstream_data':'TEXT','upstream_received_at':'INTEGER',
                  'archived_at':'INTEGER','source_generation':'INTEGER NOT NULL DEFAULT 0','queue_at':'INTEGER'}
    for column, declaration in migrations.items():
        if column not in columns:
            db.execute(f'ALTER TABLE anime_articles ADD COLUMN {column} {declaration}')
    if 'language' not in columns:
        db.execute("UPDATE anime_articles SET language='ja' WHERE channel='anime'")
    db.execute('''CREATE TABLE IF NOT EXISTS anime_article_versions (
        id TEXT PRIMARY KEY, url TEXT NOT NULL, channel TEXT NOT NULL,
        published_at INTEGER NOT NULL, first_seen INTEGER NOT NULL,
        snapshot TEXT NOT NULL, archived_at INTEGER NOT NULL)''')
    sqlite_queue.schema(db)
    anime_site.schema(db)
    anime_retry.schema(db)
    anime_ops.schema(db)
    anime_ingest.schema(db)
    if 'upstream_received_at' not in columns:
        db.execute("""UPDATE anime_articles SET upstream_received_at=(
            SELECT min(b.received_at) FROM anime_ingest_batches b,json_each(b.receipt,'$.items') i
            WHERE json_extract(i.value,'$.articleId')=anime_articles.id)
            WHERE intake_mode='push'""")
    anime_web.schema(db)
    ai_schema(db)
    anime_editorial.schema(db)
    anime_research.schema(db)
    db.commit()
    return db


def prune(db, now, retention):
    cutoff = now - retention * 86400
    count = db.execute('DELETE FROM anime_articles WHERE first_seen < ? OR published_at < ?',
                       (cutoff, cutoff)).rowcount
    count += db.execute('DELETE FROM anime_article_versions WHERE first_seen < ? OR published_at < ?',
                        (cutoff, cutoff)).rowcount
    db.execute('DELETE FROM anime_editorial_reviews WHERE article_id NOT IN (SELECT id FROM anime_articles)')
    db.execute('DELETE FROM anime_article_research WHERE article_id NOT IN (SELECT id FROM anime_articles)')
    db.execute('DELETE FROM anime_lookup_cache WHERE expires_at<?', (now,))
    db.execute('DELETE FROM anime_page_cache WHERE expires_at<?', (now,))
    db.execute('DELETE FROM anime_ingest_batches WHERE received_at<?',(cutoff,))
    db.execute('DELETE FROM anime_ops_alerts WHERE coalesce(resolved_at,last_seen)<?',(cutoff,))
    db.execute('DELETE FROM anime_site_outbox WHERE created_at<? OR expires_at<?',(cutoff,now))
    db.execute('DELETE FROM anime_failure_log WHERE created_at<?',(cutoff,))
    db.execute('DELETE FROM anime_alert_attempts WHERE created_at<?',(cutoff,))
    db.commit()
    return count
