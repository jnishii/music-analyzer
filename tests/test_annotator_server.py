"""採譜 GUI のサーバー(piano_transcribe/annotator/server.py)の検査

今後のタスクも足していくファイル。補助:
  make_project(root, name)  偽の model.npz と短い合成音の audio.wav でプロジェクトを作る
  annotator_server             ポート 0 で立てたサーバーを返す fixture(Server: .port .root .request(...))
"""
import http.client
import json
import shutil
import threading
import urllib.parse
import wave
from http.server import ThreadingHTTPServer

import numpy as np
import pytest

from piano_transcribe.annotator import server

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
def annotator_server(tmp_path):
    store = server.Store(str(tmp_path))
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), server.make_handler(store, extra_hosts=('127.0.0.1',)))
    threading.Thread(target=httpd.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True).start()
    yield Server(httpd, str(tmp_path))
    httpd.shutdown()
    httpd.server_close()


def test_プロジェクト一覧(annotator_server):
    make_project(annotator_server.root, 'demo')
    status, body = annotator_server.json('GET', '/api/projects')
    assert status == 200
    assert len(body) == 1
    p = body[0]
    assert {k: p[k] for k in ('name', 'ready', 'saved', 'score', 'start')} == dict(name='demo', ready=True, saved=False, score=False, start=False)
    assert isinstance(p['mtime'], float) and p['source'] == ''


@pytest.mark.parametrize('host', ['evil.example', 'evil.example:8765', 'localhost.evil.example'])
def test_Host_が不正なら403(annotator_server, host):
    for method, path in [('GET', '/api/projects'), ('GET', '/'), ('POST', '/api/open')]:
        status, body = annotator_server.json(method, path, headers={'Host': host})
        assert status == 403
        assert 'localhost' in body['error']


@pytest.mark.parametrize('host', ['localhost:8765', '127.0.0.1', '[::1]:8765', '192.168.1.20:8765'])
def test_Host_が正しければ通る(annotator_server, host):
    status, _ = annotator_server.json('GET', '/api/projects', headers={'Host': host})
    assert status == 200


def test_serve_の_host_が許される(tmp_path):
    store = server.Store(str(tmp_path))
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), server.make_handler(store, extra_hosts=('mymac.local',)))
    threading.Thread(target=httpd.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True).start()
    try:
        s = Server(httpd, str(tmp_path))
        assert s.json('GET', '/api/projects', headers={'Host': 'mymac.local:8765'})[0] == 200
        assert s.json('GET', '/api/projects', headers={'Host': 'evil.example'})[0] == 403
    finally:
        httpd.shutdown()
        httpd.server_close()


def _wav_bytes(path, seconds=0.5, amp=0.3, freq=440, sr=16000):
    t = np.arange(int(sr * seconds)) / sr
    pcm = (amp * np.sin(2 * np.pi * freq * t) * 32767).astype('<i2')
    with wave.open(str(path), 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())
    return path.read_bytes()


@pytest.fixture
def no_transcribe(monkeypatch):
    """採譜のスレッドが動き出さないようにする(モデルなしで Store.create を検査する)"""
    monkeypatch.setattr(server.Store, '_transcribe', lambda self, name: None)


def test_同じ録音を2回読むと同じプロジェクト_中身が違えば別(annotator_server, tmp_path, no_transcribe):
    import os
    a = _wav_bytes(tmp_path / 'a.wav', freq=440)
    b = _wav_bytes(tmp_path / 'b.wav', freq=880)  # 同じ大きさで中身が違う
    assert len(a) == len(b) and a != b
    s1, r1 = annotator_server.json('POST', '/api/open', dict(path=str(tmp_path / 'a.wav'), name='x'))
    assert s1 == 200
    # 採譜の完了とみなす(model.npz を置く)
    d = os.path.join(annotator_server.root, r1['name'])
    open(os.path.join(d, 'model.npz'), 'wb').close()
    s2, r2 = annotator_server.json('POST', '/api/open', dict(path=str(tmp_path / 'a.wav'), name='y'))
    assert r2['name'] == r1['name']
    s3, r3 = annotator_server.request('POST', '/api/upload?name=a.wav', a)
    assert json.loads(r3)['name'] == r1['name']  # アップロードでも同じ
    s4, r4 = annotator_server.json('POST', '/api/open', dict(path=str(tmp_path / 'b.wav'), name='x'))
    assert r4['name'] != r1['name']
    src = json.load(open(os.path.join(d, 'source.json'), encoding='utf-8'))
    import hashlib
    assert src['sha1'] == hashlib.sha1(a).hexdigest() and src['converted'] is False
    assert src['size'] == len(a) and src['path'] == str(tmp_path / 'a.wav')


def test_source_json_のない古いプロジェクトも_audio_wav_の_SHA1_で同じ録音とみなす(annotator_server, tmp_path, no_transcribe):
    import os
    d = make_project(annotator_server.root, 'old')
    data = open(os.path.join(d, 'audio.wav'), 'rb').read()
    status, raw = annotator_server.request('POST', '/api/upload?name=whatever.wav', data)
    assert json.loads(raw)['name'] == 'old'


