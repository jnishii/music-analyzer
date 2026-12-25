"""採譜し直す(T08)の検査: 修正の引き継ぎ(annotator/retranscribe.py)と、サーバーの API

採譜モデル(torch、重み)は使わない。モデルを走らせ直す場合は偽の Transcriber を Store に差し込む。
"""
import http.client
import json
import os
import time
import wave
from http.server import ThreadingHTTPServer

import numpy as np
import pytest

from piano_transcribe.annotator import edits, retranscribe, server
from serve_util import serve_in_thread  # noqa: E402

pytest.importorskip('piano_transcription_inference.utilities')   # 見落としの候補の取り出しに使う


# ---- 修正の引き継ぎ(純粋な関数)

def _row(on, p, off=None, v=64):
    return [on, on + 0.5 if off is None else off, p, v]


OLD = dict(notes=np.array([_row(1.0, 60), _row(2.0, 62), _row(3.0, 64), _row(4.0, 65)], float),
           cand=np.array([_row(5.0, 67), _row(6.0, 69)], float), pedal=np.array([[0.5, 1.5]]))
# 新しい結果: 行の並びが変わり、却下した候補・受け入れた候補がモデルの音に、人が足した音が候補になった
NEW = dict(notes=np.array([_row(0.5, 59), _row(1.001, 60), _row(2.003, 62), _row(3.01, 64), _row(4.0, 65),
                           _row(5.0, 67), _row(6.01, 69)], float),
           cand=np.array([_row(7.02, 70), _row(8.0, 72)], float), pedal=np.array([[0.5, 1.6]]))


def _model(i, row, pre='m', src='model'):
    return retranscribe.model_note(row, i, pre, src)


def _saved():
    m = [_model(i, r) for i, r in enumerate(OLD['notes'])]
    moved = dict(m[1], on=2.02, off=2.52, edited=True)                 # 修正したモデルの音
    accepted = dict(_model(0, OLD['cand'][0], 'c', 'cand'), edited=True)  # 受け入れた候補(c1 は却下)
    user = dict(id='u1', on=7.0, off=7.3, pitch=70, vel=50, src='user', edited=True)
    return dict(notes=[m[0], moved, m[3], accepted, user], candidates=[],
                deleted=[dict(id='m2', on=3.0, off=3.5, pitch=64, vel=64)],
                pedal=[[0.5, 1.5]],
                judgments={'extra:m1': dict(status='performance', kind='extra'),
                           'extra:m3': dict(status='performance', kind='extra'),
                           'missing:P1-1-1': dict(status='unknown', kind='missing')},
                diffs=[{'key': 'extra:m1'}], other='残る')


def test_修正を残すと人の音は残りモデルのままの音は入れ替わる():
    proj, count = retranscribe.merge(_saved(), OLD, NEW)
    by_id = {n['id']: n for n in proj['notes']}
    assert len(by_id) == len(proj['notes'])   # id がぶつからない
    # 修正したモデルの音(前の m1)は、人の版のまま新しい行(m2: 2.003 の 62)の id になる
    assert by_id['m2']['on'] == 2.02 and by_id['m2']['prev_id'] == 'm1' and by_id['m2']['edited']
    # モデルのままだった音は新しい結果の値になる
    assert by_id['m1']['on'] == pytest.approx(1.001) and not by_id['m1'].get('edited')
    assert by_id['m4']['on'] == 4.0 and by_id['m0']['pitch'] == 59
    # 削除した音(前の m2 = 64)は、新しい結果の近い音(m3)も削除
    assert 'm3' not in by_id
    assert [d['id'] for d in proj['deleted'] if not d.get('rejected_candidate')] == ['m3']
    # 受け入れた候補が新しい結果と同じになったので、ただのモデルの音(m5)
    assert by_id['m5']['src'] == 'model' and not by_id['m5'].get('edited')
    # 却下した候補(69)は、モデルの音になっていても削除
    assert 'm6' not in by_id and any(d['id'] == 'm6' and d['rejected_candidate'] for d in proj['deleted'])
    # 人が足した音が新しい候補と重なれば、受け入れた候補(c0)として残り、候補の一覧からは除く
    assert by_id['c0']['on'] == 7.0 and by_id['c0']['src'] == 'cand' and by_id['c0']['prev_id'] == 'u1'
    assert [c['id'] for c in proj['candidates']] == ['c1']
    # 判定の付け直し(extra: は新しい id へ、楽譜の音の id のものはそのまま)。diffs は捨て、ほかの項目は残す
    assert set(proj['judgments']) == {'extra:m2', 'extra:m4', 'missing:P1-1-1'}
    assert 'diffs' not in proj and proj['other'] == '残る'
    # ペダルは変えていないので、新しい結果になる
    assert proj['pedal'] == [[0.5, 1.6]]
    assert count['kept'] == 3 and count['deleted_carried'] == 1 and count['rejected_carried'] == 1
    # 引き継いだ結果を新しい結果と比べた件数(edits.py)が、意味どおり
    c = edits.count_edits(proj['notes'], proj['candidates'], NEW['notes'], NEW['cand'])
    assert c['moved'] == 1 and c['deleted'] == 2 and c['accepted_candidates'] == 1 and c['added'] == 0


