import asyncio
import json
import time
from pathlib import Path

import pytest

from rss_pipeline import anime_acp


@pytest.mark.parametrize('error,reason,code',[
    ({'statusCode':429,'message':'Upstream request failed: [prefill_cap_refused] the cell is at capacity'},'upstream_capacity','AI_HTTP_429'),
    ({'status':429,'message':'rate_limit_exceeded'},'rate_limit','AI_HTTP_429'),
    ({'statusCode':429,'responseBody':'{"error":{"type":"GoUsageLimitError","message":"Go usage limit exceeded","metadata":{"limitName":"weekly"}}}'},'quota_exhausted','AI_quota_exhausted'),
    ({'statusCode':429,'message':'private provider message'},'rate_limit','AI_HTTP_429'),
])
def test_diagnostics_distinguish_capacity_quota_and_generic_rate_limit(error,reason,code):
    assert anime_acp.error_diagnostics(error)['reason']==reason
    assert str(anime_acp.classify(error))==code


def test_retry_after_and_limit_metadata_survive_without_exposing_error_text():
    error={'data':{'statusCode':429,'responseHeaders':{'retry-after':'180','authorization':'Bearer PRIVATE_SECRET'},
        'responseBody':json.dumps({'error':{'type':'GoUsageLimitError','metadata':{'limitName':'monthly'}}})}}
    result=anime_acp.error_diagnostics(error)
    assert result['retry_after']==180 and result['limit_window']=='monthly'
    assert anime_acp.classify(error).retry_after==180
    assert 'PRIVATE_SECRET' not in json.dumps(result)


def test_http_date_milliseconds_and_malformed_delays_are_bounded():
    assert anime_acp.error_diagnostics({'headers':{'Retry-After':'Thu, 01 Jan 1970 00:02:00 GMT'}},now=60)['retry_after']==60
    assert anime_acp.error_diagnostics({'retryAfterMs':5500})['retry_after']==6
    assert anime_acp.error_diagnostics({'retryAfter':999999999})['retry_after']==86400
    assert anime_acp.error_diagnostics({'retryAfter':{}})['retry_after'] is None


def test_request_text_is_not_misclassified_as_provider_error():
    info=anime_acp.error_diagnostics({'statusCode':500,'message':'Internal error',
        'requestBodyValues':{'messages':[{'content':'429 rate_limit_exceeded prefill_cap_refused quota exceeded'}]}})
    assert info['reason']=='unspecified' and info['provider_code'] is None


def test_retry_update_cancels_only_session_and_logs_safe_diagnostics(capsys):
    async def run():
        acp=anime_acp.ACPProcess(Path('.'),{})
        future=asyncio.get_running_loop().create_future();sent=[]
        acp.sessions['one']={'id':'one','future':future,'call':'safe-hash'}
        acp.sessions['two']={'id':'two','future':asyncio.get_running_loop().create_future()}
        async def send(message):sent.append(message)
        acp.send=send
        await acp.update({'sessionId':'one','update':{'sessionUpdate':'session_info_update','_meta':{'opencode/retry':{
            'next':(time.time()+120)*1000,
            'error':{'statusCode':429,'message':'[prefill_cap_refused] PRIVATE_MESSAGE','responseHeaders':{'authorization':'Bearer PRIVATE_TOKEN'}}}}}})
        with pytest.raises(Exception) as caught:await future
        assert caught.value.retry_after>=119
        assert sent[0]['params']['sessionId']=='one' and not acp.sessions['two']['future'].done()
        output=capsys.readouterr().out
        assert 'upstream_capacity' in output and 'safe-hash' in output
        assert 'PRIVATE_MESSAGE' not in output and 'PRIVATE_TOKEN' not in output
    asyncio.run(run())