@pytest.mark.skipif(shutil.which('ffmpeg') is None, reason='ffmpeg がない')
def test_flac_のアップロードは変換されてsource_jsonに残る(annotator_server, tmp_path, no_transcribe):
    import os
    import subprocess
    _wav_bytes(tmp_path / 'a.wav')
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-i', str(tmp_path / 'a.wav'), str(tmp_path / 'a.flac')], check=True)
    status, raw = annotator_server.request('POST', '/api/upload?name=a.flac', (tmp_path / 'a.flac').read_bytes())
    assert status == 200
    d = os.path.join(annotator_server.root, json.loads(raw)['name'])
    with wave.open(os.path.join(d, 'audio.wav')) as w:
        assert w.getsampwidth() == 3 and w.getframerate() == 16000
    src = json.load(open(os.path.join(d, 'source.json'), encoding='utf-8'))
    assert src['converted'] is True and src['path'] == 'a.flac'


def test_対応しない形式と壊れた録音は400でプロジェクトを残さない(annotator_server, no_transcribe):
    import os
    status, body = annotator_server.json('POST', '/api/open', dict(path=__file__, name='x'))
    assert status == 400
    status, raw = annotator_server.request('POST', '/api/upload?name=bad.wav', b'not a wav')
    assert status == 400
    assert os.listdir(annotator_server.root) == []


def test_meta_json_採譜の情報は保存で消えず_修正の件数が足される(annotator_server):
    import os
    d = make_project(annotator_server.root, 'm')
    notes = np.array([[0.1, 0.5, 60, 50], [0.6, 0.9, 62, 50], [0.7, 0.9, 64, 50]], float)
    np.savez_compressed(os.path.join(d, 'model.npz'), notes=notes, pedal=np.zeros((0, 2)),
                        cand=np.zeros((0, 4)), duration=1.0)
    meta_path = os.path.join(d, 'meta.json')
    json.dump({'transcription': {'torch': None, 'elapsed_seconds': 1.5}}, open(meta_path, 'w'))
    saved = [dict(id='m0', on=0.1, off=0.5, pitch=60, vel=50),       # そのまま
             dict(id='m1', on=0.6, off=0.9, pitch=63, vel=50),       # 音高の変更
             dict(id='u1', on=0.8, off=0.9, pitch=70, vel=50, edited=True, refined=True)]  # 追加(m2 は削除)
    st, r = annotator_server.json('POST', '/api/projects/m/save',
                               dict(notes=saved, candidates=[], deleted=[], overwrite=True))
    assert st == 200 and r['edits']['added'] == 1 and r['edits']['deleted'] == 1 and r['edits']['pitch_changed'] == 1
    meta = json.load(open(meta_path))
    assert meta['transcription']['elapsed_seconds'] == 1.5  # 採譜の情報は残る
    assert meta['edits']['moved'] == 0 and meta['edits']['refined'] == 1
    st, d2 = annotator_server.json('GET', '/api/projects/m')
    assert d2['meta']['edits']['added'] == 1


def test_transcription_info_は版が分からなくても書ける():
    info = server._transcription_info(object(), 3.0, 1.234)
    assert info['audio_seconds'] == 3.0 and info['elapsed_seconds'] == 1.23
    assert info['cand_threshold'] == server.CAND_THRESHOLD and info['python'] and info['numpy']
    assert info['device'] is None


def _notes():
    return [dict(id='m0', on=0.1, off=0.5, pitch=60, vel=50), dict(id='u1', on=0.6, off=0.9, pitch=64, vel=70)]


def test_MIDI_の書き出し_同名は409で元のファイルは変わらず_overwriteで上書き(annotator_server, tmp_path):
    import os
    make_project(annotator_server.root, 'x')
    out = tmp_path / 'out'
    out.mkdir()
    dst = str(out / 'a.mid')
    st, r = annotator_server.json('POST', '/api/projects/x/export', dict(notes=_notes(), pedal=[[0.2, 0.7]], path=dst))
    assert st == 200 and r['path'] == dst and r['notes'] == 2
    first = open(dst, 'rb').read()
    assert not os.path.exists(os.path.join(annotator_server.root, 'x', 'project.json'))  # 保存はしない
    st, r = annotator_server.json('POST', '/api/projects/x/export', dict(notes=_notes()[:1], pedal=[], path=dst))
    assert st == 409 and r['exists']['path'] == dst and r['suggestion'].endswith('a-2.mid')
    assert open(dst, 'rb').read() == first
    st, r = annotator_server.json('POST', '/api/projects/x/export', dict(notes=_notes()[:1], pedal=[], path=dst, overwrite=True))
    assert st == 200 and open(dst, 'rb').read() != first
    st, r = annotator_server.json('POST', '/api/projects/x/export', dict(notes=_notes(), path=dst, rename=str(out / 'a-2.mid')))
    assert st == 200 and os.path.exists(out / 'a-2.mid')
    meta = json.load(open(os.path.join(annotator_server.root, 'x', 'meta.json')))
    assert [e['path'] for e in meta['exports']] == [dst, dst, str(out / 'a-2.mid')]
    assert meta['exports'][0]['notes'] == 2 and 'at' in meta['exports'][0]
    st, d = annotator_server.json('GET', '/api/projects/x')
    assert d['export_default'] == str(out / 'a-2.mid')  # 前回の書き出し先


