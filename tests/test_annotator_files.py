"""annotator のサーバーの、上書きしない書き込み(project.json の衝突、楽譜の差し替え)の検査

採譜モデルがなくても通るように、小さな model.npz を検査の中で作る。
"""
import json
import os
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import numpy as np
import pytest

from piano_transcribe.annotator import server

SCORE = """<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="3.1">
  <part-list><score-part id="P1"><part-name>Piano</part-name></score-part></part-list>
  <part id="P1">
    <measure number="1">
      <attributes><divisions>1</divisions><time><beats>4</beats><beat-type>4</beat-type></time></attributes>
      <note><pitch><step>{step}</step><octave>4</octave></pitch><duration>4</duration><type>whole</type></note>
    </measure>
  </part>
</score-partwise>
"""


@pytest.fixture
def srv(tmp_path):
    """ポート 0 で立てたサーバーと、名前 p のプロジェクト(偽の model.npz)"""
    store = server.Store(str(tmp_path))
    d = tmp_path / 'p'
    d.mkdir()
    notes = np.array([[0.5, 1.0, 60, 64]], float)
    np.savez_compressed(d / 'model.npz', notes=notes, pedal=np.zeros((0, 2)), cand=np.zeros((0, 4)), duration=2.0)
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), server.make_handler(store))
    threading.Thread(target=httpd.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True).start()
    yield f'http://127.0.0.1:{httpd.server_address[1]}', d
    httpd.shutdown()
    httpd.server_close()


def req(url, body=None, method=None):
    """(状態コード, JSON) を返す。body が dict なら JSON で、bytes ならそのまま送る"""
    data = json.dumps(body).encode() if isinstance(body, dict) else body
    r = urllib.request.Request(url, data=data, method=method or ('POST' if data is not None else 'GET'))
    try:
        with urllib.request.urlopen(r) as res:
            return res.status, json.loads(res.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def save_body(base_mtime):
    return dict(notes=[dict(id='m0', on=0.5, off=1.0, pitch=60, vel=64)], candidates=[], deleted=[], pedal=[],
                judgments={}, base_mtime=base_mtime)


def test_保存の衝突とバックアップ(srv):
    url, d = srv
    code, res = req(f'{url}/api/projects/p')
    assert code == 200 and res['saved_mtime'] is None
    code, r1 = req(f'{url}/api/projects/p/save', save_body(None))
    assert code == 200 and r1['saved_mtime'] == os.path.getmtime(d / 'project.json')
    assert not (d / 'project.json.bak').exists()
    assert 'base_mtime' not in json.load(open(d / 'project.json'))
    # 2回目の保存(読み込んだときの時刻を送り返す)で .bak ができる
    first = (d / 'project.json').read_text()
    code, r2 = req(f'{url}/api/projects/p/save', save_body(r1['saved_mtime']))
    assert code == 200 and (d / 'project.json.bak').read_text() == first
    assert req(f'{url}/api/projects/p')[1]['saved_mtime'] == r2['saved_mtime']
    # 古い saved_mtime(別の画面が先に保存した)なら 409 で、project.json は変わらない
    os.utime(d / 'project.json', (r2['saved_mtime'] + 5, r2['saved_mtime'] + 5))
    now = (d / 'project.json').read_text()
    code, res = req(f'{url}/api/projects/p/save', save_body(r2['saved_mtime']))
    assert code == 409 and '別の画面' in res['error'] and res['exists']['path'].endswith('project.json')
    assert res['suggestion'] is None
    assert (d / 'project.json').read_text() == now
    # 画面で「上書き」を選んだら保存できる
    code, res = req(f'{url}/api/projects/p/save', dict(save_body(r2['saved_mtime']), overwrite=True))
    assert code == 200
    assert (d / 'p.mid').exists() and not list(d.glob('*.part'))


def test_楽譜の差し替え(srv, tmp_path):
    url, d = srv
    code, res = req(f'{url}/api/projects/p/score?name=a.xml', SCORE.format(step='C').encode())
    assert code == 200, res
    # 違う楽譜を指定すると 409、score.xml と .name は変わらない
    code, res = req(f'{url}/api/projects/p/score?name=b.xml', SCORE.format(step='D').encode())
    assert code == 409 and 'a.xml' in res['error'] and res['exists']['path'].endswith('score.xml')
    assert '<step>C</step>' in (d / 'score.xml').read_text() and (d / 'score.xml.name').read_text() == 'a.xml'
    # ?overwrite=1(生のバイト列)なら置き換わる
    code, res = req(f'{url}/api/projects/p/score?name=b.xml&overwrite=1', SCORE.format(step='D').encode())
    assert code == 200
    assert '<step>D</step>' in (d / 'score.xml').read_text() and (d / 'score.xml.name').read_text() == 'b.xml'
    # パスで指定(JSON の本文)なら "overwrite": true
    p = tmp_path / 'e.musicxml'
    p.write_text(SCORE.format(step='E'))
    assert req(f'{url}/api/projects/p/score', dict(path=str(p)))[0] == 409
    assert req(f'{url}/api/projects/p/score', dict(path=str(p), overwrite=True))[0] == 200
    assert '<step>E</step>' in (d / 'score.xml').read_text() and (d / 'score.xml.name').read_text() == 'e.musicxml'
    # 同じ楽譜を指定し直すだけなら確かめない
    assert req(f'{url}/api/projects/p/score', dict(path=str(p)))[0] == 200
    # 読めない楽譜は 400 で、元の楽譜が残る
    code, res = req(f'{url}/api/projects/p/score?overwrite=1', b'<not musicxml')
    assert code == 400 and '<step>E</step>' in (d / 'score.xml').read_text()
    assert not list(d.glob('*.part'))


def test_読み込みで楽譜を差し替えるときも確かめる(srv, tmp_path):
    url, d = srv
    (d / 'audio.wav').write_bytes(b'RIFF')  # 同じ大きさの録音なら、採譜し直さずに既存のプロジェクトを開く
    wav = tmp_path / 'p.wav'
    wav.write_bytes(b'RIFF')
    a, b = tmp_path / 'a.xml', tmp_path / 'b.xml'
    a.write_text(SCORE.format(step='C'))
    b.write_text(SCORE.format(step='D'))
    assert req(f'{url}/api/open', dict(path=str(wav), score=str(a))) == (200, {'name': 'p'})
    code, res = req(f'{url}/api/open', dict(path=str(wav), score=str(b)))
    assert code == 409 and res['name'] == 'p'  # やめたときに楽譜はそのままで開けるように名前も返す
    assert '<step>C</step>' in (d / 'score.xml').read_text()
    assert req(f'{url}/api/open', dict(path=str(wav), score=str(b), overwrite=True))[0] == 200
    assert '<step>D</step>' in (d / 'score.xml').read_text()
