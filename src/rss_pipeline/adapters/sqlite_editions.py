"""Commit the winning edition, its observed evidence and the website event together."""
import json
import time


class SQLiteEditions:
    def __init__(self, db, enqueue, retention):
        self.db = db
        self.enqueue = enqueue
        self.retention = retention

    def current(self, item):
        return self.db.execute(
            'SELECT 1 FROM anime_articles WHERE id=? AND source_generation=? AND result IS ?',
            (item['id'], item['source_generation'], item['result'])).fetchone() is not None

    def publish(self, item, edition, now):
        with self.db as db:
            ready = db.execute("""UPDATE anime_articles SET result=?,model=?,usage=?,processed_at=?,
                material=?,input_scope=?,attempts=attempts+1,last_error=NULL
                WHERE id=? AND source_generation=? AND result IS ? RETURNING *""",
                (json.dumps(edition.content, ensure_ascii=False), edition.model, json.dumps(edition.usage),
                 now, item['material'], item['input_scope'], item['id'], item['source_generation'],
                 item['result'])).fetchone()
            if ready is None:
                return False
            checked = int(time.time())
            if edition.evidence is not None:
                db.execute('INSERT OR REPLACE INTO anime_article_research VALUES (?,?,?,?,?,?)',
                           (item['id'], json.dumps(edition.evidence, ensure_ascii=False), edition.model,
                            '{}', checked, checked + 30 * 86400))
            self.enqueue(db, ready, checked, self.retention)
        return True
