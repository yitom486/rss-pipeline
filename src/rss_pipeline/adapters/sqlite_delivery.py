"""Use one connection per serialized run. Commit each claim before network I/O."""
import time

from .. import db
from ..core.domain import Digest


class DeliveryStore:
    def __init__(self, connection):
        self.connection = connection

    def pending(self):
        with self.connection as c:
            c.execute("""UPDATE items SET delivery_status='unknown',delivery_error='进程中断，需确认是否已送达'
                         WHERE delivery_status='sending'""")
            return [r[0] for r in c.execute("""SELECT id FROM items
                    WHERE delivery_status IN ('queued','failed') AND status!='discarded'
                    ORDER BY id LIMIT 20""")]

    def claim(self, item_id):
        with self.connection as c:
            row = c.execute("""UPDATE items SET delivery_status='sending', delivery_error='',
                       updated_at=?, delivery_attempts=delivery_attempts+1
                       WHERE id=? AND delivery_status IN ('queued','failed') AND status!='discarded'
                       RETURNING id, source, zh_title, zh_summary, url, collection_task_id""",
                       (int(time.time()), item_id)).fetchone()
            return Digest(*row) if row else None

    def failed(self, item_id, state, reason):
        with self.connection as c:
            db.set_delivery(c, item_id, state, reason)

    def sent(self, item_id, receipt):
        with self.connection as c:
            db.set_tg_message_id(c, item_id, receipt)
