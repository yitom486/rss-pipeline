"""Source image references, extracted from the same HTML as article text."""
import ipaddress
import re
from urllib.parse import urljoin,urlsplit

from .anime_sources import Tree

MEDIA='http://search.yahoo.com/mrss/'
MAX_IMAGES=3


def safe_url(value,base='',filter_decorative=True,allow_svg=False):
    try:
        url=urljoin(base,value.strip())
        p=urlsplit(url)
        if p.scheme not in ('http','https') or not p.hostname or p.username or p.password or len(url)>2048:
            return ''
        host=p.hostname.lower()
        if host=='localhost' or host.endswith(('.local','.internal')):
            return ''
        try:
            if not ipaddress.ip_address(host).is_global:return ''
        except ValueError:pass
        if (filter_decorative and re.search(r'logo|avatar|spacer|tracking|pixel|/ads/|favicon|placeholder|clear\.gif',p.path,re.I)) or (not allow_svg and p.path.lower().endswith('.svg')):
            return ''
        return url
    except (ValueError,AttributeError):
        return ''


def extract(raw,url,source):
    root=Tree(raw).root
    candidates=[]
    for node in root.find('meta'):
        if node.attrs.get('property','').lower()=='og:image':
            candidates.append({'url':node.attrs.get('content',''),'alt':'','role':'cover'})
    selectors={'Anime News Network':('div','KonaBody'),'MANTANWEB 动画':('div','article__wrap'),
               'Anime! Anime!':('article','arti-body'),'Anime Hack':('div','newsDetailBox'),'Aniplex 官方':('div','p-news-single__text')}
    if source in selectors:
        nodes=root.find(*selectors[source])
    else:
        nodes=(root.find('article') or root.find('main'))[:1]
    def walk(node,link=''):
        if node.tag in ('nav','header','footer','aside','script','style'):return
        if re.search(r'(?:^|[ _-])(?:related|recommend|advert|social|author|ranking)(?:$|[ _-])',node.attrs.get('class',''),re.I):return
        if node.tag=='a':link=node.attrs.get('href','')
        if node.tag=='img':
            attrs=node.attrs
            if source=='MANTANWEB 动画' and 'photo__image' not in attrs.get('class','').split():return
            if any(attrs.get(k,'').isdigit() and int(attrs[k])<60 for k in ('width','height')):return
            src=attrs.get('data-src') or attrs.get('data-original') or attrs.get('src') or ''
            if re.search(r'\.(?:jpe?g|png|webp|gif)(?:\?|$)',link,re.I):src=link
            candidates.append({'url':src,'alt':(attrs.get('alt') or attrs.get('title') or '')[:300],'role':'inline'})
        for child in node.children:
            if hasattr(child,'tag'):walk(child,link)
    for node in nodes:walk(node)
    result=[];seen=set()
    for candidate in candidates:
        src=safe_url(candidate['url'],url)
        if not src:continue
        key=urlsplit(src).path.rsplit('/',1)[-1]
        if key in seen:
            for existing in result:
                if urlsplit(existing['url']).path.rsplit('/',1)[-1]==key and not existing['alt']:
                    existing['alt']=candidate['alt']
            continue
        seen.add(key)
        result.append({**candidate,'url':src,'source_url':url,'source':source})
        if len(result)==MAX_IMAGES:break
    if result:result[0]['role']='cover'
    return result


def images(row):
    import json
    try:
        result=json.loads(dict(row).get('result') or '{}')
        if result.get('body_blocks'):
            from .anime_rich import selected_images
            return selected_images(row)
        data=json.loads(dict(row).get('images') or '[]')
        if not isinstance(data,list):return []
        return [x for x in data if isinstance(x,dict) and safe_url(x.get('url',''),filter_decorative=False,allow_svg=True)][:50]
    except (ValueError,TypeError):return []
