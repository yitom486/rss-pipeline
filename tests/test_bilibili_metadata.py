import json
import threading
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer

import httpx
import pytest

from rss_pipeline.bilibili_metadata import Metadata, FetchError, make_handler


def client_fixture(*, code=0, broken=False):
    calls = []
    def respond(request):
        calls.append(request)
        if code:
            return httpx.Response(200, json={'code': code})
        if 'review' in request.url.path:
            return httpx.Response(200, json={'code': 0, 'result': {'media': {'media_id': 1565, 'season_id': 999, 'title': '测试作品'}}})
        assert request.url.params['season_id'] == '999'
        return httpx.Response(200, json={'code': 0, 'result': {'episodes': [] if broken else [
            {'id': 68540, 'title': '01', 'long_title': '第一集', 'badge': '会员'},
            {'id': 68541, 'title': 'SP', 'long_title': ''}]}})
    return httpx.Client(transport=httpx.MockTransport(respond)), calls


def test_normalization_cache_persistence(tmp_path):
    client, calls = client_fixture()
    path = tmp_path / 'cache.db'
    service = Metadata(path, client=client)
    data, state = service.get(1565)
    assert state == 'MISS'
    assert data['seasonId'] == 999
    assert data['episodes'] == [{'epId': 68540, 'indexLabel': '01', 'title': '第一集', 'badge': '会员'}, {'epId': 68541, 'indexLabel': 'SP'}]
    assert data['updatedAt'].endswith('Z')
    assert service.get(1565) == (data, 'HIT')
    assert Metadata(path, client=client).get(1565) == (data, 'HIT')
    assert len(calls) == 2


def test_stale_preserves_success(tmp_path):
    client, calls = client_fixture()
    service = Metadata(tmp_path / 'cache.db', client=client, ttl=-1)
    original, _ = service.get(1565)
    failed, _ = client_fixture(code=-352)
    service.client = failed
    data, state = service.get(1565)
    assert state == 'STALE' and data['stale'] is True
    assert data['updatedAt'] == original['updatedAt']
    assert data['episodes'] == original['episodes']
    assert service.get(1565)[1] == 'STALE'


@pytest.mark.parametrize('code,status', [(-404, 'empty'), (-352, 'blocked'), (-412, 'blocked'), (-999, 'unavailable')])
def test_api_errors(tmp_path, code, status):
    client, _ = client_fixture(code=code)
    with pytest.raises(FetchError) as exc:
        Metadata(tmp_path / 'cache.db', client=client).get(1565)
    assert exc.value.status == status


def test_empty_episodes_not_success(tmp_path):
    client, _ = client_fixture(broken=True)
    with pytest.raises(FetchError) as exc:
        Metadata(tmp_path / 'cache.db', client=client).get(1565)
    assert exc.value.status == 'unavailable'


@pytest.mark.parametrize('response', [httpx.Response(403), httpx.Response(200, text='<html>blocked</html>'), httpx.Response(200, json={'code': 0})])
def test_http_and_malformed_errors(tmp_path, response):
    client = httpx.Client(transport=httpx.MockTransport(lambda r: response))
    with pytest.raises(FetchError) as exc:
        Metadata(tmp_path / 'cache.db', client=client).get(1565)
    assert exc.value.status == ('blocked' if response.status_code == 403 else 'unavailable')


def test_singleflight(tmp_path):
    client, calls = client_fixture()
    service = Metadata(tmp_path / 'cache.db', client=client)
    original = service.fetch
    entered, release = threading.Event(), threading.Event()
    def fetch(media_id):
        entered.set()
        assert release.wait(5)
        return original(media_id)
    service.fetch = fetch
    with ThreadPoolExecutor(max_workers=8) as pool:
        first = pool.submit(service.get, 1565)
        assert entered.wait(5)
        others = [pool.submit(service.get, 1565) for _ in range(7)]
        release.set()
        results = [first.result()] + [f.result() for f in others]
    assert all(r[0] == results[0][0] for r in results)
    assert len(calls) == 2


def test_http_auth_and_validation(tmp_path):
    client, calls = client_fixture()
    service = Metadata(tmp_path / 'cache.db', client=client)
    server = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(service, 'test-token'))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with httpx.Client(base_url=f'http://127.0.0.1:{server.server_port}', trust_env=False) as http:
            assert http.get('/v1/bilibili/media/1565').status_code == 401
            assert not calls
            for value in ['0', '-1', '1.2', '9007199254740992', 'abc', 'https://example.com']:
                response = http.get('/v1/bilibili/media/' + value, headers={'Authorization': 'Bearer test-token'})
                assert response.status_code == 400
                assert response.json()['schemaVersion'] == 1
            response = http.get('/v1/bilibili/media/1565', headers={'Authorization': 'Bearer test-token'})
            assert response.status_code == 200
            assert response.headers['X-Metadata-Cache'] == 'MISS'
            assert http.get('/v1/bilibili/media/1565', headers={'Authorization': 'Bearer test-token'}).headers['X-Metadata-Cache'] == 'HIT'
            assert len(calls) == 2
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