def test_MIDI_の書き出し_拡張子を補い_フォルダがなければ400(annotator_server, tmp_path):
    import os
    make_project(annotator_server.root, 'y')
    st, r = annotator_server.json('POST', '/api/projects/y/export', dict(notes=_notes(), path=str(tmp_path / 'b')))
    assert st == 200 and r['path'] == str(tmp_path / 'b.mid') and os.path.exists(tmp_path / 'b.mid')
    st, r = annotator_server.json('POST', '/api/projects/y/export', dict(notes=_notes(), path=str(tmp_path / 'none' / 'c.mid')))
    assert st == 400 and not os.path.exists(tmp_path / 'none')
    st, r = annotator_server.json('POST', '/api/projects/y/export', dict(notes=_notes(), path='c.mid'))
    assert st == 400


def test_MIDI_の書き出し先の既定は元の録音の隣_アップロードはプロジェクトのフォルダ(annotator_server, tmp_path):
    import os
    make_project(annotator_server.root, 'p')
    make_project(annotator_server.root, 'q')
    src = tmp_path / 'rec'
    src.mkdir()
    json.dump(dict(path=str(src / 'song.flac')), open(os.path.join(annotator_server.root, 'p', 'source.json'), 'w'))
    json.dump(dict(path='upl.wav'), open(os.path.join(annotator_server.root, 'q', 'source.json'), 'w'))
    assert annotator_server.json('GET', '/api/projects/p')[1]['export_default'] == str(src / 'song_annotated.mid')
    assert annotator_server.json('GET', '/api/projects/q')[1]['export_default'] == os.path.join(annotator_server.root, 'q', 'q_annotated.mid')

def test_browse_録音と楽譜とMIDIを振り分け_隠しファイルとほかは出さない(annotator_server, tmp_path):
    base = tmp_path / 'music'
    (base / 'sub').mkdir(parents=True)
    for n in ('a.wav', 'b.FLAC', 'c.xml', 'd.mxl', 'e.mid', 'f.txt', '.hidden.wav'):
        (base / n).write_bytes(b'x')
    s, r = annotator_server.json('GET', '/api/browse?dir=' + urllib.parse.quote(str(base)))
    assert s == 200 and r['dir'] == str(base) and r['parent'] == str(tmp_path)
    assert r['dirs'] == ['sub']
    kinds = {f['name']: f['kind'] for f in r['files']}
    assert kinds == {'a.wav': 'audio', 'b.FLAC': 'audio', 'c.xml': 'score', 'd.mxl': 'score', 'e.mid': 'midi'}
    s, r = annotator_server.json('GET', '/api/browse?dir=' + urllib.parse.quote(str(base / 'nothing')))
    assert s == 400 and 'error' in r


def test_browse_プロジェクトの印はパスと大きさと更新時刻が合うときだけ_既定は_Store_dir(annotator_server, tmp_path, no_transcribe):
    import os
    rec = tmp_path / 'rec'
    rec.mkdir()
    _wav_bytes(rec / 'a.wav', freq=440)
    _wav_bytes(rec / 'b.wav', freq=880)
    s, r = annotator_server.json('POST', '/api/open', dict(path=str(rec / 'a.wav'), name='x'))
    name = r['name']
    open(os.path.join(annotator_server.root, name, 'model.npz'), 'wb').close()
    s, r = annotator_server.json('GET', '/api/browse?dir=' + urllib.parse.quote(str(rec)))
    assert {f['name']: f.get('project') for f in r['files']} == {'a.wav': name, 'b.wav': None}
    # 更新時刻が変われば印は付かない(SHA-1 は計算しない)
    st = os.stat(rec / 'a.wav')
    os.utime(rec / 'a.wav', (st.st_atime, st.st_mtime + 100))
    s, r = annotator_server.json('GET', '/api/browse?dir=' + urllib.parse.quote(str(rec)))
    assert all(f.get('project') is None for f in r['files'])
    s, r = annotator_server.json('GET', '/api/browse')   # dir を省くと Store.dir(既定は今のフォルダ)
    assert s == 200 and r['dir'] == os.getcwd()


def test_自動保存は_project_json_だけ書き_bak_も_MIDI_も作らず_古い_base_mtime_は409(annotator_server):
    import os
    d = make_project(annotator_server.root, 'a')
    notes = [dict(id='m0', on=0.1, off=0.5, pitch=60, vel=50)]
    # 最初の保存(明示): project.json と MIDI ができる
    st, r = annotator_server.json('POST', '/api/projects/a/save', dict(notes=notes, candidates=[], deleted=[]))
    assert st == 200 and r['midi']
    mid = [f for f in os.listdir(d) if f.endswith('.mid')]
    assert len(mid) == 1
    mid_bytes = open(os.path.join(d, mid[0]), 'rb').read()
    # 自動保存: 編集を project.json に書くが、MIDI と .bak は作らない・変えない
    notes2 = notes + [dict(id='u1', on=0.6, off=0.9, pitch=64, vel=70)]
    st, r2 = annotator_server.json('POST', '/api/projects/a/save', dict(
        notes=notes2, candidates=[], deleted=[], auto=True, base_mtime=r['saved_mtime']))
    assert st == 200 and r2['midi'] is None and r2['saved_mtime']
    assert not os.path.exists(os.path.join(d, 'project.json.bak'))
    assert open(os.path.join(d, mid[0]), 'rb').read() == mid_bytes
    assert len(json.load(open(os.path.join(d, 'project.json')))['notes']) == 2
    # 古い base_mtime なら 409 で、書き込まない
    st, r3 = annotator_server.json('POST', '/api/projects/a/save', dict(
        notes=notes, candidates=[], deleted=[], auto=True, base_mtime=r['saved_mtime'] - 10))
    assert st == 409
    assert len(json.load(open(os.path.join(d, 'project.json')))['notes']) == 2
    # 明示の保存は .bak を作る
    st, _ = annotator_server.json('POST', '/api/projects/a/save', dict(
        notes=notes, candidates=[], deleted=[], base_mtime=r2['saved_mtime']))
    assert st == 200 and os.path.exists(os.path.join(d, 'project.json.bak'))

