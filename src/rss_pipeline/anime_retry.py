"""One shared automatic attempt budget and safe failure history."""
MAX_ATTEMPTS=3
RETRY_SECONDS=30


def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS anime_failure_log (
        id INTEGER PRIMARY KEY,stage TEXT NOT NULL,task_id TEXT NOT NULL,
        attempt INTEGER NOT NULL,error TEXT NOT NULL,created_at INTEGER NOT NULL)''')


def record(db,stage,identity,attempt,error,now):
    db.execute('INSERT INTO anime_failure_log(stage,task_id,attempt,error,created_at) VALUES (?,?,?,?,?)',
               (stage,identity,attempt,str(error),now))
