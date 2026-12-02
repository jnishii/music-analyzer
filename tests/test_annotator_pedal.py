"""採譜 GUI のペダルの編集(T11)の検査: 保存した MIDI のペダル、ペダルの再調整(refine.refine_pedal と API)"""
import json
import os

import numpy as np
import pytest

from music_io import midi
from piano_transcribe import refine
from test_annotator_server import annotator_server, make_project  # noqa: F401  (fixture と補助を使う)

FPS = refine.FPS


def pedal_output(spans, seconds=3.0):
    """合成のペダルの出力: spans の区間で 1、ほかで 0(フレームの境目で切り替わる)"""
    y = np.zeros((int(seconds * FPS), 1), np.float32)
    for a, b in spans:
        y[int(round(a * FPS)):int(round(b * FPS))] = 1
    return {refine.PEDAL_KEY: y}


def add_pedal_output(d, spans, seconds=1.0):
    """make_project のプロジェクトの model.npz に、ペダルのフレームごとの出力を足す"""
    p = os.path.join(d, 'model.npz')
    z = dict(np.load(p))
    z[refine.PEDAL_KEY] = pedal_output(spans, seconds)[refine.PEDAL_KEY].astype(np.float16)
    np.savez_compressed(p, **z)


def test_編集したペダルが保存した_MIDI_に入る(annotator_server):
    make_project(annotator_server.root, 'demo')
    status, body = annotator_server.json('GET', '/api/projects/demo')
    assert status == 200 and body['model_pedal'] == []
    pedal = [[0.05, 0.4], [0.5, 0.95]]  # 画面で足した・直した区間
    notes = [dict(id='m0', on=0.1, off=0.8, pitch=69, vel=64, src='model')]
    status, r = annotator_server.json('POST', '/api/projects/demo/save',
                                   dict(notes=notes, candidates=[], deleted=[], pedal=pedal, judgments={}, diffs=[],
                                        base_mtime=None))
    assert status == 200
    got = midi.read_midi_pedal(os.path.join(annotator_server.root, 'demo', 'demo.mid'))
    np.testing.assert_allclose(got, pedal, atol=2e-3)  # MIDI の刻み(1/960 秒)の丸め
    # project.json の pedal も同じで、開き直すとそれが使われる(画面は saved.pedal を読む)
    saved = json.load(open(os.path.join(annotator_server.root, 'demo', 'project.json'), encoding='utf-8'))
    assert saved['pedal'] == pedal
    status, body = annotator_server.json('GET', '/api/projects/demo')
    assert body['saved']['pedal'] == pedal


def test_ペダルを再調整_変わり目に合わせる():
    out = pedal_output([(0.50, 1.20), (1.60, 2.40)])
    res = refine.refine_pedal(out, [[0.58, 1.10], [1.50, 2.52]])
    # 出力は 0.49〜0.50 秒のフレームの間で 0 -> 1 に変わるので、横切る時刻は 0.495 秒
    assert res[0]['on'] == pytest.approx(0.495, abs=1e-6) and res[0]['off'] == pytest.approx(1.195, abs=1e-6)
    assert res[1]['on'] == pytest.approx(1.595, abs=1e-6) and res[1]['off'] == pytest.approx(2.395, abs=1e-6)
    assert all(r['on_found'] and r['off_found'] for r in res)


def test_ペダルを再調整_150ms_の外の変わり目には合わせない():
    out = pedal_output([(0.50, 1.20)])
    res = refine.refine_pedal(out, [[0.70, 1.00]])  # 変わり目は 0.495(-205ms)と 1.195(+195ms)
    assert res == [dict(on=0.70, off=1.00, on_found=False, off_found=False)]
    # 片端だけ範囲内なら、その端だけ合わせる
    res = refine.refine_pedal(out, [[0.60, 1.00]])
    assert res[0]['on'] == pytest.approx(0.495) and res[0]['on_found']
    assert res[0]['off'] == 1.00 and not res[0]['off_found']


def test_ペダルを再調整_向きの違う変わり目には合わせない():
    out = pedal_output([(0.50, 1.20)])
    # 踏む端の近く(1.15)には離す変わり目(1.195)しかない
    res = refine.refine_pedal(out, [[1.15, 1.40]])
    assert not res[0]['on_found'] and res[0]['on'] == 1.15


def test_ペダルの再調整の_API(annotator_server):
    d = make_project(annotator_server.root, 'demo')
    status, body = annotator_server.json('GET', '/api/projects/demo/refine_pedal')
    assert status == 200 and body == {'available': False}  # ペダルの出力がない model.npz
    status, body = annotator_server.json('POST', '/api/projects/demo/refine_pedal', dict(spans=[[0.1, 0.5]]))
    assert status == 400

    make_project(annotator_server.root, 'withpedal')
    add_pedal_output(os.path.join(annotator_server.root, 'withpedal'), [(0.2, 0.7)])
    status, body = annotator_server.json('GET', '/api/projects/withpedal/refine_pedal')
    assert body == {'available': True}
    status, body = annotator_server.json('POST', '/api/projects/withpedal/refine_pedal', dict(spans=[[0.25, 0.6]]))
    assert status == 200
    assert body[0]['on'] == pytest.approx(0.195) and body[0]['off'] == pytest.approx(0.695)
