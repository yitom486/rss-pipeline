"""Date-bearing Japanese publisher and specialist-media indexes."""
from datetime import datetime
import re
import unicodedata
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

from .anime_sources import Tree

JP = ZoneInfo('Asia/Tokyo')


def jp_date(value):
    value = unicodedata.normalize('NFKC', value)
    match = re.search(r'(\d{4})[年./-](\d{1,2})[月./-](\d{1,2})(?:日)?(?:[^\d]*?(\d{1,2}):(\d{2}))?', value)
    if not match:
        return None
    y, m, d, hh, mm = match.groups()
    try:
        return int(datetime(int(y), int(m), int(d), int(hh or 0), int(mm or 0), tzinfo=JP).timestamp())
    except ValueError:
        return None


def candidate(source, title, url, date, excerpt='', day_only=False):
    return dict(source=source['name'], source_type=source.get('source_type', 'media'),
                channel='anime', language='ja', title=title, url=url,
                published_at=jp_date(date), excerpt=excerpt[:6000],
                publication_kind='date_only' if day_only else 'article')


def aniplex(data, source, now):
    out = []
    for link in Tree(data).root.find('a', 'p-news-article'):
        titles = link.find('div', 'p-news-article__title')
        works = link.find('div', 'p-news-article__category')
        dates = link.find('div', 'p-news-article__date')
        href = link.attrs.get('href', '')
        if not titles or not dates or not re.fullmatch(r'/news/detail/\?id=\d+', href):
            continue
        title = ('「' + works[0].text() + '」' if works else '') + titles[0].text()
        out.append(candidate(source, title, urljoin(source['url'], href), dates[0].text(),
                             '发行方官方新闻列表：' + title + '。来源只提供发布日期，未提供精确时间。', True))
    return out


def animehack(data, source, now):
    out, seen = [], set()
    for listing in Tree(data).root.find('ul', 'articleBox'):
        for row in listing.find('li'):
            titles, dates = row.find('p', 'boxTtl'), row.find('p', 'boxDate')
            excerpts = row.find('p', 'boxText')
            if not titles or not dates:
                continue
            links = titles[0].find('a')
            if not links or not re.fullmatch(r'/news/\d+/', links[0].attrs.get('href', '')):
                continue
            # The site also has live-action dubbing news unrelated to anime production.
            categories = [img.attrs.get('alt', '') for img in dates[0].find('img')]
            if '実写' in categories:
                continue
            url = urljoin(source['url'], links[0].attrs['href'])
            if url in seen:
                continue
            seen.add(url)
            excerpt = excerpts[0].text().replace('[続きを読む]', '').strip() if excerpts else ''
            if categories:
                excerpt = '媒体栏目：' + '、'.join(categories) + '\n' + excerpt
            out.append(candidate(source, links[0].text(), url, dates[0].text(), excerpt))
    return out


def mantan(data, source, now):
    root = Tree(data).root
    out, seen = [], set()
    section_rows = root.find('li', 'article-list_horizontal__item')
    rows = section_rows or root.find('li', 'new__item')
    for row in rows:
        headings = row.find('h3', 'article-list_horizontal__title') or row.find('h3', 'new__title')
        dates = row.find('time')
        links = [a for a in row.find('a') if re.search(r'/article/[^/]+\.html$', a.attrs.get('href', ''))]
        tags = [a.attrs.get('href', '') for a in row.find('a')]
        if not headings or not dates or not links or (not section_rows and '/anime/' not in tags):
            continue
        url = urljoin(source['url'], links[0].attrs['href'])
        if url in seen:
            continue
        seen.add(url)
        paragraphs = row.find('p', 'article-list_horizontal__text') or row.find('p', 'new_article-list_horizontal__text')
        date = dates[0].text() or dates[0].attrs.get('datetime', '')
        out.append(candidate(source, headings[0].text(), url, date,
                             paragraphs[0].text() if paragraphs else ''))
    return out


def article_text(data, source_name):
    selectors = {
        'Aniplex 官方': [('div', 'p-news-single__text')],
        'Anime Hack': [('div', 'newsDetailBox')],
        'Anime News Network': [('div', 'KonaBody')],
        'MANTANWEB 动画': [('div', 'article_text__wrap')],
    }
    if source_name not in selectors:
        return ''
    root = Tree(data).root
    for tag, cls in selectors[source_name]:
        nodes = root.find(tag, cls)
        if nodes:
            if source_name=='MANTANWEB 动画':
                nodes=[n for body in nodes for n in body.find()
                       if (n.tag=='p' and 'article__text' in n.attrs.get('class','').split())
                       or (n.tag=='h2' and 'article__nakamidashi' in n.attrs.get('class','').split())]
            return '\n\n'.join(n.text() for n in nodes)[:14000]
    return ''
