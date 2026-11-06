"""Official-player embeds from source URLs; no downloads, proxies or raw iframe input."""
import hashlib
import html
import json
import re
from urllib.parse import urlsplit,parse_qs

MAX_VIDEOS=20


def parse(url):
    if isinstance(url,str) and url.startswith('//'):url='https:'+url
    if not isinstance(url,str) or len(url)>2048 or any(c.isspace() for c in url):return None
    try:
        p=urlsplit(html.unescape(url))
        if p.scheme not in ('https','http') or p.username or p.password or p.port not in (None,80,443):return None
        host=(p.hostname or '').lower();query=parse_qs(p.query);parts=p.path.strip('/').split('/')
        identity=None;platform=None
        if host in ('youtu.be','www.youtu.be'):identity=parts[0];platform='youtube'
        elif host in ('youtube.com','www.youtube.com','m.youtube.com','youtube-nocookie.com','www.youtube-nocookie.com'):
            identity=(query.get('v') or [None])[0] if parts[0]=='watch' else parts[1] if len(parts)==2 and parts[0] in ('embed','shorts','live') else None
            platform='youtube'
        elif host in ('bilibili.com','www.bilibili.com','m.bilibili.com') and len(parts)>=2 and parts[0]=='video':
            identity=parts[1];platform='bilibili'
        elif host=='player.bilibili.com' and p.path=='/player.html':
            identity=(query.get('bvid') or [None])[0];platform='bilibili'
        if platform=='youtube' and isinstance(identity,str) and re.fullmatch(r'[A-Za-z0-9_-]{11}',identity):
            canonical='https://www.youtube.com/watch?v='+identity
            embed='https://www.youtube-nocookie.com/embed/'+identity+'?autoplay=0'
        elif platform=='bilibili' and isinstance(identity,str) and re.fullmatch(r'BV[A-Za-z0-9]{10}',identity):
            canonical='https://www.bilibili.com/video/'+identity
            embed='https://player.bilibili.com/player.html?bvid='+identity+'&autoplay=0&danmaku=0'
        else:return None
        return {'id':'vid_'+hashlib.sha256((platform+':'+identity).encode()).hexdigest()[:20],
                'platform':platform,'videoId':identity,'url':canonical,'embedUrl':embed}
    except (ValueError,IndexError):return None


def candidates(row):
    row=dict(row)
    try:upstream=json.loads(row.get('upstream_data') or '{}')
    except (ValueError,TypeError):upstream={}
    found=[];seen=set()
    def add(url,metadata=None,context=''):
        video=parse(url)
        if not video or video['id'] in seen:return
        seen.add(video['id']);metadata=metadata or {}
        video.update(title=str(metadata.get('title') or '')[:500],
                     captionOriginal=str(metadata.get('captionOriginal') or '')[:2000],context=context[:1000])
        found.append(video)
    for item in upstream.get('videoUrls') or []:
        add(item.get('url'),item) if isinstance(item,dict) else add(item)
    texts=[upstream.get('contentText') or row.get('material') or '',upstream.get('excerptOriginal') or row.get('excerpt') or '']
    for block in upstream.get('contentBlocks') or []:
        if not isinstance(block,dict):continue
        if block.get('type')=='video':add(block.get('url'),block)
        if isinstance(block.get('text'),str):texts.append(block['text'])
        if isinstance(block.get('items'),list):texts.extend(t for t in block['items'] if isinstance(t,str))
    for text in texts:
        for match in re.finditer(r'(?:https?:)?//[^\s<>"\x27\u3000\u3001\u3002\uff0c\uff09\u3011]+',html.unescape(text)):
            add(match[0].rstrip(').,;]'),context=text[max(0,match.start()-200):match.end()+200])
    return found[:MAX_VIDEOS]


def render(video,caption='',embed=True):
    # Reconstruct the target from the canonical URL; never trust supplied embedUrl.
    valid=parse(video['url'])
    if not valid:return '',''
    label=caption or video.get('title') or ('原报道视频（YouTube）' if valid['platform']=='youtube' else '原报道视频（哔哩哔哩）')
    label=label[:2000];e=html.escape
    player=('<iframe src="'+e(valid['embedUrl'],quote=True)+'" title="'+e(label,quote=True)
            +'" loading="lazy" referrerpolicy="strict-origin-when-cross-origin"'
            +' allow="accelerometer; autoplay; encrypted-media; gyroscope; picture-in-picture; fullscreen"'
            +' allowfullscreen style="width:100%;aspect-ratio:16/9;border:0"></iframe>')
    from .anime_rich import escape_md
    md=(player+'\n\n' if embed else '')+'**'+escape_md(label)+'**\n\n[到原平台观看](<'+valid['url']+'>)'
    markup=(player if embed else '')+'<p>'+e(label)+' · <a href="'+e(valid['url'],quote=True)+'">到原平台观看</a></p>'
    return md,markup


def text_without_videos(text):
    # Allows an appended bare URL to update media without another model call.
    def replace(match):return '' if parse(match[0].rstrip(').,;]')) else match[0]
    text=re.sub(r'(?:https?:)?//[^\s<>"\x27\u3000\u3001\u3002\uff0c\uff09\u3011]+',replace,text or '')
    return re.sub(r'\s+','',text)
