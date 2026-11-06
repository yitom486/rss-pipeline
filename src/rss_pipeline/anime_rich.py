"""Structured article editing and shared Markdown/HTML rendering, without raw HTML."""
import hashlib
import html
import json
import re
from urllib.parse import urlsplit,parse_qsl

from .anime_ai import AIError

PROMPT='''成品必须另外输出body_blocks数组，summary改为开头导读，用两三句话概括新增消息，不替代正文。
body_blocks是事实正文，按信息组织完整说明，适当压缩重复内容，但不要遗漏原文中的重要时间、人物、制作、活动、票价、限制和变更。短讯不扩写，长文按主题展开，不套固定章节。中文原稿也要整理正文，不只是写摘要。
正文块只支持：{"type":"paragraph","text":"可用**重点**或`术语`"}、{"type":"heading","text":"具体小标题"}、{"type":"list","ordered":false,"items":["项目"]}、{"type":"table","headers":["列名"],"rows":[["单元格"]]}、{"type":"quote","text":"有来源依据的引用"}、{"type":"image","image_id":"候选ID","caption":"据原图注翻译的中文说明"}。
图片只能选择image_candidates中的ID，不输出图片链接。根据原图注、alt和邻近正文判断必要性，排除社交分享按钮、Logo、广告、推荐图、重复图；无依据就不选，不要求一定配图。不得根据URL猜图中人物、场景或剧情；当前未提供视觉识图。
有图注时准确译为中文，无图注时不能臆造画面描述。将图片块放在相关段落之后，不把图片统一堆到末尾；同图只出现一次。保留的信息可以用小标题、列表或表格组织，重点可以加粗，但不用大段加粗。
background、analysis仍单独提供，作为正文之后的背景与解读，不把来源事实全部挪进解读。content_status为partial/excerpt时必须如实限定材料范围。
所有块文本禁止原始HTML、任意Markdown链接和自造图片地址，程序会生成Markdown/HTML。body_blocks不能为空，不要把summary简单复制成唯一正文。'''
PROMPT+='''\n若有video_candidates，可在相关正文段落后加入{"type":"video","video_id":"候选ID","caption":"依据原文说明的中文标签"}。只能选择实际候选ID，不输出iframe代码，不声称观看/分析了视频画面，不据视频链接编造剧情；程序负责生成官方播放器与原平台观看链接。'''


def image_id(url):return 'img_'+hashlib.sha256(url.encode()).hexdigest()[:20]


def candidates(row):
    row=dict(row)
    try:
        pictures=json.loads(row.get('images') or '[]')
        upstream=json.loads(row.get('upstream_data') or '{}')
    except (ValueError,TypeError):return []
    raw={x.get('url'):x for x in upstream.get('imageUrls',[]) if isinstance(x,dict)}
    blocks=upstream.get('contentBlocks') or []
    result=[];seen=set()
    from .anime_media import safe_url
    for picture in pictures:
        if not isinstance(picture,dict):continue
        url=picture.get('url','');data={**picture,**raw.get(url,{})}
        if not safe_url(url,filter_decorative=True,allow_svg=True):continue
        p=urlsplit(url);filename=p.path.rsplit('/',1)[-1]
        if re.fullmatch(r'(?:icon[-_])?(?:facebook|twitter|line|share|sns|pinterest|hatena)(?:[-_](?:icon|button|logo))?\.(?:svg|png|gif|webp)',filename,re.I):continue
        if re.fullmatch(r'(?:share(?: on)?\s*)?(?:facebook|twitter|pinterest|line)|分享到?\S+',str(data.get('alt','')),re.I):continue
        if data.get('origin') in ('social','advertisement','avatar','navigation','related'):continue
        if any(isinstance(data.get(k),int) and 0<data[k]<=64 for k in ('width','height')):continue
        key=(p.netloc,p.path,tuple((k,v) for k,v in parse_qsl(p.query) if k.lower() not in ('w','h','width','height','quality')))
        if key in seen:continue
        seen.add(key)
        item={'id':image_id(url),'url':url,'alt':str(data.get('alt') or '')[:1000],
              'captionOriginal':str(data.get('captionOriginal') or '')[:2000],
              'creditOriginal':str(data.get('creditOriginal') or '')[:1000],
              'contextBefore':str(data.get('contextBefore') or '')[:2000],
              'contextAfter':str(data.get('contextAfter') or '')[:2000]}
        if re.fullmatch(r'[^\s/]+\.(?:jpe?g|png|webp|gif|svg)',item['alt'],re.I):item['alt']=''
        original_id=data.get('id') or picture.get('id')
        for index,block in enumerate(blocks):
            if not isinstance(block,dict) or block.get('type')!='image' or block.get('imageId')!=original_id or not original_id:continue
            item['sourcePosition']=index
            for field,neighbours in [('contextBefore',reversed(blocks[:index])),('contextAfter',blocks[index+1:])]:
                if item[field]:continue
                for neighbour in neighbours:
                    if isinstance(neighbour,dict) and isinstance(neighbour.get('text'),str):
                        item[field]=neighbour['text'][:2000];break
            break
        # Unlabelled legacy URLs cannot establish what an illustration depicts.
        if not any(item[k].strip() for k in ('alt','captionOriginal','contextBefore','contextAfter')):continue
        result.append(item)
    return result[:50]


