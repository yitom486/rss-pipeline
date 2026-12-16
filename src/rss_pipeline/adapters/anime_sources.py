"""Built-in page readers. Only trusted composition code can register plugins."""
from functools import partial
import xml.etree.ElementTree as ET
import httpx

from .. import anime_sources as events, anime_jp_sources as japan, anime_web
from ..core.collection import SourceFailure


class SourceRegistry:
    def __init__(self, get, parse_feed, chinajoy, now, plugins=None):
        self.get = get
        self.now = now
        self.handlers = {
            'rss': lambda source: parse_feed(get(source['url']), source),
            'chinajoy': chinajoy,
            **{kind: partial(self._pages, getattr(events, kind), True)
               for kind in ('yunmanzhan', 'gxdm', 'comiday')},
            **{kind: partial(self._pages, getattr(japan, kind), False)
               for kind in ('aniplex', 'animehack', 'mantan')},
        }
        for name, handler in (plugins or {}).items():
            if name in self.handlers or not callable(handler):
                raise ValueError('duplicate or invalid source plugin')
            self.handlers[name] = handler

    def _pages(self, parse, paginate, source):
        data = self.get(source['url'])
        items = parse(data, source, self.now)
        if paginate:
            for page in events.next_pages(data, source):
                items.extend(parse(self.get(page), {**source, 'url': page}, self.now))
        return items

    def fetch(self, source):
        handler = self.handlers.get(source.get('kind', 'rss'))
        if handler is None:
            raise SourceFailure('unknown_source_kind')
        try:
            items = handler(source)
            if not isinstance(items, list) or not all(isinstance(row, dict) and
                    row.get('channel') == source['channel'] and
                    all(isinstance(row.get(field), str) for field in ('url','source','title','excerpt')) and
                    'published_at' in row and (row['published_at'] is None or type(row['published_at']) is int)
                    for row in items):
                raise ValueError()
            return items
        except anime_web.SourceUnavailable as exc:
            raise SourceFailure(str(exc)) from None
        except httpx.HTTPStatusError as exc:
            raise SourceFailure('HTTP_' + str(exc.response.status_code)) from None
        except (httpx.HTTPError, ValueError, KeyError, TypeError, ET.ParseError, OSError) as exc:
            raise SourceFailure(type(exc).__name__) from None