def test_元の音が新しい結果にないとき():
    saved = _saved()
    new = dict(notes=np.array([_row(1.0, 60)], float), cand=np.zeros((0, 4)), pedal=np.zeros((0, 2)))
    saved['pedal'] = [[0.2, 0.9]]          # 人が変えたペダルは残す
    saved['onset_checks'] = {'m0': {'after': 1.0}}   # 確認した音は、モデルのままでも残す音
    proj, count = retranscribe.merge(saved, OLD, new)
    ids = [n['id'] for n in proj['notes']]
    assert len(set(ids)) == len(ids)
    # m・c の音は u<番号> に付け直す(u1 と重ならない)。人が足した u1 はそのまま
    assert sorted(i for i in ids if i.startswith('u')) == ['u1', 'u2', 'u3']
    assert 'm0' in ids and proj['onset_checks'] == {'m0': {'after': 1.0}}
    assert proj['deleted'] == [] and count['deleted_dropped'] == 1
    assert proj['pedal'] == [[0.2, 0.9]]
    assert 'extra:m3' not in proj['judgments'] and count['judgments_dropped'] == 1


def test_修正の件数():
    s = retranscribe.summarize(_saved(), OLD)
    assert s['has_edits'] and (s['modified'], s['accepted'], s['user'], s['deleted'], s['rejected']) == (1, 1, 1, 1, 1)
    plain = dict(notes=[_model(i, r) for i, r in enumerate(OLD['notes'])],
                 candidates=[_model(i, r, 'c', 'cand') for i, r in enumerate(OLD['cand'])], deleted=[], pedal=[[0.5, 1.5]])
    assert not retranscribe.summarize(plain, OLD)['has_edits']
    assert not retranscribe.summarize(None, OLD)['has_edits']


# ---- サーバー

def _output(frames, notes):
    """events_from_output で notes([発音フレーム, 離鍵フレーム, 音高, 発音の山の高さ])が取り出せる出力"""
    out = {k: np.zeros((frames, 88), np.float32) for k in
           ('frame_output', 'reg_onset_output', 'reg_offset_output', 'velocity_output')}
    for f0, f1, p, a in notes:
        k = p - 21
        out['reg_onset_output'][f0 - 1:f0 + 2, k] = [a * 0.3, a, a * 0.3]
        out['frame_output'][f0:f1, k] = 0.8
        out['reg_offset_output'][f1 - 1:f1 + 2, k] = [0.2, 0.6, 0.2]
        out['velocity_output'][f0:f1, k] = 0.5
    return out


SPEC = [(10, 40, 60, 0.25), (60, 90, 60, 0.9), (20, 50, 64, 0.9)]   # しきい値 0.3 で 2 音、0.2 で 3 音


def make_project(root, name='demo', seconds=1.0, sr=16000):
    d = os.path.join(root, name)
    os.makedirs(d, exist_ok=True)
    t = np.arange(int(sr * seconds)) / sr
    with wave.open(os.path.join(d, 'audio.wav'), 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((0.3 * np.sin(2 * np.pi * 440 * t) * 32767).astype('<i2').tobytes())
    from piano_transcribe import kong
    out = _output(int(seconds * 100), SPEC)
    notes, _ = kong.events_from_output(out)
    np.savez_compressed(os.path.join(d, 'model.npz'), notes=notes, pedal=np.zeros((0, 2)), cand=np.zeros((0, 4)),
                        duration=seconds, **{k: v.astype(np.float16) for k, v in out.items()})
    return d


class FakeTranscriber:
    """採譜モデルの代わり。決まった音符と、それに合うフレームごとの出力を返す"""
    device = 'mps'

    def __init__(self, notes):
        self.notes = np.array(notes, float)
        self.calls = 0

    def to(self, device):
        self.device = device
        return self

    def transcribe(self, x, sr, keep_output=False):
        self.calls += 1
        out = _output(100, [(int(r[0] * 100), int(r[1] * 100), int(r[2]), 0.9) for r in self.notes])
        return self.notes, np.zeros((0, 2)), out


class Client:
    def __init__(self, port):
        self.port = port

    def json(self, method, path, obj=None):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)
        try:
            c.request(method, path, body=None if obj is None else json.dumps(obj).encode())
            r = c.getresponse()
            return r.status, json.loads(r.read())
        finally:
            c.close()

    def wait(self, name):
        for _ in range(200):
            st = self.json('GET', f'/api/projects/{name}/status')[1]
            if st['state'] in ('ready', 'error'):
                return st
            time.sleep(0.05)
        raise TimeoutError