def validate(blocks,pictures,videos=()):
    if not isinstance(blocks,list) or not 1<=len(blocks)<=160:raise AIError('AI_invalid_rich_blocks')
    known={p['id']:p for p in pictures};known_videos={v['id']:v for v in videos};out=[];seen=set();has_text=False
    def text(value,limit=6000):
        if not isinstance(value,str) or not value.strip() or len(value)>limit:raise AIError('AI_invalid_rich_blocks')
        return value.strip()
    for block in blocks:
        if not isinstance(block,dict):raise AIError('AI_invalid_rich_blocks')
        kind=block.get('type')
        if kind in ('paragraph','heading','quote'):
            out.append({'type':kind,'text':text(block.get('text'),300 if kind=='heading' else 6000)})
            has_text|=kind!='heading'
        elif kind=='list':
            items=block.get('items')
            if not isinstance(items,list) or not 1<=len(items)<=60 or not isinstance(block.get('ordered',False),bool):raise AIError('AI_invalid_rich_blocks')
            out.append({'type':kind,'ordered':block.get('ordered',False),'items':[text(x) for x in items]});has_text=True
        elif kind=='table':
            headers=block.get('headers');rows=block.get('rows')
            if not isinstance(headers,list) or not 1<=len(headers)<=12 or not isinstance(rows,list) or not 1<=len(rows)<=60:raise AIError('AI_invalid_rich_blocks')
            if any(not isinstance(r,list) or len(r)!=len(headers) for r in rows):raise AIError('AI_invalid_rich_blocks')
            out.append({'type':kind,'headers':[text(x,500) for x in headers],
                        'rows':[[text(x,2000) for x in r] for r in rows]});has_text=True
        elif kind=='video':
            identity=block.get('video_id')
            if not isinstance(identity,str) or identity not in known_videos:raise AIError('AI_unknown_video_reference')
            if identity in seen:continue
            seen.add(identity);caption=block.get('caption') or ''
            if not isinstance(caption,str) or len(caption)>2000:raise AIError('AI_invalid_rich_blocks')
            out.append({'type':'video','video_id':identity,'caption':caption.strip()})
        elif kind=='image':
            identity=block.get('image_id')
            if not isinstance(identity,str) or identity not in known:raise AIError('AI_unknown_image_reference')
            if identity in seen:continue
            seen.add(identity);caption=block.get('caption') or ''
            if not isinstance(caption,str) or len(caption)>2000:raise AIError('AI_invalid_rich_blocks')
            if caption and not (known[identity]['captionOriginal'] or known[identity]['alt']):
                # Context establishes placement, not a visual description.
                caption=''
            out.append({'type':kind,'image_id':identity,'caption':caption.strip()})
        else:raise AIError('AI_invalid_rich_blocks')
    if not has_text or len(json.dumps(out,ensure_ascii=False))>90000:raise AIError('AI_invalid_rich_blocks')
    return out


def transform(value,fn):
    if isinstance(value,str):return fn(value)
    if isinstance(value,list):return [transform(x,fn) for x in value]
    if isinstance(value,dict):return {k:(v if k in ('type','image_id','video_id') else transform(v,fn)) for k,v in value.items()}
    return value


def selected_images(row):
    row=dict(row);result=json.loads(row.get('result') or '{}');known={p['id']:p for p in candidates(row)}
    selected=[]
    for b in result.get('body_blocks',[]):
        if b.get('type')=='image' and b.get('image_id') in known:
            p=known[b['image_id']]
            selected.append({**p,'alt':b.get('caption') or p['alt'],'role':'cover' if not selected else 'inline'})
    return selected


def escape_md(value):
    return re.sub(r'([\\`*_[\]<>#|!])',r'\\\1',str(value))


def inline(value,html_mode=False):
    # Preserve a deliberately small inline vocabulary; escape everything else.
    chunks=re.split(r'(\*\*[^*\n]+\*\*|`[^`\n]+`)',str(value));out=[]
    for chunk in chunks:
        bold=chunk.startswith('**') and chunk.endswith('**') and len(chunk)>4
        code=chunk.startswith('`') and chunk.endswith('`') and len(chunk)>2
        content=chunk[2:-2] if bold else chunk[1:-1] if code else chunk
        if html_mode:
            content=html.escape(content)
            out.append('<strong>'+content+'</strong>' if bold else '<code>'+content+'</code>' if code else content)
        else:
            content=content if code else escape_md(content)
            out.append('**'+content+'**' if bold else '`'+content+'`' if code else content)
    return ''.join(out)


