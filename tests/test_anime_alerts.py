import json
from pathlib import Path
import time

import httpx
import pytest

from rss_pipeline import anime,anime_alerts,anime_ops,material

HOOK='https://hooks.slack.com/services/TTEST/BTEST/test-secret-value'
EVENT={'event':'alert','key':'processing_failures','severity':'warning','detail':{'retrying':4}}


def test_slack_uses_native_payload_and_requires_delivery_confirmation(monkeypatch,capsys):
    monkeypatch.setenv('ANIME_ALERT_WEBHOOK',HOOK)
    monkeypatch.setenv('ANIME_ALERT_PROVIDER','auto')
    monkeypatch.setenv('ANIME_ALERT_WEBHOOK_TOKEN','generic-token-must-not-be-forwarded')
    monkeypatch.setattr(material,'_public_url',lambda url:None)
    calls=[]
    def handler(req):
        calls.append(req)
        assert 'Authorization' not in req.headers
        payload=json.loads(req.content)
        assert '等待重试：4 条' in payload['text']
        assert payload['blocks'][0]['text']['type']=='plain_text'
        assert 'channel' not in payload and 'service' not in payload
        return httpx.Response(200,text='ok' if len(calls)==1 else 'unexpected body containing test-secret-value')
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert anime_alerts.deliver([EVENT],client)=='sent'
        assert anime_alerts.deliver([EVENT],client)=='failed'
    output=capsys.readouterr().out
    assert 'test-secret-value' not in output and HOOK not in output


@pytest.mark.parametrize('bad',['https://workspace.slack.com','https://hooks.slack.com/services/T/B',
    'http://hooks.slack.com/services/T/B/S','https://hooks.slack.com.evil.example/services/T/B/S',
    'https://user:password@hooks.slack.com/services/T/B/S','https://hooks.slack.com/services/T/B/S?extra=1'])
def test_workspace_or_invalid_hook_is_rejected_without_changes(tmp_path,bad):
    path=tmp_path/'env';path.write_text('ANIME_INGEST_TOKEN=keep-this\n')
    with pytest.raises(ValueError):anime_alerts.configure_slack(path,bad)
    assert path.read_text()=='ANIME_INGEST_TOKEN=keep-this\n'


def test_secure_configuration_keeps_model_and_ingest_credentials(tmp_path):
    path=tmp_path/'env'
    original='ANIME_INGEST_TOKEN=keep-ingest\nOPENCODE_API_KEY=keep-model-key\nANIME_MODEL=keep-model\nANIME_REASONING=high\n'
    path.write_text(original+'ANIME_ALERT_WEBHOOK_TOKEN=old-generic-secret\n')
    anime_alerts.configure_slack(path,HOOK,'https://workspace.slack.com','#所有-亚域告警')
    content=path.read_text()
    assert content.startswith(original) and 'ANIME_ALERT_PROVIDER=slack' in content
    assert 'old-generic-secret' not in content and 'ANIME_ALERT_WEBHOOK='+HOOK in content
    assert path.stat().st_mode & 0o777==0o600
    assert not list(tmp_path.glob('.alerts-config-*'))


def test_slack_recovers_only_incidents_previously_delivered(tmp_path,monkeypatch):
    now=int(time.time());calls=[]
    monkeypatch.setenv('ANIME_ALERT_WEBHOOK',HOOK);monkeypatch.setenv('ANIME_ALERT_PROVIDER','slack')
    monkeypatch.setattr(material,'_public_url',lambda url:None)
    def handler(req):calls.append(json.loads(req.content));return httpx.Response(200,text='ok')
    with anime.connect(tmp_path/'alerts.db') as db,httpx.Client(transport=httpx.MockTransport(handler)) as client:
        # An old incident that happened before Slack was configured must not flood the channel.
        db.execute('INSERT INTO anime_ops_alerts VALUES (?,?,?,?,?,?,?,?)',('old','warning',now-1000,now-900,now-800,'{}',now-800,0));db.commit()
        assert anime_ops.monitor(db,now,client)['delivery']=='idle'
        anime_ops.start_run(db,'worker',now-4000)
        assert anime_ops.monitor(db,now+1,client)['delivery']=='sent'
        assert '长时间未活动' in calls[-1]['text']
        anime_ops.finish_run(db,'worker',{},now+2)
        assert anime_ops.monitor(db,now+3,client)['delivery']=='sent'
        assert '已恢复' in calls[-1]['text']
        assert anime_ops.monitor(db,now+4,client)['delivery']=='idle'
        assert len(calls)==2


def test_slack_failed_delivery_is_retried_then_deduplicated(tmp_path,monkeypatch):
    now=int(time.time());calls=[]
    monkeypatch.setenv('ANIME_ALERT_WEBHOOK',HOOK);monkeypatch.setenv('ANIME_ALERT_PROVIDER','slack')
    monkeypatch.setattr(material,'_public_url',lambda url:None)
    def handler(req):calls.append(req);return httpx.Response(429 if len(calls)==1 else 200,text='ok')
    with anime.connect(tmp_path/'retry.db') as db,httpx.Client(transport=httpx.MockTransport(handler)) as client:
        anime_ops.start_run(db,'worker',now-4000)
        assert anime_ops.monitor(db,now,client)['delivery']=='failed'
        assert anime_ops.monitor(db,now+300,client)['delivery']=='sent'
        assert anime_ops.monitor(db,now+600,client)['delivery']=='idle'
        assert len(calls)==2


def test_slack_text_does_not_forward_arbitrary_details_or_mentions():
    event={'event':'alert','key':'<@channel>','severity':'critical',
           'detail':{'token':'private-value','pending':'<!channel>','raw':'<@U123>'}}
    rendered=json.dumps(anime_alerts.slack_payload([event]),ensure_ascii=False)
    assert 'private-value' not in rendered and '<@' not in rendered and '<!channel>' not in rendered