@pytest.fixture
def app(tmp_path):
    store = server.Store(str(tmp_path))
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), server.make_handler(store))
    serve_in_thread(httpd)
    yield store, Client(httpd.server_address[1])
    httpd.shutdown()
    httpd.server_close()


def test_しきい値だけ変えると出力から決め直す(app):
    store, cl = app
    make_project(store.root)
    store.update_meta('demo', 'transcription', dict(device='mps:0', model_threshold=0.3, cand_threshold=0.1))
    st, info = cl.json('GET', '/api/projects/demo/retranscribe')
    assert st == 200 and info['device'] == 'mps' and info['onset_threshold'] == 0.3 and not info['edits']['has_edits']
    assert len(cl.json('GET', '/api/projects/demo')[1]['model_notes']) == 2
    st, res = cl.json('POST', '/api/projects/demo/retranscribe', dict(onset_threshold=0.2, cand_threshold=0.1))
    assert st == 200 and res['reuse_output']
    assert cl.wait('demo')['state'] == 'ready'
    assert store.transcriber is None   # 採譜モデルは使っていない
    d = cl.json('GET', '/api/projects/demo')[1]
    assert len(d['model_notes']) == 3
    assert os.path.exists(store.path('demo', 'model.npz.bak'))
    assert not os.path.exists(store.path('demo', 'project.json'))   # 保存がなければ作らない
    meta = store.read_meta('demo')
    assert meta['transcription']['model_threshold'] == 0.2 and meta['transcription']['reused_output']
    assert meta['transcription']['device'] == 'mps:0'
    assert meta['transcription_history'] == [dict(device='mps:0', model_threshold=0.3, cand_threshold=0.1)]


def test_修正を残して採譜し直す(app, monkeypatch):
    from piano_transcribe import kong
    monkeypatch.setattr(kong, 'available_devices', lambda: ['cpu', 'mps'])
    store, cl = app
    make_project(store.root)
    store.update_meta('demo', 'transcription', dict(device='mps:0'))
    d = cl.json('GET', '/api/projects/demo')[1]
    m0, m1 = d['model_notes']            # m0: 64 @0.2、m1: 60 @0.6(発音順)
    notes = [dict(m0, on=m0['on'] + 0.03, edited=True), m1,
             dict(id='u1', on=0.8, off=0.9, pitch=72, vel=40, src='user', edited=True)]
    st, r = cl.json('POST', '/api/projects/demo/save', dict(notes=notes, candidates=[], deleted=[], pedal=[],
                                                              judgments={}, base_mtime=None))
    assert st == 200
    st, info = cl.json('GET', '/api/projects/demo/retranscribe')
    assert info['edits']['modified'] == 1 and info['edits']['user'] == 1
    # 新しい結果: 64 @0.21、60 @0.61、67 @0.4(新しい音)
    store.transcriber = FakeTranscriber([_row(0.21, 64, 0.5), _row(0.4, 67, 0.7), _row(0.61, 60, 0.9)])
    # 古い base_mtime なら 409
    st, _ = cl.json('POST', '/api/projects/demo/retranscribe', dict(device='cpu', keep=True, base_mtime=1.0))
    assert st == 409
    st, res = cl.json('POST', '/api/projects/demo/retranscribe',
                      dict(device='cpu', keep=True, base_mtime=r['saved_mtime']))
    assert st == 200 and not res['reuse_output']
    assert cl.wait('demo')['state'] == 'ready'
    assert store.transcriber.calls == 1 and store.transcriber.device == 'cpu'
    d = cl.json('GET', '/api/projects/demo')[1]
    saved = {n['id']: n for n in d['saved']['notes']}
    # 修正した 64 は人の版のまま(新しい行 m0)、60 は新しい結果の値、67 は新しく入り、人が足した 72 はそのまま
    assert saved['m0']['on'] == pytest.approx(m0['on'] + 0.03) and saved['m0']['edited']
    assert saved['m2']['on'] == pytest.approx(0.61) and saved['m2']['pitch'] == 60
    assert saved['m1']['pitch'] == 67
    assert saved['u1']['pitch'] == 72
    assert len(saved) == 4
    for f in ('model.npz.bak', 'project.json.bak'):
        assert os.path.exists(store.path('demo', f))
    old = json.load(open(store.path('demo', 'project.json.bak'), encoding='utf-8'))
    assert {n['id'] for n in old['notes']} == {'m0', 'm1', 'u1'}
    meta = store.read_meta('demo')
    assert meta['transcription']['retranscribe']['keep'] and meta['transcription_history'] == [dict(device='mps:0')]
    assert meta['edits']['moved'] == 1 and meta['edits']['added'] == 1   # 新しい結果と比べて数え直す


