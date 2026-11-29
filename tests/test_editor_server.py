"""採譜 GUI のサーバー(piano_transcribe/editor/server.py)の検査

今後のタスクも足していくファイル。補助:
  make_project(root, name)  偽の model.npz と短い合成音の audio.wav でプロジェクトを作る
  editor_server             ポート 0 で立てたサーバーを返す fixture(Server: .port .root .request(...))
"""
import http.client
import json
import threading
import wave
from http.server import ThreadingHTTPServer

import numpy as np
import pytest

from piano_transcribe.editor import server

FRAMES = 100  # 1秒分(100fps)


def make_project(root, name='demo', seconds=1.0, sr=16000):
    """偽の model.npz(音符1つ・ペダルなし・フレームごとの出力は0)と、440Hz の合成音の audio.wav"""
    import os
    d = os.path.join(root, name)
    os.makedirs(d, exist_ok=True)
    t = np.arange(int(sr * seconds)) / sr
    pcm = (0.3 * np.sin(2 * np.pi * 440 * t) * 32767).astype('<i2')
    with wave.open(os.path.join(d, 'audio.wav'), 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())
    n = int(seconds * 100)
    out = {k: np.zeros((n, 88), np.float16) for k in
           ('frame_output', 'reg_onset_output', 'reg_offset_output', 'velocity_output')}
    np.savez_compressed(os.path.join(d, 'model.npz'),
                        notes=np.array([[0.1, 0.8, 69, 64]], float), pedal=np.zeros((0, 2)),
                        cand=np.zeros((0, 4)), duration=seconds, **out)
    return d


class Server:
    def __init__(self, httpd, root):
        self.httpd, self.root = httpd, root
        self.port = httpd.server_address[1]

    def request(self, method, path, body=None, headers=None):
        """(状態コード, 本文のバイト列)。headers に Host を入れると Host ヘッダを差し替えられる"""
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)
        try:
            c.request(method, path, body=body, headers=headers or {})
            r = c.getresponse()
            return r.status, r.read()
        finally:
            c.close()

    def json(self, method, path, obj=None, headers=None):
        body = None if obj is None else json.dumps(obj).encode('utf-8')
        status, raw = self.request(method, path, body, headers)
        return status, json.loads(raw)


@pytest.fixture
def editor_server(tmp_path):
    store = server.Store(str(tmp_path))
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), server.make_handler(store, extra_hosts=('127.0.0.1',)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield Server(httpd, str(tmp_path))
    httpd.shutdown()
    httpd.server_close()


def test_プロジェクト一覧(editor_server):
    make_project(editor_server.root, 'demo')
    status, body = editor_server.json('GET', '/api/projects')
    assert status == 200
    assert body == [dict(name='demo', ready=True, saved=False)]


@pytest.mark.parametrize('host', ['evil.example', 'evil.example:8765', 'localhost.evil.example'])
def test_Host_が不正なら403(editor_server, host):
    for method, path in [('GET', '/api/projects'), ('GET', '/'), ('POST', '/api/open')]:
        status, body = editor_server.json(method, path, headers={'Host': host})
        assert status == 403
        assert 'localhost' in body['error']


@pytest.mark.parametrize('host', ['localhost:8765', '127.0.0.1', '[::1]:8765', '192.168.1.20:8765'])
def test_Host_が正しければ通る(editor_server, host):
    status, _ = editor_server.json('GET', '/api/projects', headers={'Host': host})
    assert status == 200


def test_serve_の_host_が許される(tmp_path):
    store = server.Store(str(tmp_path))
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), server.make_handler(store, extra_hosts=('mymac.local',)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        s = Server(httpd, str(tmp_path))
        assert s.json('GET', '/api/projects', headers={'Host': 'mymac.local:8765'})[0] == 200
        assert s.json('GET', '/api/projects', headers={'Host': 'evil.example'})[0] == 403
    finally:
        httpd.shutdown()
        httpd.server_close()
