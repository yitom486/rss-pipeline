"""SQLite persistence for both host collection and authorized upstream batches."""
import hashlib
import json
import os
from urllib.parse import urlsplit

from ..core.articles import describe_change, fingerprint
from ..core.urls import BatchError, public_url


def ingest(db, items, now, retention, commit=True):
    accepted = 0
    hybrid = os.getenv('ANIME_INTAKE_MODE') == 'hybrid'
    for item in items:
        date = item['published_at']
        # Unknown/future dates are held back, rather than labelled breaking news.
        if date is None or date < now - retention * 86400 or date > now + 300:
            continue
        language = item.get('language', 'ja' if item['channel'] == 'anime' else 'zh')
        event_data = json.dumps(item.get('event_data'), ensure_ascii=False, sort_keys=True)
        if hybrid and 'upstream' not in item and not urlsplit(item['url']).fragment.startswith('title-'):
            try:
                item = {**item, 'url': public_url(item['url'])}
            except BatchError:
                continue
        # Serialize the read/replace with the incoming batch writer.
        if not db.in_transaction:
            db.execute('BEGIN IMMEDIATE')
        old = db.execute('SELECT * FROM anime_articles WHERE url=?', (item['url'],)).fetchone()
        # A local refresh must never replace a managed upstream revision.
        if old and old['intake_mode'] == 'push':
            continue
        if (old and old['input_scope'] == 'article' and not item.get('material')
                and old['title'] == item['title'] and old['excerpt'] == item['excerpt']):
            # A transient detail fetch failure is not a source-content change.
            item = {**item, 'material': old['material'], 'input_scope': 'article'}
        content_hash = fingerprint(item)
        revision, first_seen, change_note = 1, now, None
        if old:
            # Legacy rows have no fingerprint; calculate one without forcing regeneration.
            previous_hash = old['content_hash'] or fingerprint(dict(old))
            if previous_hash == content_hash:
                db.execute('UPDATE anime_articles SET content_hash=?,event_data=? WHERE id=?',
                           (content_hash, event_data, old['id']))
                continue
            # Anime feeds retain original URL dedup; monitor event announcement revisions.
            if item['channel'] != 'events':
                continue
            revision, first_seen = old['revision'] + 1, now
            change_note = describe_change(dict(old), item)
            db.execute('INSERT OR IGNORE INTO anime_article_versions VALUES (?,?,?,?,?,?,?)',
                       (old['id'], old['url'], old['channel'], old['published_at'], old['first_seen'],
                        json.dumps(dict(old), ensure_ascii=False), now))
            # A changed announcement is a new RSS entry; retain original source date separately.
            date = now
        key = hashlib.sha256((item['url'] if revision == 1 else item['url'] + f'|revision:{revision}').encode()).hexdigest()
        values = (key, item['url'], item['source'], item['channel'], item['title'], item['excerpt'],
                  date, first_seen, item.get('material'), item.get('input_scope'), language,
                  content_hash, event_data, item.get('publication_kind', 'article'), revision,
                  change_note, item['published_at'] if item.get('publication_kind') != 'discovery' else None,
                  item.get('source_type', 'media'))
        if old:
            # Archive and replace atomically in this transaction; failures retain the last good version.
            db.execute('DELETE FROM anime_articles WHERE id=?', (old['id'],))
        db.execute('''INSERT INTO anime_articles
            (id,url,source,channel,title,excerpt,published_at,first_seen,material,input_scope,
             language,content_hash,event_data,publication_kind,revision,change_note,source_published_at,source_type)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''', values)
        accepted += 1
    if commit:db.commit()
    return accepted


class CollectionStore:
    def __init__(self, db):
        self.db = db

    def last_check(self, name):
        row = self.db.execute('SELECT checked_at,status FROM anime_source_checks WHERE source=?',
                              (name,)).fetchone()
        return tuple(row) if row else None

    def save(self, name, now, retention, status, items):
        with self.db:
            added = ingest(self.db, items, now, retention, commit=False)
            self.db.execute('INSERT OR REPLACE INTO anime_source_checks VALUES (?,?,?,?)',
                            (name, now, status, len(items)))
        return added