def _mix_wav_bytes(seconds=0.5, sr=22050):
    import io
    import wave
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((np.sin(np.arange(int(sr * seconds)) / 10) * 8000).astype('<i2').tobytes())
    return buf.getvalue()


def test_合成音源の書き出し_409_overwrite_別名_拡張子_フォルダなし_記録(annotator_server, tmp_path):
    import os
    import urllib.parse
    make_project(annotator_server.root, 'm')
    out = tmp_path / 'out'
    out.mkdir()
    dst = str(out / 'a_mix.wav')
    url = lambda **kw: '/api/projects/m/export_mix?' + urllib.parse.urlencode(kw)
    wav = _mix_wav_bytes()
    st, raw = annotator_server.request('POST', url(path=dst), wav)
    r = json.loads(raw)
    assert st == 200 and r['path'] == dst and r['sr'] == 22050 and abs(r['seconds'] - 0.5) < 1e-3
    assert open(dst, 'rb').read() == wav
    other = _mix_wav_bytes(0.2)
    st, raw = annotator_server.request('POST', url(path=dst), other)
    r = json.loads(raw)
    assert st == 409 and r['suggestion'].endswith('a_mix-2.wav') and open(dst, 'rb').read() == wav
    st, raw = annotator_server.request('POST', url(path=dst, overwrite=1), other)
    assert st == 200 and open(dst, 'rb').read() == other
    st, raw = annotator_server.request('POST', url(path=dst, rename=str(out / 'a_mix-2.wav')), wav)
    assert st == 200 and os.path.exists(out / 'a_mix-2.wav')
    st, raw = annotator_server.request('POST', url(path=str(out / 'b')), wav)  # 拡張子を補う
    assert st == 200 and json.loads(raw)['path'] == str(out / 'b.wav')
    st, raw = annotator_server.request('POST', url(path=str(tmp_path / 'none' / 'c.wav')), wav)
    assert st == 400 and not os.path.exists(tmp_path / 'none')
    assert annotator_server.request('POST', url(path=str(out / 'd.wav')), b'not a wav')[0] == 400
    assert not os.path.exists(out / 'd.wav')
    meta = json.load(open(os.path.join(annotator_server.root, 'm', 'meta.json')))
    assert [e['path'] for e in meta['mix_exports']] == [dst, dst, str(out / 'a_mix-2.wav'), str(out / 'b.wav')]
    assert 'exports' not in meta  # MIDI の書き出しの記録とは別
    assert annotator_server.json('GET', '/api/projects/m')[1]['mix_default'] == str(out / 'b.wav')


def test_合成音源の書き出し先の既定は録音の隣の_annotated_mix_wav(annotator_server, tmp_path):
    import os
    make_project(annotator_server.root, 'p')
    make_project(annotator_server.root, 'q')
    src = tmp_path / 'rec'
    src.mkdir()
    json.dump(dict(path=str(src / 'song.flac')), open(os.path.join(annotator_server.root, 'p', 'source.json'), 'w'))
    d = annotator_server.json('GET', '/api/projects/p')[1]
    assert d['mix_default'] == str(src / 'song_annotated_mix.wav') and d['export_default'] == str(src / 'song_annotated.mid')
    assert annotator_server.json('GET', '/api/projects/q')[1]['mix_default'] == os.path.join(annotator_server.root, 'q', 'q_annotated_mix.wav')


def _check(before, after, **kw):
    c = dict(before=before, after=after,
             candidates=dict(model=before, kong_peak=after + 0.003, partial_flux=after - 0.002, broadband_flux=None),
             info=dict(search=0.15), unclear=False, how='ok', checked_at='2026-12-02T00:00:00Z')
    c.update(kw)
    return c


def test_発音時刻の確認_削除した音の確認は落ち_音高とベロシティと録音の識別が補われる(annotator_server):
    import os
    d = make_project(annotator_server.root, 'oc')
    json.dump(dict(path='/x/rec.wav', sha1='abc123'), open(os.path.join(d, 'source.json'), 'w'))
    notes = [dict(id='m0', on=0.1, off=0.8, pitch=69, vel=64)]  # u1 は確認した後に削除した
    checks = {'m0': _check(0.105, 0.1), 'u1': _check(0.5, 0.52)}
    st, r = annotator_server.json('POST', '/api/projects/oc/save', dict(notes=notes, candidates=[], deleted=[],
                                                                      onset_checks=checks))
    assert st == 200 and r['edits']['onset_checks'] == 1
    saved = json.load(open(os.path.join(d, 'project.json')))['onset_checks']
    assert set(saved) == {'m0'}
    c = saved['m0']
    assert c['pitch'] == 69 and c['vel'] == 64 and c['audio_sha1'] == 'abc123' and c['info']['search'] == 0.15
    assert 'moved_after_check' not in c and c['after'] == 0.1
    ev = json.load(open(os.path.join(d, 'meta.json')))['onset_eval']
    assert ev['checks'] == 1 and ev['used'] == 1
    assert ev['methods']['kong_peak']['median_ms'] == 3.0 and ev['methods']['partial_flux']['median_ms'] == -2.0
    assert ev['methods']['broadband_flux']['n'] == 0 and ev['methods']['broadband_flux']['missing'] == 1


