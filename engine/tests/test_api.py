import os
import tempfile
os.environ['SPEECH_TOKEN'] = 'test-secret-' * 4
os.environ['SPEECH_DATA'] = tempfile.mkdtemp(prefix='speech-tests-')
from fastapi.testclient import TestClient
from app import main
from test_pipeline import reference

client = TestClient(main.app)  # No lifespan: never loads/downloads the real model.
headers = {'Authorization': 'Bearer ' + os.environ['SPEECH_TOKEN']}


def payload(key='one'):
    return {'requestkey': key, 'owner': 1, 'slides': [{'title': 'Slide 1', 'text': 'Xin chào.'}],
            'voice': 'test', 'speed': 1, 'pitch': 0}


def test_auth_required():
    assert client.get('/v1/health').status_code == 401
    assert client.post('/v1/jobs', json=payload()).status_code == 401


def test_idempotency_and_conflict():
    body = payload()
    response = client.post('/v1/jobs', json=body, headers=headers)
    assert response.status_code == 202
    assert client.post('/v1/jobs', json=body, headers=headers).json() == response.json()
    body['slides'][0]['text'] = 'Đã thay đổi.'
    assert client.post('/v1/jobs', json=body, headers=headers).status_code == 409
    ident = response.json()['id']
    assert client.get('/v1/jobs/' + ident, headers=headers).json()['status'] == 'queued'
    assert client.get('/v1/jobs/' + ident + '/audio', headers=headers).status_code == 409


def test_clone_requires_consent_and_valid_audio():
    body = payload('clone')
    body['reference'] = reference()
    assert client.post('/v1/jobs', json=body, headers=headers).status_code == 422
    body['consent'] = True
    assert client.post('/v1/jobs', json=body, headers=headers).status_code == 202
    body.update(requestkey='bad-clone', reference='invalid')
    assert client.post('/v1/jobs', json=body, headers=headers).status_code == 422


def test_bounds_and_unknown_job():
    body = payload('bounds')
    body['pitch'] = 100
    assert client.post('/v1/jobs', json=body, headers=headers).status_code == 422
    assert client.get('/v1/jobs/unknown', headers=headers).status_code == 404


def test_worker_persists_output_without_retaining_reference(monkeypatch):
    import threading
    import time
    class FakePipeline:
        def run(self, ident, data, progress_cb=None):
            return [{'index': 0, 'title': 'Slide 1', 'start': 0, 'end': 1}]
    monkeypatch.setattr(main, 'PIPE', FakePipeline())
    ident = client.post('/v1/jobs', json=payload('worker'), headers=headers).json()['id']
    stop = threading.Event()
    thread = threading.Thread(target=main.worker, args=(stop,))
    thread.start()
    try:
        for _ in range(100):
            if main.getjob(ident)['status'] == 'done':
                break
            time.sleep(.02)
        row = main.getjob(ident)
        assert row['status'] == 'done'
        assert row['payload'] == '{}'
    finally:
        stop.set()
        thread.join(2)


def test_oversized_request_rejected_before_json_parsing():
    response = client.post('/v1/jobs', content=b'x' * (8 * 1024 * 1024 + 1), headers=headers)
    assert response.status_code == 413


def test_shared_gemini_endpoints_disabled(monkeypatch):
    monkeypatch.setenv('GEMINI_API_KEY', 'should-never-be-used')
    assert client.get('/v1/documents/config', headers=headers).json()['enabled'] is False
    body = {'slides': [{'title': 'One', 'text': 'Hello'}], 'consent': True}
    assert client.post('/v1/documents/explain', json=body, headers=headers).status_code == 410
    assert client.post('/v1/documents/extract', json={'kind':'mp3','content':'YQ==','consent':True}, headers=headers).status_code == 422
    assert client.post('/v1/documents/validate-audio', json={'kind':'mp3','content':'YQ=='}).status_code == 401


def test_delete_job_requires_auth_key_and_cleans_output():
    body = payload('delete-test')
    ident = client.post('/v1/jobs', json=body, headers=headers).json()['id']
    folder = main.ROOT / ident
    folder.mkdir()
    (folder / 'audio.wav').write_bytes(b'test')
    url = '/v1/jobs/' + ident + '/delete'
    assert client.post(url, json={'requestkey': body['requestkey']}).status_code == 401
    assert client.post(url, json={'requestkey': 'wrong'}, headers=headers).status_code == 403
    assert client.post(url, json={'requestkey': body['requestkey']}, headers=headers).status_code == 200
    assert main.getjob(ident)['status'] == 'deleted'
    assert main.getjob(ident)['payload'] == '{}'
    assert not folder.exists()
    assert client.get('/v1/jobs/' + ident + '/audio', headers=headers).status_code == 409
    assert client.post(url, json={'requestkey': body['requestkey']}, headers=headers).status_code == 200


def test_running_deletion_is_not_resurrected(monkeypatch):
    import threading
    entered, release = threading.Event(), threading.Event()
    ident = client.post('/v1/jobs', json=payload('delete-running'), headers=headers).json()['id']
    class BlockingPipeline:
        def run(self, jobid, data, progress_cb=None):
            if jobid == ident:
                entered.set()
                assert release.wait(5)
                progress_cb(0, 1, 0)
            return []
    monkeypatch.setattr(main, 'PIPE', BlockingPipeline())
    stop = threading.Event()
    thread = threading.Thread(target=main.worker, args=(stop,))
    thread.start()
    try:
        assert entered.wait(5)
        response = client.post('/v1/jobs/' + ident + '/delete',
                               json={'requestkey': 'delete-running'}, headers=headers)
        assert response.status_code == 200
        stop.set()
        release.set()
        thread.join(5)
        assert not thread.is_alive()
        assert main.getjob(ident)['status'] == 'deleted'
    finally:
        stop.set(); release.set(); thread.join(5)
