"""Read published articles, fallback snapshots and delivery versions together."""
import json

from .sqlite_snapshot import snapshot
from ..core.publishing import published


def feed_rows(db, now, retention, channel='all'):
    cutoff = now - retention * 86400
    with snapshot(db):
        current = db.execute("""SELECT * FROM anime_articles WHERE result IS NOT NULL
            AND first_seen >= ? AND published_at >= ? AND (?='all' OR channel=?)""",
            (cutoff, cutoff, channel, channel))
        history = db.execute("""SELECT v.snapshot FROM anime_article_versions v
            WHERE v.first_seen >= ? AND v.published_at >= ? AND (?='all' OR v.channel=?)
            AND NOT EXISTS (SELECT 1 FROM anime_articles a WHERE a.id=v.id AND a.result IS NOT NULL
                            AND a.first_seen>=? AND a.published_at>=?)""",
            (cutoff, cutoff, channel, channel, cutoff, cutoff))
        versions = dict(db.execute('SELECT article_id,max(version) FROM anime_site_outbox GROUP BY article_id'))
        return published((dict(r) for r in current), (json.loads(r[0]) for r in history), versions)