def test_発音時刻の確認_確認の後に動かした音は印が付き_評価から除かれ_戻せば印が消える(annotator_server):
    import os
    d = make_project(annotator_server.root, 'mv')
    checks = {'m0': _check(0.105, 0.1)}
    # 確認した後、ピアノロールで 20ms 動かした(画面の記録の after は確認したときの 0.1 のまま)
    notes = [dict(id='m0', on=0.12, off=0.8, pitch=69, vel=64)]
    st, r = annotator_server.json('POST', '/api/projects/mv/save', dict(notes=notes, candidates=[], deleted=[],
                                                                      onset_checks=checks))
    assert st == 200
    c = json.load(open(os.path.join(d, 'project.json')))['onset_checks']['m0']
    assert c['moved_after_check'] is True and c['after'] == 0.12 and c['checked_after'] == 0.1
    ev = json.load(open(os.path.join(d, 'meta.json')))['onset_eval']
    assert ev['checks'] == 1 and ev['moved_after_check'] == 1 and ev['used'] == 0
    assert ev['methods']['partial_flux']['median_ms'] is None
    # 読み直した記録のまま、確認したときの時刻に戻すと、印は消える
    notes[0]['on'] = 0.1
    st, r = annotator_server.json('POST', '/api/projects/mv/save', dict(notes=notes, candidates=[], deleted=[],
                                                                      onset_checks={'m0': c}, overwrite=True))
    assert st == 200
    c2 = json.load(open(os.path.join(d, 'project.json')))['onset_checks']['m0']
    assert 'moved_after_check' not in c2 and 'checked_after' not in c2 and c2['after'] == 0.1
    assert json.load(open(os.path.join(d, 'meta.json')))['onset_eval']['used'] == 1

# ---- 共有用 HTML の書き出し(T15)
import re  # noqa: E402

VIEW_SCORE = """<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="3.1">
  <part-list><score-part id="P1"><part-name>Piano</part-name></score-part></part-list>
  <part id="P1">
    <measure number="1">
      <attributes><divisions>1</divisions><time><beats>4</beats><beat-type>4</beat-type></time></attributes>
      <note><pitch><step>C</step><octave>4</octave></pitch><duration>2</duration><type>half</type></note>
      <note><pitch><step>E</step><octave>4</octave></pitch><duration>2</duration><type>half</type></note>
    </measure>
  </part>
</score-partwise>
"""


def _view_embed(html):
    m = re.search(r'window\.VIEW = (.*?);</script>', html, re.S)
    return json.loads(m.group(1))


def _no_external(html):
    """src・href・url() が外部(http/https/プロトコル相対)を指していないこと"""
    assert not re.findall(r'(?:src|href)\s*=\s*["\']?(?:https?:)?//', html)
    assert not re.findall(r'url\(\s*["\']?(?:https?:)?//', html)
    assert not re.findall(r'<link\b', html)
    assert not re.findall(r'<script[^>]*\bsrc=', html)


def test_共有用HTML_楽譜なし_409_overwrite_拡張子_フォルダなし_記録(annotator_server, tmp_path):
    import os
    make_project(annotator_server.root, 'v')
    out = tmp_path / 'out'
    out.mkdir()
    dst = str(out / 'a_view.html')
    body = dict(notes=_notes(), pedal=[[0.2, 0.7]], path=dst, judgments={}, onset_checks={'m0': dict(before=0.1, after=0.12, how='arrow')})
    st, r = annotator_server.json('POST', '/api/projects/v/export_view', body)
    assert st == 200 and r['path'] == dst and r['notes'] == 2 and r['audio'] is None
    html = open(dst, encoding='utf-8').read()
    _no_external(html)
    emb = _view_embed(html)
    assert emb['audio'] is None and len(emb['notes']) == 2 and emb['pedal'] == [[0.2, 0.7]]
    assert emb['original_svg'] is None and emb['onset']['total'] == 1 and emb['onset']['moved'] == 1
    assert not os.path.exists(os.path.join(annotator_server.root, 'v', 'project.json'))  # 保存はしない
    st, r = annotator_server.json('POST', '/api/projects/v/export_view', body)
    assert st == 409 and r['suggestion'].endswith('a_view-2.html') and open(dst, encoding='utf-8').read() == html
    st, r = annotator_server.json('POST', '/api/projects/v/export_view', dict(body, overwrite=True, dirty=True))
    assert st == 200 and '保存していない変更' in _view_embed(open(dst, encoding='utf-8').read())['note']
    st, r = annotator_server.json('POST', '/api/projects/v/export_view', dict(body, rename=str(out / 'b')))
    assert st == 200 and r['path'] == str(out / 'b.html') and os.path.exists(out / 'b.html')
    st, r = annotator_server.json('POST', '/api/projects/v/export_view', dict(body, path=str(tmp_path / 'none' / 'c.html')))
    assert st == 400 and not os.path.exists(tmp_path / 'none')
    assert annotator_server.json('POST', '/api/projects/v/export_view', dict(body, notes=[]))[0] == 400
    meta = json.load(open(os.path.join(annotator_server.root, 'v', 'meta.json')))
    assert [e['path'] for e in meta['view_exports']] == [dst, dst, str(out / 'b.html')]
    assert 'exports' not in meta and 'mix_exports' not in meta
    assert annotator_server.json('GET', '/api/projects/v')[1]['view_default'] == str(out / 'b.html')


