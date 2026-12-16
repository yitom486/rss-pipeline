"""Indexed, snapshot-consistent selection of a small batch of articles."""
import sqlite3

from .sqlite_snapshot import snapshot
from ..core.domain import Intake, QueueRequest
from ..core.queue import schedule


def schema(db):
    db.executescript("""
        CREATE INDEX IF NOT EXISTS anime_ready_push
        ON anime_articles(coalesce(queue_at,upstream_received_at,first_seen),id,channel,next_retry)
        WHERE intake_mode='push' AND result IS NULL AND archived_at IS NULL AND attempts<3;
        CREATE INDEX IF NOT EXISTS anime_ready_channel
        ON anime_articles(channel,published_at DESC,id,intake_mode,next_retry)
        WHERE result IS NULL AND archived_at IS NULL AND attempts<3;
    """)


class SQLiteQueue:
    def __init__(self, db: sqlite3.Connection, request: QueueRequest):
        self.db = db
        self.request = request

    def upstream(self, limit):
        rows = self.db.execute("""SELECT id FROM anime_articles WHERE intake_mode='push'
            AND result IS NULL AND archived_at IS NULL AND attempts<3 AND next_retry<=?
            AND (?='all' OR channel=?)
            ORDER BY coalesce(queue_at,upstream_received_at,first_seen),id LIMIT ?""",
            (self.request.now, self.request.channel, self.request.channel, limit))
        return [r[0] for r in rows]

    def ranked(self, channel, limit, *, since=None, before=None):
        filters = ['a.channel=?', 'a.next_retry<=?']
        args = [channel, self.request.now]
        if self.request.mode == Intake.HYBRID:
            filters.append("a.intake_mode='local'")
        if since is not None:
            filters.append('a.published_at>=?')
            args.append(since)
        if before is not None:
            filters.append('a.published_at<?')
            args.append(before)
        if channel == 'anime':
            filters.append("(a.intake_mode='push' OR (r.decision='publish' AND r.score>=?))")
            args.append(self.request.min_score)
        rows = self.db.execute(f"""SELECT a.id FROM anime_articles a LEFT JOIN anime_editorial_reviews r
            ON r.article_id=a.id WHERE a.result IS NULL AND a.archived_at IS NULL AND a.attempts<3
            AND {' AND '.join(filters)}
            ORDER BY a.published_at DESC,coalesce(r.score,0) DESC,a.id LIMIT ?""", (*args, limit))
        return [r[0] for r in rows]

    def identities(self):
        with snapshot(self.db):
            return schedule(self, self.request)

    def load(self):
        with snapshot(self.db):
            ids = schedule(self, self.request)
            if not ids:
                return []
            marks = ','.join('?' for _ in ids)
            rows = self.db.execute(f"""SELECT a.*,coalesce(r.score,0) AS editorial_score
                FROM anime_articles a LEFT JOIN anime_editorial_reviews r ON r.article_id=a.id
                WHERE a.id IN ({marks})""", ids)
            articles = {r['id']: r for r in rows}
            return [articles[key] for key in ids]
