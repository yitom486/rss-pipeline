"""RSS presentation and atomic local file output."""
from datetime import datetime, timezone
from email.utils import format_datetime
import html
import json
import os
import re
import tempfile
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET

from .. import anime_sources, anime_media, anime_video, anime_rich

CONTENT = 'http://purl.org/rss/1.0/modules/content/'
NEWS = 'urn:anime-rss:news:1'
DEFAULT_MAX_FEED_BYTES = 1800 * 1024
DEFAULT_MAX_FEED_ITEMS = 150
XML_NAMESPACE_OVERHEAD_BYTES = 512
ET.register_namespace('media', anime_media.MEDIA)
ET.register_namespace('content', CONTENT)
ET.register_namespace('news',NEWS)


def _read_env_nonneg_int(name, default):
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw.strip())
    except ValueError:
        return default
    return max(0, value)


def body_html(row,*,video_embeds=True):
    row = dict(row)
    result = json.loads(row['result'])
    if result.get('body_blocks'):return anime_rich.render(row,video_embeds=video_embeds)[1]
    e = html.escape
    parts = ['<h2>资讯摘要</h2>']
    if row.get('change_note'):
        parts.append('<p><strong>资料更新：</strong>' + e(row['change_note']) + '</p>')
    if row['input_scope'] == 'event_listing':
        parts.append('<p><strong>第三方活动聚合线索，待主办方核实。</strong>时间为本服务收录时间，不代表主办方刚刚官宣。具体安排以主办方最新公告为准。</p>')
        event = json.loads(row.get('event_data') or 'null') or {}
        for key, name in [('start', '活动开始（北京时间）'), ('end', '活动结束（北京时间）'),
                          ('region', '地区'), ('venue', '场馆'), ('status', '聚合站状态')]:
            value = event.get(key)
            if value:
                if key in ('start', 'end'):
                    value = datetime.fromtimestamp(value, anime_sources.CN).strftime('%Y-%m-%d %H:%M')
                parts.append('<p>' + name + '：' + e(str(value)) + '</p>')
        if event.get('note'):
            parts.append('<p>资料提示：' + e(event['note']) + '</p>')
    def paragraphs(value):
        return ['<p>'+e(p.strip())+'</p>' for p in re.split(r'\n\s*\n',value) if p.strip()]
    pictures=anime_media.images(row)
    def picture(image):
        caption=image.get('alt') or '原报道配图'
        if re.search(r'\.(?:png|jpe?g|webp|gif)$',caption,re.I):caption='原报道配图'
        return ('<figure><img src="'+e(image['url'],quote=True)+'" alt="'+e(image.get('alt',''),quote=True)
                +'" loading="lazy" referrerpolicy="no-referrer" style="max-width:100%;height:auto" />'
                +'<figcaption>'+e(caption)+' · 来源：<a href="'
                +e(row['url'],quote=True)+'">'+e(row['source'])+'</a></figcaption></figure>')
    if pictures:parts.append(picture(pictures[0]))
    parts += paragraphs(result['summary'])
    parts.extend(picture(image) for image in pictures[1:])
    parts.extend(anime_video.render(video,embed=video_embeds)[1] for video in anime_video.candidates(row))
    background = result.get('background','').strip()
    if background in ('来源未提供更多背景','来源未提供更多背景。'):
        background = ''
    analysis = result.get('analysis','').strip()
    if background or analysis:
        parts.append('<h2>背景与解读</h2>')
        parts += paragraphs(background) + paragraphs(analysis)
    if row['input_scope'] == 'feed_excerpt':
        if result.get('references'):
            parts.append('<p>资料范围：原始报道仅取得摘要，未读取原报道全文；补充核对的公开资料列于文末。</p>')
        else:
            parts.append('<p>资料范围：仅取得来源摘要，未读取全文。</p>')
    parts.append('<p>原始标题：' + e(row['title']) + '</p>')
    if row['channel'] == 'anime':
        parts.append('<p>来源性质：' + ('发行方官方公告' if row.get('source_type') == 'official' else '媒体报道') + '。</p>')
    if row.get('publication_kind') == 'date_only':
        parts.append('<p>来源只标注发布日期，未提供精确发布时间。</p>')
    event = json.loads(row.get('event_data') or 'null') or {}
    source_link = event.get('source_page') or row['url']
    parts.append('<p>来源：<a href="' + e(source_link, quote=True) + '">' + e(row['source']) + '</a></p>')
    references = result.get('references') or []
    if references:
        parts.append('<h3>参考资料</h3><ul>')
        for ref in references:
            url = ref.get('url') or ''
            if urlsplit(url).scheme not in ('http','https'):
                continue
            label = ref.get('title') or ('常用译名参考（社区资料）' if ref.get('authority')=='community' else '补充资料')
            if ref.get('access') == 'search_excerpt':
                label += '（检索摘要）'
            parts.append('<li><a href="'+e(url,quote=True)+'">'+e(label)+'</a></li>')
        parts.append('</ul>')
    return ''.join(parts)