def test_共有用HTMLの既定の書き出し先は録音の隣の_annotated_view_html(annotator_server, tmp_path):
    import os
    make_project(annotator_server.root, 'p')
    make_project(annotator_server.root, 'q')
    src = tmp_path / 'rec'
    src.mkdir()
    json.dump(dict(path=str(src / 'song.flac')), open(os.path.join(annotator_server.root, 'p', 'source.json'), 'w'))
    d = annotator_server.json('GET', '/api/projects/p')[1]
    assert d['view_default'] == str(src / 'song_annotated_view.html') and d['view_info']['ffmpeg'] in (True, False)
    assert d['view_info']['audio_bytes'] > 0
    assert annotator_server.json('GET', '/api/projects/q')[1]['view_default'] == os.path.join(annotator_server.root, 'q', 'q_annotated_view.html')


def test_共有用HTML_録音の埋め込み_ffmpegがあればmp3_なければWAV(annotator_server, tmp_path, monkeypatch):
    import base64
    import shutil
    make_project(annotator_server.root, 'a', seconds=1.0)
    body = lambda p: dict(notes=_notes(), pedal=[], path=str(tmp_path / p), include_audio=True)
    if shutil.which('ffmpeg'):
        st, r = annotator_server.json('POST', '/api/projects/a/export_view', body('m.html'))
        assert st == 200 and r['audio'] == 'mp3'
        emb = _view_embed(open(tmp_path / 'm.html', encoding='utf-8').read())
        assert emb['audio_mime'] == 'audio/mpeg' and base64.b64decode(emb['audio'])[:3] in (b'ID3', b'\xff\xfb', b'\xff\xf3')
    monkeypatch.setattr(shutil, 'which', lambda name: None)
    st, r = annotator_server.json('POST', '/api/projects/a/export_view', body('w.html'))
    assert st == 200 and r['audio'] == 'wav'
    html = open(tmp_path / 'w.html', encoding='utf-8').read()
    _no_external(html)
    assert base64.b64decode(_view_embed(html)['audio'])[:4] == b'RIFF'


def test_共有用HTML_楽譜があれば楽譜2つのSVGと違いと判定が入る(annotator_server, tmp_path):
    import importlib.util
    if not (importlib.util.find_spec('music21') and importlib.util.find_spec('verovio')):
        pytest.skip('music21 と verovio が必要')   # importorskip で先に読み込むと verovio のフォントが読めなくなる
    make_project(annotator_server.root, 's')
    st, raw = annotator_server.request('POST', '/api/projects/s/score?name=t.xml', VIEW_SCORE.encode('utf-8'))
    assert st == 200, raw
    notes = [dict(id='m0', on=0.1, off=0.5, pitch=60, vel=60)]   # E4 が抜けている
    dst = str(tmp_path / 's_view.html')
    st, r = annotator_server.json('POST', '/api/projects/s/export_view', dict(
        notes=notes, pedal=[], path=dst, judgments={'x': dict(status='performance')}))
    assert st == 200, r
    html = open(dst, encoding='utf-8').read()
    _no_external(html)
    emb = _view_embed(html)
    assert '<svg' in emb['original_svg'] and '<svg' in emb['performance_svg']
    assert [d['kind'] for d in emb['diffs']] == ['missing'] and emb['measures']
    assert any(k == '楽譜との違い' for k, _ in emb['info'])


def test_元からあるファイルは上書きできない_このアプリが書き出したものだけ上書きできる(annotator_server, tmp_path):
    """例: PEDB の Disklavier の MIDI(録音と同時に記録した <録音の名前>.mid)は、overwrite を付けても書き換えない"""
    import urllib.parse
    make_project(annotator_server.root, 'g')
    orig = tmp_path / 'rec.mid'
    orig.write_bytes(b'disklavier')
    for overwrite in (False, True):
        st, r = annotator_server.json('POST', '/api/projects/g/export', dict(notes=_notes(), path=str(orig), overwrite=overwrite))
        assert st == 409 and r['overwritable'] is False and r['suggestion'].endswith('rec-2.mid')
    assert orig.read_bytes() == b'disklavier'
    other = tmp_path / 'other.wav'
    other.write_bytes(b'x')
    url = '/api/projects/g/export_mix?' + urllib.parse.urlencode(dict(path=str(other), overwrite=1))
    st, raw = annotator_server.request('POST', url, _mix_wav_bytes())
    assert st == 409 and json.loads(raw)['overwritable'] is False and other.read_bytes() == b'x'
    # このアプリが書き出したファイル(別のプロジェクトの記録でもよい)は、確かめた上で上書きできる
    dst = str(tmp_path / 'mine.mid')
    assert annotator_server.json('POST', '/api/projects/g/export', dict(notes=_notes(), path=dst))[0] == 200
    make_project(annotator_server.root, 'h')
    st, r = annotator_server.json('POST', '/api/projects/h/export', dict(notes=_notes(), path=dst))
    assert st == 409 and r['overwritable'] is True
    assert annotator_server.json('POST', '/api/projects/h/export', dict(notes=_notes(), path=dst, overwrite=True))[0] == 200