def render(row,*,video_embeds=True):
    from . import anime_video
    row=dict(row);result=json.loads(row['result']);e=html.escape
    known={p['id']:p for p in candidates(row)};videos={v['id']:v for v in anime_video.candidates(row)}
    used_videos=set();markdown=[];markup=[]
    def paragraph(value):
        for text in re.split(r'\n\s*\n',value):
            if text.strip():markdown.append(inline(text.strip()));markup.append('<p>'+inline(text.strip(),True)+'</p>')
    markdown.append('> **资讯摘要**\n>\n'+'\n'.join('> '+inline(line) for line in result['summary'].splitlines()))
    markup.append('<blockquote><p><strong>资讯摘要</strong></p><p>'+inline(result['summary'],True)+'</p></blockquote>')
    markdown.append('## 资讯内容');markup.append('<h2>资讯内容</h2>')
    if row.get('change_note'):paragraph('资料更新：'+row['change_note'])
    upstream=json.loads(row.get('upstream_data') or '{}')
    status=upstream.get('contentStatus')
    if status in ('partial','excerpt') or row.get('input_scope')=='feed_excerpt':
        paragraph('资料范围：仅取得原报道的'+('部分正文' if status=='partial' else '摘要')+'，以下内容依据现有资料整理。')
    if row.get('input_scope')=='event_listing':paragraph('第三方活动聚合线索，具体安排以主办方公告为准。')
    for b in result['body_blocks']:
        kind=b['type']
        if kind=='paragraph':paragraph(b['text'])
        elif kind=='heading':markdown.append('### '+inline(b['text']));markup.append('<h3>'+inline(b['text'],True)+'</h3>')
        elif kind=='quote':
            markdown.append('\n'.join('> '+inline(line) for line in b['text'].splitlines()))
            markup.append('<blockquote><p>'+inline(b['text'],True)+'</p></blockquote>')
        elif kind=='list':
            ordered=b.get('ordered',False);tag='ol' if ordered else 'ul'
            markdown.append('\n'.join((str(i+1)+'. ' if ordered else '- ')+inline(x).replace('\n',' ') for i,x in enumerate(b['items'])))
            markup.append('<'+tag+'>'+''.join('<li>'+inline(x,True)+'</li>' for x in b['items'])+'</'+tag+'>')
        elif kind=='table':
            lines=['| '+' | '.join(inline(x).replace('\n',' ') for x in b['headers'])+' |',
                   '| '+' | '.join('---' for _ in b['headers'])+' |']
            lines+=['| '+' | '.join(inline(x).replace('\n',' ') for x in r)+' |' for r in b['rows']]
            markdown.append('\n'.join(lines))
            markup.append('<table><thead><tr>'+''.join('<th>'+inline(x,True)+'</th>' for x in b['headers'])+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+inline(x,True)+'</td>' for x in r)+'</tr>' for r in b['rows'])+'</tbody></table>')
        elif kind=='video' and b['video_id'] in videos:
            md,body=anime_video.render(videos[b['video_id']],b.get('caption') or '',embed=video_embeds)
            markdown.append(md);markup.append(body);used_videos.add(b['video_id'])
        elif kind=='image' and b['image_id'] in known:
            p=known[b['image_id']];caption=b.get('caption') or '';credit=p['creditOriginal']
            url=p['url'].replace('<','%3C').replace('>','%3E')
            markdown.append('!['+escape_md(caption or p['alt'] or '原报道配图')+'](<'+url+'>)')
            note=' · '.join(x for x in (caption,credit,'图片来源：'+row['source']) if x)
            markdown.append('*'+escape_md(note)+'*')
            markup.append('<figure><img src="'+e(p['url'],quote=True)+'" alt="'+e(caption or p['alt'],quote=True)+'" loading="lazy" referrerpolicy="no-referrer" style="max-width:100%;height:auto" /><figcaption>'+e(note)+'</figcaption></figure>')
    # A source can add video links after publication, without re-running ACP.
    for identity,video in videos.items():
        if identity not in used_videos:
            md,body=anime_video.render(video,embed=video_embeds);markdown.append(md);markup.append(body)
    if result.get('background') or result.get('analysis'):
        markdown.append('## 背景与解读');markup.append('<h2>背景与解读</h2>')
        for key in ('background','analysis'):
            if result.get(key):paragraph(result[key])
    source=(json.loads(row.get('event_data') or 'null') or {}).get('source_page') or row['url']
    markdown.append('来源：['+escape_md(row['source'])+'](<'+source.replace('<','%3C').replace('>','%3E')+'>)')
    markup.append('<p>来源：<a href="'+e(source,quote=True)+'">'+e(row['source'])+'</a></p>')
    refs=[r for r in result.get('references',[]) if isinstance(r,dict) and urlsplit(r.get('url') or '').scheme in ('https','http')]
    if refs:
        markdown.append('### 参考资料');markup.append('<h3>参考资料</h3><ul>')
        for ref in refs:
            title=(ref.get('title') or '参考资料')+('（检索摘要）' if ref.get('access')=='search_excerpt' else '')
            url=ref['url'];markdown.append('- ['+escape_md(title)+'](<'+url.replace('<','%3C').replace('>','%3E')+'>)')
            markup.append('<li><a href="'+e(url,quote=True)+'">'+e(title)+'</a></li>')
        markup.append('</ul>')
    return '\n\n'.join(markdown),''.join(markup)
