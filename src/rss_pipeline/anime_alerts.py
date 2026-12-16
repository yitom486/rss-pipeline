"""Slack Incoming Webhook formatting and private notification configuration."""
import getpass
import json
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import urlsplit
from datetime import datetime,timezone

import httpx

SLACK_HOSTS={'hooks.slack.com','hooks.slack-gov.com'}
LABELS={'queue_backlog':'资讯处理积压','processing_failures':'处理任务等待重试',
        'upstream_stale':'上游已超过 24 小时没有新批次',
        'collection_stale':'主机已超过 24 小时没有成功采集',
        'archived_failures':'处理失败已归档，等待排查',
        'worker_stale':'后台处理长时间未活动','worker_failed':'后台处理任务失败',
        'backup_stale':'数据库备份未按时完成','backup_failed':'数据库备份失败',
        'website_delivery':'网站成品推送异常','integration_test':'告警通道联通测试'}


def validate_slack_webhook(value):
    try:
        p=urlsplit(value)
        if (p.scheme!='https' or p.hostname not in SLACK_HOSTS or p.port not in (None,443)
                or p.username or p.password or p.query or p.fragment
                or not re.fullmatch(r'/services/[A-Za-z0-9_-]+/[A-Za-z0-9_-]+/[A-Za-z0-9_-]+',p.path)):
            raise ValueError()
    except (ValueError,TypeError):raise ValueError('invalid_slack_incoming_webhook') from None
    return value


def provider(webhook):
    kind=os.environ.get('ANIME_ALERT_PROVIDER','auto')
    if kind not in ('auto','generic','slack'):raise ValueError('invalid_alert_provider')
    return ('slack' if urlsplit(webhook).hostname in SLACK_HOSTS else 'generic') if kind=='auto' else kind


def slack_payload(events):
    sections=[]
    for event in events:
        key=event['key'];detail=event.get('detail',{})
        status='已恢复' if event['event']=='resolved' else {'warning':'提醒','critical':'严重'}.get(event.get('severity'),'通知')
        lines=['亚域空间 RSS｜'+LABELS.get(key,'服务状态变化'),'状态：'+status]
        def number(name):
            value=detail.get(name)
            return int(value) if isinstance(value,(int,float)) and not isinstance(value,bool) else None
        if key=='integration_test':lines.append('告警通道接入测试，不代表资讯服务发生故障。')
        if number('pending') is not None:lines.append('待处理：'+str(number('pending'))+' 条')
        if number('retrying') is not None:lines.append('等待重试：'+str(number('retrying'))+' 条')
        if number('archived') is not None:lines.append('失败归档：'+str(number('archived'))+' 条')
        if number('oldestAgeSeconds') is not None:lines.append('最早任务已等待约 '+str(number('oldestAgeSeconds')//60)+' 分钟')
        for field,label in [('lastActivityAt','最近任务活动'),('lastVerifiedAt','最近备份验证'),('finishedAt','任务结束')]:
            value=number(field)
            if value is not None:
                try:lines.append(label+'：'+datetime.fromtimestamp(value,timezone.utc).strftime('%Y-%m-%d %H:%M UTC'))
                except (ValueError,OverflowError,OSError):pass
        sections.append('\n'.join(lines))
    text='\n\n'.join(sections)
    return {'text':text[:3900],'blocks':[{'type':'section','text':{'type':'plain_text','text':s[:2900],'emoji':False}} for s in sections[:40]]}


def deliver(events,client=None):
    webhook=os.environ.get('ANIME_ALERT_WEBHOOK','')
    if not webhook:return 'not_configured'
    try:
        from .material import _public_url
        if not webhook.startswith('https://'):raise ValueError('HTTPS required')
        p=urlsplit(webhook);kind=provider(webhook)
        if kind=='slack':validate_slack_webhook(webhook)
        elif p.hostname and (p.hostname.endswith('.slack.com') or p.hostname.endswith('.slack-gov.com')):
            raise ValueError('Slack requires an Incoming Webhook URL')
        _public_url(webhook)
        payload=slack_payload(events) if kind=='slack' else {'service':'anime-rss','events':events}
        headers={}
        if kind=='generic' and os.environ.get('ANIME_ALERT_WEBHOOK_TOKEN'):
            headers['Authorization']='Bearer '+os.environ['ANIME_ALERT_WEBHOOK_TOKEN']
        if client is None:
            with httpx.Client(timeout=10,follow_redirects=False) as sender:
                response=sender.post(webhook,json=payload,headers=headers)
        else:response=client.post(webhook,json=payload,headers=headers)
        response.raise_for_status()
        if response.is_redirect:raise ValueError('Redirect not accepted')
        if kind=='slack' and (response.status_code!=200 or response.text.strip()!='ok'):
            raise ValueError('Slack did not confirm delivery')
        return 'sent'
    except (httpx.HTTPError,ValueError,OSError):
        # Webhook URLs embed secrets; never log exceptions or response bodies.
        print(json.dumps({'service':'anime-rss','error':'alert_delivery_failed'}))
        return 'failed'


def configure_slack(path,webhook,workspace='',channel=''):
    validate_slack_webhook(webhook)
    for value in (workspace,channel):
        if '\n' in value or '\r' in value:raise ValueError('invalid_alert_label')
    settings={'ANIME_ALERT_PROVIDER':'slack','ANIME_ALERT_WEBHOOK':webhook}
    if workspace:settings['ANIME_ALERT_WORKSPACE']=workspace
    if channel:settings['ANIME_ALERT_CHANNEL']=channel
    existing=path.read_text().splitlines() if path.exists() else []
    replace=set(settings)|{'ANIME_ALERT_WEBHOOK_TOKEN'}
    lines=[line for line in existing if line.split('=',1)[0].strip() not in replace]
    lines.extend(key+'='+value for key,value in settings.items())
    path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    fd,temp=tempfile.mkstemp(prefix='.alerts-config-',dir=path.parent)
    try:
        with os.fdopen(fd,'w') as out:out.write('\n'.join(lines)+'\n')
        os.replace(temp,path);path.chmod(0o600)
    finally:Path(temp).unlink(missing_ok=True)


def prompt_configure(path):
    hook=getpass.getpass('Slack Incoming Webhook URL（隐藏输入）: ').strip()
    workspace=os.environ.get('ANIME_ALERT_WORKSPACE','')
    channel=os.environ.get('ANIME_ALERT_CHANNEL','')
    configure_slack(path,hook,workspace,channel)
    print(json.dumps({'configured':'slack','secretPrinted':False,'testCommand':'uv run python -m rss_pipeline.anime_ops notify-test'}))