def test_照合で音符の対応と1段の楽譜が返る(annotator_server):
    """楽譜の音符と演奏の音の対応(links)と、改行なしの1段の楽譜(音符に n-<音符ID> の id が付く)(T20)"""
    import importlib.util
    if not (importlib.util.find_spec('music21') and importlib.util.find_spec('verovio')):
        pytest.skip('music21 と verovio が必要')
    make_project(annotator_server.root, 'k')
    st, raw = annotator_server.request('POST', '/api/projects/k/score?name=t.xml', VIEW_SCORE.encode('utf-8'))
    assert st == 200, raw
    notes = [dict(id='m0', on=0.1, off=0.5, pitch=60, vel=60), dict(id='m1', on=0.6, off=1.0, pitch=64, vel=60)]
    st, r = annotator_server.json('POST', '/api/projects/k/compare', dict(notes=notes))
    assert st == 200, r
    assert sorted((l['s'], l['n']) for l in r['links']) == [('P1-1-1', 'm0'), ('P1-1-2', 'm1')]
    svg = r['strip_svg']
    assert svg.count('<svg') >= 1 and 'id="n-P1-1-1"' in svg and 'id="n-P1-1-2"' in svg
    assert 'id="n-P1-1-1"' in r['original_svg']   # ページの楽譜でも音符を探せる


def test_割れた音は前の音とつなぐ提案になる(annotator_server):
    """割れた音の提案(T22、T25・T26 で見直し): 前の音とつなぐか、前半なら消す。信頼度は発音の出力の山の段"""
    import importlib.util
    if not (importlib.util.find_spec('music21') and importlib.util.find_spec('verovio')):
        pytest.skip('music21 と verovio が必要')
    make_project(annotator_server.root, 'mg')
    st, raw = annotator_server.request('POST', '/api/projects/mg/score?name=t.xml', VIEW_SCORE.encode('utf-8'))
    assert st == 200, raw
    notes = [dict(id='m0', on=0.1, off=0.3, pitch=60, vel=60), dict(id='m1', on=0.31, off=0.5, pitch=60, vel=40),
             dict(id='m2', on=0.6, off=1.0, pitch=64, vel=60)]
    st, r = annotator_server.json('POST', '/api/projects/mg/compare', dict(notes=notes))
    assert st == 200, r
    ex = [d for d in r['diffs'] if d['kind'] == 'extra']
    assert len(ex) == 1 and ex[0]['note_id'] in ('m0', 'm1')
    # 後ろの音とつなぐ提案はしない(発音を余分な音の早い時刻に変えてしまう。T25)。前半が余分なら消す、後半なら前の音とつなぐ
    sg = ex[0]['suggestion']
    if ex[0]['note_id'] == 'm0':
        assert sg == dict(action='delete', label='この音を消す')
    else:
        assert sg == dict(action='merge', label='前の音とつなぐ', into='m0')
    # 偽の出力は 0 なので発音の出力の山は 0.7 未満: 消すのが正しかった割合の最も高い段(T26)
    assert ex[0]['confidence'] == 0.983


# ---- T23: 録音を送る前の確認、楽譜の差し替えと判定の履歴
def test_録音を送る前に同じ録音と同じ名前を確かめる(annotator_server, tmp_path, no_transcribe):
    import os
    a = _wav_bytes(tmp_path / 'a.wav', freq=440)
    st, r = annotator_server.json('GET', '/api/upload_check?name=a.wav&size=%d' % len(a))
    assert st == 200 and r == dict(same=[], clash=None)
    st, r1 = annotator_server.request('POST', '/api/upload?name=a.wav', a)
    name = json.loads(r1)['name']
    st, r = annotator_server.json('GET', '/api/upload_check?name=a.wav&size=%d' % len(a))
    assert r['same'] == [name] and r['clash'] is None   # 送れば開き直すだけ
    st, r = annotator_server.json('GET', '/api/upload_check?name=a.wav&size=%d' % (len(a) + 1))
    assert r['same'] == [] and r['clash'] == name       # 同じ名前の別の録音は -2 などで作られる
    assert os.path.exists(os.path.join(annotator_server.root, name, 'audio.wav'))


