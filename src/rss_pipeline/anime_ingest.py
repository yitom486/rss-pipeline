"""Authenticated upstream raw-article batches; no inference or remote fetches."""
import hashlib
import ipaddress
import json
import re
from urllib.parse import urlsplit,urlunsplit,unquote

MAX_BYTES=2*1024*1024
MAX_ITEMS=50
MAX_IMAGES=50


class BatchError(ValueError):
    def __init__(self,code,status=422):
        super().__init__(code)
        self.status=status


def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS anime_ingest_batches (
        batch_id TEXT PRIMARY KEY, payload_hash TEXT NOT NULL,
        received_at INTEGER NOT NULL, receipt TEXT NOT NULL)''')


def text(value,name,limit,required=True):
    if value is None and not required:return ''
    if not isinstance(value,str) or len(value)>limit or (required and not value.strip()):
        raise BatchError('invalid_'+name)
    return value.strip()


def public_url(value):
    value=text(value,'url',2048)
    try:
        p=urlsplit(value)
        if p.scheme not in ('http','https') or not p.hostname or p.username or p.password or any(c.isspace() for c in value):raise ValueError()
        host=p.hostname.lower()
        if host=='localhost' or host.endswith(('.local','.internal')):raise ValueError()
        try:
            address=ipaddress.ip_address(host)
        except ValueError:
            address=None
        if address is not None and not address.is_global:raise ValueError()
        port=p.port
        netloc=('['+host+']' if ':' in host else host)
        if port and (p.scheme,port) not in (('https',443),('http',80)):netloc+=':'+str(port)
        # Hash routers identify actual articles; plain anchor fragments do not.
        fragment=p.fragment if p.fragment.startswith(('/','!')) else ''
        query='&'.join(part for part in p.query.split('&') if part
                       and not unquote(part.partition('=')[0]).lower().startswith('utm_')
                       and unquote(part.partition('=')[0]).lower() not in ('fbclid','gclid'))
        return urlunsplit((p.scheme,netloc,p.path or '/',query,fragment))
    except (ValueError,TypeError):raise BatchError('invalid_public_url') from None


def prepare(payload,now,retention):
    from .anime import timestamp
    if not isinstance(payload,dict):raise BatchError('expected_batch_object')
    batch_id=text(payload.get('batchId'),'batchId',200)
    rows=payload.get('items')
    if not isinstance(rows,list) or not 1<=len(rows)<=MAX_ITEMS:raise BatchError('items_must_contain_1_to_50_entries')
    result=[];seen=set()
    for i,row in enumerate(rows):
        try:
            if not isinstance(row,dict):raise BatchError('expected_item_object')
            if row.get('channel') not in ('anime','events'):raise BatchError('invalid_channel')
            source=row.get('source')
            if not isinstance(source,dict):raise BatchError('invalid_source')
            url=public_url(source.get('url'))
            if url in seen:raise BatchError('duplicate_source_url_in_batch')
            seen.add(url)
            date=text(row.get('publishedAt'),'publishedAt',80)
            fetched=text(row.get('fetchedAt'),'fetchedAt',80)
            if not all(re.search(r'(?:Z|[+-]\d{2}:\d{2})$',s) for s in (date,fetched)):raise BatchError('timestamps_require_timezone')
            date,fetched=timestamp(date),timestamp(fetched)
            if date is None or not now-retention*86400<=date<=now+300:raise BatchError('publishedAt_outside_retention_or_future')
            if fetched is None or fetched>now+300:raise BatchError('invalid_fetchedAt')
            title=text(row.get('titleOriginal'),'titleOriginal',1000)
            language=text(row.get('language'),'language',20)
            if not re.fullmatch(r'[a-zA-Z]{2,3}(?:[-_][a-zA-Z0-9]{2,8})*',language):raise BatchError('invalid_language')
            excerpt=text(row.get('excerptOriginal'),'excerptOriginal',6000,False)
            content=text(row.get('contentText'),'contentText',60000,False)
            if not content and not excerpt:raise BatchError('content_or_excerpt_required')
            if row.get('contentStatus') not in (None,'full','partial','excerpt'):raise BatchError('invalid_content_status')
            if row.get('version') is not None and (type(row['version']) is not int or not 0<=row['version']<=9007199254740991):raise BatchError('invalid_version')
            blocks=row.get('contentBlocks',[])
            if not isinstance(blocks,list) or len(blocks)>2000 or any(not isinstance(b,dict) for b in blocks):raise BatchError('invalid_content_blocks')
            videos=row.get('videoUrls',[])
            if not isinstance(videos,list) or len(videos)>20:raise BatchError('invalid_video_urls')
            for video in videos:
                if isinstance(video,dict):
                    for key in ('title','captionOriginal'):
                        text(video.get(key),'video_'+key,2000,False)
                    video=video.get('url')
                public_url(video)
            text(row.get('id'),'id',256)
            text(row.get('titleHintZh'),'titleHintZh',1000,False)
            tags=row.get('tags',[])
            if not isinstance(tags,list) or len(tags)>50 or any(not isinstance(t,str) or len(t)>100 for t in tags):raise BatchError('invalid_tags')
            if not isinstance(row.get('raw',{}),dict):raise BatchError('invalid_raw')
            media=row.get('imageUrls',[])
            if not isinstance(media,list) or len(media)>MAX_IMAGES:raise BatchError('too_many_or_invalid_images')
            if row.get('coverUrl'):media=[row['coverUrl'],*media]
            pictures=[];seen_images=set()
            for image in media:
                alt='';metadata={}
                if isinstance(image,dict):
                    alt=text(image.get('alt'),'image_alt',1000,False)
                    for key,limit in [('id',256),('captionOriginal',2000),('creditOriginal',1000),('contextBefore',2000),('contextAfter',2000),('origin',100)]:
                        if key in image:metadata[key]=text(image.get(key),'image_'+key,limit,False)
                    for key in ('width','height'):
                        if key in image and image[key] is not None:
                            if type(image[key]) is not int or not 0<=image[key]<=100000:raise BatchError('invalid_image_dimensions')
                            metadata[key]=image[key]
                    image=image.get('url')
                # Validate without changing signed image query strings.
                public_url(image)
                from .anime_media import safe_url
                if not safe_url(image,filter_decorative=False,allow_svg=True):raise BatchError('invalid_image_url')
                image=image.strip()
                if image in seen_images:
                    for existing in pictures:
                        if existing['url']==image:
                            if not existing['alt']:existing['alt']=alt
                            existing.update(metadata)
                    continue
                seen_images.add(image)
                pictures.append({'url':image,'alt':alt,'role':'cover' if not pictures else 'inline','source_url':url,'source':source.get('name',''),**metadata})
            if len(pictures)>MAX_IMAGES:raise BatchError('too_many_images_including_cover')
            result.append(dict(url=url,source=text(source.get('name'),'source_name',200),
                source_type='media',channel=row['channel'],title=title,excerpt=excerpt,
                published_at=date,language=language,material=content or excerpt,
                input_scope='feed_excerpt' if row.get('contentStatus')=='excerpt' or not content else 'article_partial' if row.get('contentStatus')=='partial' else 'article',images=pictures,upstream=row))
        except BatchError as exc:raise BatchError(f'items[{i}]:{exc}',exc.status) from None
    return batch_id,result


def revision_hash(raw):
    keys=('titleOriginal','contentText','excerptOriginal','contentStatus','contentBlocks','coverUrl','imageUrls','videoUrls','language')
    value={k:raw.get(k) for k in keys}
    for key in ('contentBlocks','imageUrls','videoUrls'):value[key]=raw.get(key) or []
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def text_changed(old,item):
    from .anime_video import text_without_videos
    raw=json.loads(old['upstream_data'] or '{}');incoming=item['upstream']
    return (old['title']!=item['title'] or old['language']!=item['language'] or
            (raw.get('imageUrls') or [])!=(incoming.get('imageUrls') or []) or raw.get('coverUrl')!=incoming.get('coverUrl') or
            text_without_videos(old['material'])!=text_without_videos(item['material']) or
            text_without_videos(old['excerpt'])!=text_without_videos(item['excerpt']))


def accept(db,payload,now,retention):
    from .anime import ingest,fingerprint
    batch_id,items=prepare(payload,now,retention)
    digest=hashlib.sha256(json.dumps(payload,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
    db.execute('BEGIN IMMEDIATE')
    try:
        previous=db.execute('SELECT * FROM anime_ingest_batches WHERE batch_id=?',(batch_id,)).fetchone()
        if previous:
            if previous['payload_hash']!=digest:raise BatchError('batchId_already_used_with_different_payload',409)
            db.rollback()
            return {**json.loads(previous['receipt']),'replayed':True}
        eligible=[];stale=0;existing={}
        for item in items:
            old=db.execute('SELECT * FROM anime_articles WHERE url=?',(item['url'],)).fetchone()
            if old and old['channel']!=item['channel']:raise BatchError('existing_url_has_different_channel',409)
            existing[item['url']]=old
            if old:
                previous_raw=json.loads(old['upstream_data'] or '{}');before=previous_raw.get('version');after=item['upstream'].get('version')
                if type(before) is int:
                    if after is None or after<before:stale+=1;continue
                    if after==before:
                        if revision_hash(previous_raw)!=revision_hash(item['upstream']):raise BatchError('same_version_has_different_content',409)
                        continue
            eligible.append(item)
        added=ingest(db,[item for item in eligible if existing[item['url']] is None],now,retention,commit=False)
        updated=0;media_updates=0
        ids=[]
        eligible_urls={item['url'] for item in eligible}
        for item in items:
            row=db.execute('SELECT * FROM anime_articles WHERE url=?',(item['url'],)).fetchone()
            ids.append({'upstreamId':item['upstream']['id'],'articleId':row['id'],'sourceUrl':item['url']})
            if item['url'] not in eligible_urls:continue
            previous_raw=json.loads(row['upstream_data'] or '{}')
            incoming_version=item['upstream'].get('version');previous_version=previous_raw.get('version')
            new_revision=(existing[item['url']] is not None and incoming_version is not None and
                          (previous_version is None or incoming_version>previous_version) and text_changed(row,item))
            if new_revision:
                if row['result'] is not None:
                    db.execute('''INSERT OR REPLACE INTO anime_article_versions VALUES (?,?,?,?,?,?,?)''',
                        (row['id'],row['url'],row['channel'],row['published_at'],row['first_seen'],json.dumps(dict(row),ensure_ascii=False),now))
                db.execute('''UPDATE anime_articles SET result=NULL,attempts=0,next_retry=0,last_error=NULL,
                    archived_at=NULL,revision=revision+1,queue_at=? WHERE id=?''',(now,row['id']))
                db.execute('DELETE FROM anime_article_research WHERE article_id=?',(row['id'],))
                updated+=1
            db.execute('''UPDATE anime_articles SET intake_mode='push',upstream_data=?,
                source_generation=source_generation+?,
                upstream_received_at=CASE WHEN intake_mode!='push' OR upstream_received_at IS NULL THEN ? ELSE upstream_received_at END WHERE id=?''',
                       (json.dumps(item['upstream'],ensure_ascii=False),int(revision_hash(previous_raw)!=revision_hash(item['upstream'])),now,row['id']))
            if item['images']:
                db.execute('UPDATE anime_articles SET images=?,media_checked_at=? WHERE id=?',
                           (json.dumps(item['images'],ensure_ascii=False),now,row['id']))
            # Keep a published snapshot readable while a substantive revision runs.
            current=db.execute('SELECT * FROM anime_articles WHERE id=?',(row['id'],)).fetchone()
            if current['result'] is None and current['archived_at'] is None and current['attempts']<3:
                changed=(row['intake_mode']!='push' or any(row[k]!=item[k] for k in ('title','excerpt','material','input_scope','language')))
                db.execute('''UPDATE anime_articles SET material=?,input_scope=?,title=?,excerpt=?,language=?,source=?,content_hash=? WHERE id=?''',
                           (item['material'],item['input_scope'],item['title'],item['excerpt'],item['language'],item['source'],fingerprint(item),row['id']))
                if changed:
                    db.execute('DELETE FROM anime_editorial_reviews WHERE article_id=?',(row['id'],))
                    db.execute('DELETE FROM anime_article_research WHERE article_id=?',(row['id'],))
                    db.execute('UPDATE anime_articles SET next_retry=0,last_error=NULL WHERE id=?',(row['id'],))
            if current['result'] is not None:
                from .anime_site import enqueue
                previous=db.execute('SELECT event_id FROM anime_site_outbox WHERE article_id=? ORDER BY version DESC LIMIT 1',(row['id'],)).fetchone()
                event=enqueue(db,db.execute('SELECT * FROM anime_articles WHERE id=?',(row['id'],)).fetchone(),now,retention)
                if event and (previous is None or previous[0]!=event):media_updates+=1
        receipt={'batchId':batch_id,'received':len(items),'added':added,'updated':updated,'mediaUpdated':media_updates,'duplicates':len(items)-added-updated,'staleSkipped':stale,
                 'state':'accepted','replayed':False,'items':ids}
        db.execute('INSERT INTO anime_ingest_batches VALUES (?,?,?,?)',(batch_id,digest,now,json.dumps(receipt,ensure_ascii=False)))
        db.commit()
        return receipt
    except Exception:
        db.rollback()
        raise
