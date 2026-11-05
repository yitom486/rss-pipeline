"""Parsers for public Chinese event listings. No credentials or AI calls."""
from __future__ import annotations

from datetime import datetime, timezone
from html.parser import HTMLParser
import re
from urllib.parse import urljoin, urlsplit, urlunsplit, parse_qs
from zoneinfo import ZoneInfo

CN = ZoneInfo('Asia/Shanghai')
TOPIC = re.compile(r'漫展|动漫|同人|only|二次元|ACG|ComiDay|ComicJoy|ChinaJoy', re.I)


class Node:
    def __init__(self, tag='', attrs=()):
        self.tag, self.attrs, self.children = tag, dict(attrs), []

    def text(self):
        return ' '.join(' '.join(c.text() if isinstance(c, Node) else c
                                for c in self.children).split())

    def find(self, tag=None, cls=None):
        result = []
        for c in self.children:
            if not isinstance(c, Node):
                continue
            if (tag is None or c.tag == tag) and (cls is None or cls in c.attrs.get('class', '').split()):
                result.append(c)
            result.extend(c.find(tag, cls))
        return result


class Tree(HTMLParser):
    VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source', 'wbr'}

    def __init__(self, data):
        super().__init__()
        self.root = Node()
        self.stack = [self.root]
        self.feed(data.decode('utf-8', errors='replace') if isinstance(data, bytes) else data)

    def handle_starttag(self, tag, attrs):
        node = Node(tag, attrs)
        self.stack[-1].children.append(node)
        if tag not in self.VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.stack[-1].children.append(Node(tag, attrs))

    def handle_endtag(self, tag):
        for pos in range(len(self.stack) - 1, 0, -1):
            if self.stack[pos].tag == tag:
                del self.stack[pos:]
                break

    def handle_data(self, data):
        if not any(n.tag in ('script', 'style', 'noscript') for n in self.stack):
            self.stack[-1].children.append(data)


def cn_date(value, end=False):
    """Listings carry event dates, not article publication dates."""
    match = re.search(r'\d{4}[-.]\d{1,2}[-.]\d{1,2}(?:\s+\d{1,2}:\d{2})?', value or '')
    if not match:
        return None
    value = match.group().replace('.', '-')
    try:
        date = datetime.fromisoformat(value)
    except ValueError:
        return None
    if end and ':' not in value:
        date = date.replace(hour=23, minute=59, second=59)
    return int(date.replace(tzinfo=CN).timestamp())


def listing_item(source, now, title, url, start, end, region, venue, status, note=''):
    if not TOPIC.search(title) or start is None or end is None or end < now:
        return None
    # Keep discovery bounded; a date a year away should not flood a pilot feed.
    if start > now + 90 * 86400:
        return None
    data = dict(start=start, end=end, region=region, venue=venue, status=status)
    if note:
        data['note'] = note
    start_text = datetime.fromtimestamp(start, CN).strftime('%Y-%m-%d %H:%M')
    end_text = datetime.fromtimestamp(end, CN).strftime('%Y-%m-%d %H:%M')
    excerpt = (f'活动：{title}\n活动时间（北京时间）：{start_text} 至 {end_text}\n'
               f'地区：{region}\n场馆：{venue}\n聚合站显示状态：{status}\n'
               '资料来自第三方活动聚合列表，尚未逐项向主办方核实。票价未纳入。'
               '本条时间为首次收录时间，不是主办方官宣时间；安排以主办方最新公告为准。')
    if note:
        excerpt += '\n资料提示：' + note
    return dict(source=source['name'], channel='events', url=url, title=title,
                excerpt=excerpt, published_at=now, language='zh',
                material=excerpt, input_scope='event_listing', event_data=data,
                publication_kind='discovery')


