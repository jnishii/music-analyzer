"""発音時刻の候補の手法の評価(scripts/transcribe/eval_onset_methods.py、piano_transcribe/onset_eval.py)の検査

検査の中で2つのプロジェクト(録音が別)の project.json を作り、期待どおりの集計が出るかを確かめる
"""
import csv
import importlib.util
import json
import os

import pytest

from piano_transcribe import onset_eval

SCRIPT = os.path.join(os.path.dirname(__file__), '..', 'scripts', 'transcribe', 'eval_onset_methods.py')


@pytest.fixture(scope='module')
def ev():
    spec = importlib.util.spec_from_file_location('eval_onset_methods', SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _rec(after, vel, pf, bf, kp=None, **kw):
    r = dict(before=after, after=after,
             candidates=dict(model=after + 0.004, kong_peak=kp, partial_flux=pf, broadband_flux=bf),
             unclear=False, how='ok', checked_at='x', pitch=60, vel=vel)
    r.update(kw)
    return r


def _project(root, name, sha1, checks):
    d = os.path.join(root, name)
    os.makedirs(d)
    json.dump(dict(notes=[], onset_checks=checks), open(os.path.join(d, 'project.json'), 'w'))
    json.dump(dict(path=f'/rec/{name}.wav', sha1=sha1), open(os.path.join(d, 'source.json'), 'w'))
    return d


@pytest.fixture
def projects(tmp_path):
    root = tmp_path / 'projects'
    root.mkdir()
    # 録音 A: partial_flux は人の時刻より 2ms 早い(ばらつき ±1ms)、broadband_flux は 10ms 早い(ばらつき ±5ms)
    a = {f'm{i}': _rec(1.0 + i, 30 if i < 2 else 100,
                       1.0 + i - 0.002 + (0.001 if i % 2 else -0.001),
                       1.0 + i - 0.010 + (0.005 if i % 2 else -0.005)) for i in range(4)}
    a['m9'] = _rec(9.0, 60, 8.0, 8.0, unclear=True)  # 判定できない: 除く
    a['m8'] = _rec(8.0, 60, 7.0, 7.0, moved_after_check=True, checked_after=7.5)  # 確認の後に動いた: 除く
    # 録音 B: partial_flux は候補なしが 1 音、broadband_flux は 20ms 遅い
    b = {'m0': _rec(2.0, 60, 2.0, 2.020, kp=2.001), 'm1': _rec(3.0, 60, None, 3.020, kp=3.001)}
    _project(str(root), 'A', 'sha-a', a)
    _project(str(root), 'B', 'sha-b', b)
    (root / 'empty').mkdir()  # project.json のないフォルダは無視する
    return root


def _row(rows, scope, group, method):
    return next(r for r in rows if r['scope'] == scope and r['group'] == group and r['method'] == method)


def test_録音ごと_全体_ベロシティ別の集計(ev, projects):
    rows, recs = ev.evaluate(ev.project_dirs(str(projects), []))
    assert set(recs) == {'sha-a', 'sha-b'}
    assert recs['sha-a']['unclear'] == 1 and recs['sha-a']['moved'] == 1 and len(recs['sha-a']['records']) == 4
    pa = _row(rows, '録音', 'A.wav(A)', 'partial_flux')
    assert pa['n'] == 4 and pa['missing'] == 0
    assert pa['bias_ms'] == pytest.approx(-2.0) and pa['early'] == 1.0
    assert pa['abs_median_ms'] == pytest.approx(2.0) and pa['within'] == 1.0
    assert pa['resid_median_ms'] == pytest.approx(1.0)
    ba = _row(rows, '録音', 'A.wav(A)', 'broadband_flux')
    assert ba['bias_ms'] == pytest.approx(-10.0) and ba['resid_median_ms'] == pytest.approx(5.0)
    assert ba['abs_p90_ms'] == pytest.approx(15.0) and ba['within'] == 0.5 and ba['resid_within'] == 1.0
    pb = _row(rows, '録音', 'B.wav(B)', 'partial_flux')
    assert pb['n'] == 2 and pb['n_cand'] == 1 and pb['missing'] == 0.5 and pb['bias_ms'] == pytest.approx(0.0)
    bb = _row(rows, '録音', 'B.wav(B)', 'broadband_flux')
    assert bb['bias_ms'] == pytest.approx(20.0) and bb['early'] == 0.0 and bb['within'] == 0.0
    ka = _row(rows, '録音', 'A.wav(A)', 'kong_peak')
    assert ka['n'] == 4 and ka['missing'] == 1.0 and ka['bias_ms'] is None
    # 全体: 6 音(判定できない・動いた音を除く)
    pall = _row(rows, '全体', '全体', 'partial_flux')
    assert pall['n'] == 6 and pall['n_cand'] == 5 and pall['missing'] == pytest.approx(1 / 6)
    assert _row(rows, '全体', '全体', 'model')['bias_ms'] == pytest.approx(4.0)
    # ベロシティの段階: 弱 2 音(A の m0, m1)・中 2 音(B)・強 2 音(A の m2, m3)
    groups = [r['group'] for r in rows if r['scope'] == 'ベロシティ' and r['method'] == 'model']
    assert groups == ['弱(<48)', '中(48〜79)', '強(≥80)']
    assert _row(rows, 'ベロシティ', '弱(<48)', 'partial_flux')['n'] == 2
    assert _row(rows, 'ベロシティ', '中(48〜79)', 'broadband_flux')['bias_ms'] == pytest.approx(20.0)


def test_指定したプロジェクトだけと_CSV(ev, projects, tmp_path, capsys):
    out = tmp_path / 'r.csv'
    rows = ev.main(['--projects', str(projects), 'B', '--out', str(out)])
    assert {r['group'] for r in rows if r['scope'] == '録音'} == {'B.wav(B)'}
    text = capsys.readouterr().out
    assert 'partial_flux' in text and '候補なし' in text
    got = list(csv.DictReader(open(out, encoding='utf-8')))
    assert len(got) == len(rows) and got[0]['scope'] == '全体'


def test_同じ録音の2つのプロジェクトはまとめる(ev, tmp_path):
    _project(str(tmp_path), 'P1', 'same', {'m0': _rec(1.0, 60, 1.001, 1.0)})
    _project(str(tmp_path), 'P2', 'same', {'m0': _rec(2.0, 60, 2.003, 2.0)})
    rows, recs = ev.evaluate(ev.project_dirs(str(tmp_path), []))
    assert list(recs) == ['same'] and len(recs['same']['records']) == 2
    assert _row(rows, '全体', '全体', 'partial_flux')['bias_ms'] == pytest.approx(2.0)


def test_normalize_checks_は古い配列の形も受ける():
    notes = [dict(id='a', on=1.0, off=2.0, pitch=60, vel=70)]
    res = onset_eval.normalize_checks([dict(id='a', before=1.0, after=1.0), dict(id='b', after=3.0)], notes, 'h')
    assert set(res) == {'a'} and res['a']['audio_sha1'] == 'h' and 'id' not in res['a']