def test_楽譜を差し替えると前の判定が履歴に移る(annotator_server):
    import importlib.util
    import os
    if not importlib.util.find_spec('music21'):
        pytest.skip('music21 が必要')
    d = make_project(annotator_server.root, 'jh')
    url = '/api/projects/jh/score?name=%s'
    st, raw = annotator_server.request('POST', url % 'a.xml', VIEW_SCORE.encode('utf-8'))
    assert st == 200 and 'judgments_history' not in json.loads(raw)
    judg = {'k1': dict(status='performance')}
    st, r = annotator_server.json('POST', '/api/projects/jh/save', dict(
        notes=[], pedal=[], judgments=judg, base_mtime=None, overwrite=True))
    assert st == 200
    # 同じ楽譜の指定し直しでは履歴に移さない
    st, raw = annotator_server.request('POST', url % 'a.xml', VIEW_SCORE.encode('utf-8'))
    assert st == 200 and 'judgments_history' not in json.loads(raw)
    new = VIEW_SCORE.replace('<octave>4</octave></pitch><duration>2', '<octave>5</octave></pitch><duration>2', 1).encode('utf-8')
    st, raw = annotator_server.request('POST', url % 'b.xml', new)
    assert st == 409 and '履歴' in json.loads(raw)['error']
    st, raw = annotator_server.request('POST', (url % 'b.xml') + '&overwrite=1', new)
    r = json.loads(raw)
    assert st == 200 and r['saved_mtime']
    assert [(h['score_name'], h['judgments']) for h in r['judgments_history']] == [('a.xml', judg)]
    assert r['judgments_history'][0]['replaced_at']
    pj = json.load(open(os.path.join(d, 'project.json'), encoding='utf-8'))
    assert pj['judgments'] == {} and pj['judgments_history'] == r['judgments_history']
    assert os.path.exists(os.path.join(d, 'project.json.bak'))


def test_余分な音で発音の出力の山が高ければ提案しない_抜けの信頼度は手がかりの段(annotator_server):
    """T26: peak ≥ 0.9 の余分な音は本物の可能性が高い(93%)ので提案なし。抜けの信頼度は e の段(手がかりなしは 0.30)"""
    import os
    import importlib.util
    if not (importlib.util.find_spec('music21') and importlib.util.find_spec('verovio')):
        pytest.skip('music21 と verovio が必要')
    d = make_project(annotator_server.root, 'pk')
    z = dict(np.load(os.path.join(d, 'model.npz')))
    z['reg_onset_output'] = z['reg_onset_output'].copy()
    z['reg_onset_output'][60, 67 - 21] = 0.95   # G4 の 0.6 秒に、はっきりした発音(偽の出力は 1 秒)
    np.savez_compressed(os.path.join(d, 'model.npz'), **z)
    st, raw = annotator_server.request('POST', '/api/projects/pk/score?name=t.xml', VIEW_SCORE.encode('utf-8'))
    assert st == 200, raw
    notes = [dict(id='m0', on=0.1, off=0.5, pitch=60, vel=60), dict(id='m1', on=0.6, off=0.9, pitch=67, vel=60)]
    st, r = annotator_server.json('POST', '/api/projects/pk/compare', dict(notes=notes))
    assert st == 200, r
    ex = [x for x in r['diffs'] if x['kind'] == 'extra' and x['note_id'] == 'm1']
    assert len(ex) == 1 and ex[0]['suggestion'] is None and ex[0]['confidence'] is None
    miss = [x for x in r['diffs'] if x['kind'] == 'missing']
    assert miss and all(x['confidence'] == 0.30 for x in miss)   # 偽の出力に E4 の手がかりはない


CHORD_SCORE = """<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="3.1">
  <part-list><score-part id="P1"><part-name>Piano</part-name></score-part></part-list>
  <part id="P1">
    <measure number="1">
      <attributes><divisions>1</divisions><time><beats>4</beats><beat-type>4</beat-type></time></attributes>
      <note><pitch><step>C</step><octave>4</octave></pitch><duration>2</duration><type>half</type></note>
      <note><chord/><pitch><step>E</step><octave>4</octave></pitch><duration>2</duration><type>half</type></note>
      <note><chord/><pitch><step>G</step><octave>4</octave></pitch><duration>2</duration><type>half</type></note>
      <note><pitch><step>C</step><octave>5</octave></pitch><duration>2</duration><type>half</type></note>
    </measure>
  </part>
</score-partwise>
"""


def test_抜けの理由に和音の内声_手がかりがなければ演奏どおりを勧める(annotator_server):
    """T28: 和音の内声(E4)が抜けたとき、理由に内声と出し、録音の手がかりがない(偽の出力は 0)ので「演奏どおり」を勧める"""
    import importlib.util
    if not (importlib.util.find_spec('music21') and importlib.util.find_spec('verovio')):
        pytest.skip('music21 と verovio が必要')
    make_project(annotator_server.root, 'ch')
    st, raw = annotator_server.request('POST', '/api/projects/ch/score?name=t.xml', CHORD_SCORE.encode('utf-8'))
    assert st == 200, raw
    notes = [dict(id='a', on=0.1, off=0.5, pitch=60, vel=60), dict(id='b', on=0.1, off=0.5, pitch=67, vel=60),
             dict(id='c', on=0.6, off=0.9, pitch=72, vel=60)]
    st, r = annotator_server.json('POST', '/api/projects/ch/compare', dict(notes=notes))
    assert st == 200, r
    miss = [x for x in r['diffs'] if x['kind'] == 'missing']
    assert len(miss) == 1 and miss[0]['desc'].startswith('E4'), miss
    m = miss[0]
    assert m['context'] == dict(inner=True, sounding=False) and '和音の内声' in m['reason']
    assert m['recommend'] == 'performance' and m['suggestion']['action'] == 'add' and m['confidence'] == 0.30
