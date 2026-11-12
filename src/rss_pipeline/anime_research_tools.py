"""Public research tools for the isolated anime editor, over a private socket."""
from __future__ import annotations

import asyncio
from contextlib import suppress
import json
from pathlib import Path
import sqlite3
import sys
import time

import httpx

SOCKET='/run/anime-rss-research/research.sock'
CACHE=Path('/root/.local/share/anime-rss/research-tools-cache.db')
MAX_FRAME=64*1024

TOOLS=[
    {'name':'search', 'description':'搜索公开网页，结果是搜索摘要，不等于已阅读全文。',
     'inputSchema':{'type':'object','properties':{'query':{'type':'string','maxLength':180}},'required':['query'],'additionalProperties':False}},
    {'name':'read', 'description':'读取公开网页正文并返回网址与正文，用于核实背景。',
     'inputSchema':{'type':'object','properties':{'url':{'type':'string','maxLength':2048}},'required':['url'],'additionalProperties':False}},
    {'name':'name', 'description':'查询 Bangumi 的作品中文常用译名；社区结果不是官方认证。',
     'inputSchema':{'type':'object','properties':{'title':{'type':'string','maxLength':150}},'required':['title'],'additionalProperties':False}},
]


def lookup(name,args):
    from . import anime,anime_research,anime_web
    if not isinstance(args,dict):raise ValueError('invalid arguments')
    with httpx.Client(timeout=25,follow_redirects=False) as client:
        if name in ('search','name'):
            key='query' if name=='search' else 'title'
            text=args.get(key)
            if set(args)!={key} or not isinstance(text,str) or not 1<=len(text.strip())<=(180 if name=='search' else 150):
                raise ValueError('invalid query')
            with sqlite3.connect(CACHE,timeout=30) as db:
                db.row_factory=sqlite3.Row
                if name=='search':
                    result=anime_research.web_search(db,client,text.strip(),int(time.time()))
                    return {'kind':'search','status':result['status'],'sources':[
                        {'url':r['url'],'title':r['title'],'text':r['text'],'access':'search_excerpt'}
                        for r in result['results']]}
                result=anime_research.conventional_name(db,client,text.strip(),int(time.time()))
                return {'kind':'name','status':result['status'],'sources':[
                    {'url':r['url'],'title':r['title'],'text':r['translated'],
                     'access':'community_api','authority':'community'} for r in result['names']]}
        if name=='read':
            url=args.get('url')
            if set(args)!={'url'} or not isinstance(url,str) or not 1<=len(url)<=2048:raise ValueError('invalid url')
            with sqlite3.connect(CACHE,timeout=30) as db:
                db.row_factory=sqlite3.Row
                raw=anime_web.get(db,client,url,anime.public_get)
            parser=anime.ArticleText(url);parser.feed(raw.decode('utf-8',errors='replace'))
            text=(''.join(parser.article).strip() or ''.join(parser.parts).strip())[:9000]
            return {'kind':'read','status':'ok','sources':[{'url':url,'title':url,'text':text,'access':'page_text'}]}
    raise ValueError('unknown tool')


async def handle(reader,writer):
    try:
        line=await asyncio.wait_for(reader.readline(),15)
        if not line or len(line)>MAX_FRAME:raise ValueError('invalid request')
        request=json.loads(line)
        if not isinstance(request,dict) or set(request)!={'name','arguments'}:raise ValueError('invalid request')
        result=await asyncio.wait_for(asyncio.to_thread(lookup,request['name'],request['arguments']),65)
        response={'ok':True,'result':result}
    except (ValueError,TypeError,KeyError,OSError,sqlite3.Error,httpx.HTTPError,asyncio.TimeoutError):
        response={'ok':False,'error':'research_unavailable'}
    try:
        writer.write(json.dumps(response,ensure_ascii=False).encode()+b'\n');await writer.drain()
    finally:
        writer.close()
        with suppress(OSError):await writer.wait_closed()


async def serve():
    from . import anime_research,anime_web
    CACHE.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    with sqlite3.connect(CACHE,timeout=30) as db:
        db.execute('PRAGMA journal_mode=WAL')
        anime_research.schema(db);anime_web.schema(db)
    CACHE.chmod(0o600)
    path=Path(SOCKET);path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    path.unlink(missing_ok=True)
    server=await asyncio.start_unix_server(handle,str(path),limit=MAX_FRAME)
    path.chmod(0o600)
    try:
        async with server:await server.serve_forever()
    finally:path.unlink(missing_ok=True)


def call_tool(name,args):
    import socket
    payload=json.dumps({'name':name,'arguments':args},ensure_ascii=False).encode()+b'\n'
    if len(payload)>MAX_FRAME:raise ValueError('request too large')
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as client:
        client.settimeout(75);client.connect(SOCKET);client.sendall(payload)
        with client.makefile('rb') as stream:line=stream.readline(MAX_FRAME+1)
    response=json.loads(line)
    if not response.get('ok'):raise ValueError('research unavailable')
    return response['result']


def mcp_stdio():
    for line in sys.stdin:
        try:
            request=json.loads(line);identity=request.get('id');method=request.get('method');params=request.get('params') or {}
            if identity is None:continue
            if method=='initialize':result={'protocolVersion':'2025-03-26','capabilities':{'tools':{}},'serverInfo':{'name':'anime-research','version':'1.0'}}
            elif method=='tools/list':result={'tools':TOOLS}
            elif method=='tools/call':
                try:result={'content':[{'type':'text','text':json.dumps(call_tool(params.get('name'),params.get('arguments')),ensure_ascii=False)}]}
                except (ValueError,OSError,TypeError):result={'content':[{'type':'text','text':'资料暂时不可用'}],'isError':True}
            else:
                print(json.dumps({'jsonrpc':'2.0','id':identity,'error':{'code':-32601,'message':'Method not found'}}),flush=True);continue
            print(json.dumps({'jsonrpc':'2.0','id':identity,'result':result},ensure_ascii=False),flush=True)
        except (ValueError,TypeError,KeyError):
            continue


if __name__=='__main__':
    if '--mcp' in sys.argv:mcp_stdio()
    else:asyncio.run(serve())
