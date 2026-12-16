"""Short read transactions shared by queue and publishing adapters."""
from contextlib import contextmanager


@contextmanager
def snapshot(db):
    nested = db.in_transaction
    if not nested:
        db.execute('BEGIN')
    try:
        yield
    finally:
        if not nested:
            db.rollback()  # release this read snapshot without touching a caller's transaction