def test_修正を捨てて採譜し直す(app, monkeypatch):
    from piano_transcribe import kong
    monkeypatch.setattr(kong, 'available_devices', lambda: ['cpu'])
    store, cl = app
    make_project(store.root)
    d = cl.json('GET', '/api/projects/demo')[1]
    st, r = cl.json('POST', '/api/projects/demo/save', dict(notes=d['model_notes'][:1], candidates=[], deleted=[],
                                                              pedal=[], judgments={'extra:m1': {}}, base_mtime=None))
    store.transcriber = FakeTranscriber([_row(0.4, 67, 0.7)])
    st, _ = cl.json('POST', '/api/projects/demo/retranscribe', dict(device='cpu', keep=False, base_mtime=r['saved_mtime']))
    assert st == 200 and cl.wait('demo')['state'] == 'ready'
    sv = cl.json('GET', '/api/projects/demo')[1]['saved']
    assert [n['pitch'] for n in sv['notes']] == [67] and sv['judgments'] == {} and sv['deleted'] == []
    assert os.path.exists(store.path('demo', 'project.json.bak'))


def test_しきい値の範囲(app):
    store, cl = app
    make_project(store.root)
    st, body = cl.json('POST', '/api/projects/demo/retranscribe', dict(onset_threshold=1.5))
    assert st == 400 and 'しきい値' in body['error']


# ---- 音符のもとを Transkun にする(T64)

class FakeMain:
    """Transkun の代わり"""
    def __init__(self, notes):
        self.notes, self.calls = np.array(notes, float), 0

    def transcribe(self, x, sr, progress=None):
        assert x.ndim == 2   # ステレオのまま渡す
        self.calls += 1
        progress(1, 1)
        return self.notes, np.array([[0.1, 0.5]])


def test_Kong_のプロジェクトを_Transkun_で採譜し直す(app):
    store, cl = app
    make_project(store.root)
    store.update_meta('demo', 'transcription', dict(device='mps:0', model_threshold=0.3))
    assert cl.json('GET', '/api/projects/demo')[1]['base'] == 'kong'
    info = cl.json('GET', '/api/projects/demo/retranscribe')[1]
    assert info['model'] == 'kong' and info['models'] == ['transkun', 'kong']
    store.main = FakeMain([_row(0.197, 64, 0.3), _row(0.597, 60, 0.7)])
    st, res = cl.json('POST', '/api/projects/demo/retranscribe', dict(model='transkun'))
    assert st == 200 and res['reuse_output'] and res['model'] == 'transkun'
    assert cl.wait('demo')['state'] == 'ready'
    assert store.transcriber is None and store.main.calls == 1   # Kong は保存してある出力を使う
    d = cl.json('GET', '/api/projects/demo')[1]
    assert d['base'] == 'transkun' and d['model_pedal'] == [[0.1, 0.5]]
    assert [n['on'] for n in d['model_notes']] == pytest.approx([0.197, 0.597])
    out = store.output('demo')
    assert float(out['time_shift']) == pytest.approx(0.003, abs=0.002)
    assert out['kong_notes'][0, 0] == pytest.approx(0.197, abs=0.002)   # Transkun の時刻に直してある
    # 候補(しきい値 0.25 の 60 @0.1)は残り、両方が検出した音は候補に出ない
    assert [c['pitch'] for c in d['candidates']] == [60]
    tr = store.read_meta('demo')['transcription']
    assert tr['model'] == 'transkun' and tr['model_threshold'] is None
    # 候補のしきい値だけを変えるときは、Transkun も走らせない
    st, res = cl.json('POST', '/api/projects/demo/retranscribe', dict(cand_threshold=0.28))
    assert st == 200 and cl.wait('demo')['state'] == 'ready' and store.main.calls == 1
    d = cl.json('GET', '/api/projects/demo')[1]
    assert d['candidates'] == [] and len(d['model_notes']) == 2 and d['base'] == 'transkun'
    # 再調整: Transkun の音は長さを残し、人が足した音は離鍵も決め直す
    ns = [dict(d['model_notes'][1], on=0.61, off=0.65), dict(id='u1', on=0.21, off=0.25, pitch=64, vel=40, src='user')]
    r = cl.json('POST', '/api/projects/demo/refine', dict(notes=ns, ids=[n['id'] for n in ns]))[1]
    assert r['m1']['off'] - r['m1']['on'] == pytest.approx(0.04) and r['m1']['on'] == pytest.approx(0.597, abs=0.003)
    assert r['u1']['off'] > 0.4
    assert cl.json('POST', '/api/projects/demo/retranscribe', dict(model='x'))[0] == 400
