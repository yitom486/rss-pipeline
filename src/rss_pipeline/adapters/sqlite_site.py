"""Lease a single immutable delivery snapshot; stale responses cannot change later attempts."""
import json

from .. import anime_retry
from ..core.domain import SiteJob


# Recheck during the atomic claim too. An older version can be leased by
# another process or sleeping through a retry while unrelated articles run.
_IN_ORDER = """NOT EXISTS (
    SELECT 1 FROM anime_site_outbox AS older
    WHERE older.article_id=anime_site_outbox.article_id AND older.version<anime_site_outbox.version
    AND older.delivered_at IS NULL AND older.archived_at IS NULL AND older.attempts<?
    AND older.expires_at>=?)"""


class SQLiteSiteOutbox:
    def __init__(self, db, destination):
        self.db = db
        self.destination = destination

    def blocked_until(self, now):
        row = self.db.execute("""SELECT blocked_until FROM anime_site_delivery_state
            WHERE destination_key=? AND blocked_until>?""", (self.destination, now)).fetchone()
        return row[0] if row else None

    def due(self, now, limit):
        rows = self.db.execute(f"""SELECT event_id FROM anime_site_outbox
            WHERE delivered_at IS NULL AND archived_at IS NULL AND attempts<?
            AND next_retry<=? AND lease_until<=? AND expires_at>=?
            AND {_IN_ORDER}
            ORDER BY CASE WHEN attempts>0 THEN next_retry ELSE created_at END,version LIMIT ?""",
            (anime_retry.MAX_ATTEMPTS, now, now, now, anime_retry.MAX_ATTEMPTS, now, max(0, limit)))
        return [row[0] for row in rows]

    def claim(self, event_id, now):
        with self.db as db:
            row = db.execute(f"""UPDATE anime_site_outbox SET lease_until=?
                WHERE event_id=? AND delivered_at IS NULL AND archived_at IS NULL AND attempts<?
                AND lease_until<=? AND next_retry<=? AND expires_at>=?
                AND {_IN_ORDER}
                AND NOT EXISTS (SELECT 1 FROM anime_site_delivery_state
                                WHERE destination_key=? AND blocked_until>?)
                RETURNING event_id, article_id, version, payload, attempts, lease_until""",
                (now+120, event_id, anime_retry.MAX_ATTEMPTS, now, now, now, anime_retry.MAX_ATTEMPTS, now, self.destination, now)).fetchone()
            return SiteJob(*row) if row else None

    def delivered(self, job, now):
        with self.db as db:
            changed = db.execute("""UPDATE anime_site_outbox SET attempts=attempts+1,
                delivered_at=?,lease_until=0,last_error=NULL WHERE event_id=? AND lease_until=?
                AND attempts=? AND delivered_at IS NULL AND archived_at IS NULL""",
                (now, job.event_id, job.lease_until, job.attempts)).rowcount
            if changed:
                db.execute('DELETE FROM anime_site_delivery_state WHERE destination_key=? AND blocked_until<=?',
                           (self.destination, now))
            return bool(changed)

    def failed(self, job, now, failure, delay, archive):
        with self.db as db:
            changed = db.execute("""UPDATE anime_site_outbox SET attempts=attempts+1,next_retry=?,
                lease_until=0,last_error=?,archived_at=? WHERE event_id=? AND lease_until=?
                AND attempts=? AND delivered_at IS NULL AND archived_at IS NULL""",
                (0 if archive else now+delay, failure.code, now if archive else None,
                 job.event_id, job.lease_until, job.attempts)).rowcount
            if not changed:
                return False
            anime_retry.record(db, 'website_delivery', job.event_id, job.attempts+1, failure.code, now)
            if failure.shared:
                db.execute("""INSERT INTO anime_site_delivery_state VALUES (?,?,?)
                    ON CONFLICT(destination_key) DO UPDATE SET blocked_until=excluded.blocked_until,
                    last_error=excluded.last_error WHERE excluded.blocked_until>blocked_until""",
                    (self.destination, now+delay, failure.code))
        print(json.dumps({'stage': 'website_delivery', 'eventId': job.event_id, 'error': failure.code}))
        return True