def xml_text(value):
    # XML 1.0 prohibits control characters even inside escaped text.
    return ''.join(c for c in str(value) if c in '\t\n\r' or 0x20 <= ord(c) <= 0xD7FF
                   or 0xE000 <= ord(c) <= 0xFFFD or 0x10000 <= ord(c) <= 0x10FFFF)


def render_feed(rows, channel, base, retention=15, *, cache=None, max_bytes=None, max_items=None):
    if max_bytes is None:
        max_bytes = _read_env_nonneg_int('ANIME_FEED_MAX_BYTES', DEFAULT_MAX_FEED_BYTES)
    if max_items is None:
        max_items = _read_env_nonneg_int('ANIME_FEED_MAX_ITEMS', DEFAULT_MAX_FEED_ITEMS)

    root = ET.Element('rss', version='2.0')
    feed = ET.SubElement(root, 'channel')
    names = {'anime': '日本动漫资讯', 'events': '国内漫展资讯', 'all': '动漫与漫展资讯'}
    def add(parent, tag, text):
        ET.SubElement(parent, tag).text = xml_text(text)
    add(feed, 'title', names[channel])
    add(feed, 'link', base + '/' + channel + '.xml')
    add(feed, 'description', f'动漫资讯摘要、背景与解读；保留最近{retention}天，附原始来源与参考资料。')
    add(feed, 'language', 'zh-CN')
    add(feed, 'ttl', '60' if channel == 'events' else '15')
    selected = [r for r in rows if channel == 'all' or r['channel'] == channel]
    if selected:
        add(feed, 'lastBuildDate', format_datetime(datetime.fromtimestamp(
            max(r['processed_at'] for r in selected), timezone.utc)))
    used_bytes = len(ET.tostring(root, encoding='utf-8', xml_declaration=True)) + XML_NAMESPACE_OVERHEAD_BYTES
    included = 0
    for row in selected:
        if max_items > 0 and included >= max_items:
            break
        if cache is not None and row['id'] in cache:
            item = cache[row['id']]
        else:
            item = ET.Element('item')
            result = json.loads(row['result'])
            title = row['title'] if dict(row).get('language') == 'zh' else result['title_zh']
            add(item, 'title', ('【资料更新】' if dict(row).get('revision', 1) > 1 else '') + title)
            event = json.loads(dict(row).get('event_data') or 'null') or {}
            add(item, 'link', event.get('source_page') or row['url'])
            guid = ET.SubElement(item, 'guid', isPermaLink='false')
            guid.text = 'urn:sha256:' + row['id']
            if dict(row).get('delivery_version') is not None:add(item,'{'+NEWS+'}version',row['delivery_version'])
            add(item, 'pubDate', format_datetime(datetime.fromtimestamp(row['published_at'], timezone.utc)))
            add(item, 'category', row['channel'])
            for index,image in enumerate(anime_media.images(row)):
                if index==0:
                    ET.SubElement(item,'{'+anime_media.MEDIA+'}thumbnail',url=image['url'])
                media=ET.SubElement(item,'{'+anime_media.MEDIA+'}content',url=image['url'],medium='image')
                if urlsplit(image['url']).path.lower().endswith('.svg'):
                    media.set('type','image/svg+xml')
                if image.get('alt'):add(media,'{'+anime_media.MEDIA+'}description',image['alt'])
                add(media,'{'+anime_media.MEDIA+'}credit',row['source'])
            body = body_html(row)
            # Readers that only implement RSS description must also show the AI sections.
            add(item, 'description', body)
            add(item, '{' + CONTENT + '}encoded', body)
            if cache is not None:
                cache[row['id']] = item
        item_bytes = len(ET.tostring(item, encoding='utf-8'))
        if max_bytes > 0 and included > 0 and used_bytes + item_bytes > max_bytes:
            break
        feed.append(item)
        used_bytes += item_bytes
        included += 1
    return ET.tostring(root, encoding='utf-8', xml_declaration=True)


def atomic_write(path, data):
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix='.' + path.name)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
        os.chmod(temp, 0o644)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


class FileFeeds:
    def __init__(self, output, base, retention):
        self.output = output
        output.mkdir(parents=True, exist_ok=True)
        self.base = base
        self.retention = retention
        # Scoped to one snapshot, never reused across revisions.
        self.items = {}

    def write(self, channel, articles):
        data = render_feed(articles, channel, self.base, self.retention, cache=self.items)
        target = self.output / (channel + '.xml')
        if target.is_file() and target.stat().st_size == len(data) and target.read_bytes() == data:
            return
        atomic_write(target, data)