def next_pages(data, source):
    limit = min(3, max(1, source.get('pages', 1)))
    found = {}
    origin = urlsplit(source['url'])
    for node in Tree(data).root.find('a'):
        url = urljoin(source['url'], node.attrs.get('href', ''))
        parsed = urlsplit(url)
        page = parse_qs(parsed.query).get('page', [''])[0]
        if parsed.hostname == origin.hostname and parsed.scheme == 'https' and page.isdigit() and 2 <= int(page) <= limit:
            # Do not follow city-specific or unrelated page navigation.
            if source.get('kind') == 'gxdm' and parsed.path != '/activity/':
                continue
            if source.get('kind') == 'yunmanzhan' and parsed.path not in ('/', '/index.php'):
                continue
            if set(parse_qs(parsed.query)) - {'page', 'status', 'prov', 'type', 'month'}:
                continue
            found[int(page)] = url
    return [found[k] for k in sorted(found)]


def yunmanzhan(data, source, now):
    tree = Tree(data).root
    rows = tree.find('tr')
    out = []
    for row in rows:
        cells = [c for c in row.children if isinstance(c, Node) and c.tag == 'td']
        titles = row.find('div', 'con-title-container')
        if len(cells) != 5 or not titles:
            continue
        title_node = titles[0]
        strong = title_node.find('strong')
        identity = re.fullmatch(r'title-(\d+)', title_node.attrs.get('id', ''))
        if not strong or not identity:
            continue
        title = strong[0].text()
        dates = re.findall(r'\d{4}-\d{2}-\d{2}', cells[1].text())
        if len(dates) != 2:
            continue
        regions = title_node.find('small')
        status = cells[4].text()
        note = ''
        if '免费' in title and '免费' not in cells[3].text() and re.search(r'[1-9]', cells[3].text()):
            note = '标题标注免费，但列表有收费记录，费用信息存在冲突，须核对官方票务，不能认定免费。'
        parsed = urlsplit(source['url'])
        identity_url = urlunsplit((parsed.scheme, parsed.netloc, '/', '', 'title-' + identity[1]))
        item = listing_item(source, now, title,
            identity_url,
            cn_date(dates[0]), cn_date(dates[1], end=True),
            regions[0].text() if regions else '', cells[2].text(), status, note)
        if item:
            item['event_data']['source_page'] = urlunsplit(parsed._replace(fragment='title-' + identity[1]))
            out.append(item)
    return out


def gxdm(data, source, now):
    out = []
    for card in Tree(data).root.find('div', 'hd-card'):
        names, metas = card.find('a', 'hd-name'), card.find('div', 'hd-meta')
        if not names or not metas:
            continue
        lines = [c.text() for c in metas[0].children if isinstance(c, Node) and c.tag == 'div']
        if len(lines) < 2:
            continue
        dates = re.findall(r'\d{4}-\d{2}-\d{2}(?:\s+\d{2}:\d{2})?', lines[0])
        if len(dates) != 2:
            continue
        location = re.sub(r'^[^\w\u4e00-\u9fff]+', '', lines[1]).strip().split(' · ', 1)
        tags = card.find('span', 'hd-tag')
        item = listing_item(source, now, names[0].text(),
            urljoin(source['url'], names[0].attrs.get('href', '')),
            cn_date(dates[0]), cn_date(dates[1], end=True), location[0],
            location[1] if len(location) > 1 else '', tags[-1].text() if tags else '')
        if item:
            out.append(item)
    return out


def comiday(data, source, now):
    out, seen = [], set()
    for row in Tree(data).root.find('li'):
        headings, dates = row.find('h2'), row.find('time')
        if not headings or not dates:
            continue
        links = headings[0].find('a')
        if not links or not re.search(r'[?&]act=article&(?:amp;)?id=\d+', links[0].attrs.get('href', '')):
            continue
        url = urljoin(source['url'], links[0].attrs['href'])
        if url in seen:
            continue
        seen.add(url)
        paragraphs = row.find('p')
        out.append(dict(source=source['name'], channel='events', url=url,
            title=links[0].text(), excerpt=paragraphs[0].text() if paragraphs else '',
            published_at=cn_date(dates[0].text()), language='zh'))
    return out
