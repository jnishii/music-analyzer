"""手法を走らせる中身(score_analysis/methods.py、T44)の検査

scripts/score/method_tsv.py を src に移したので、コマンドの出力が methods.run と同じこと、書き込みの規則(自動の出力は書き直す・
人が直したものは書かない・overwrite で .bak)、消す規則(人が直したものは確かめる・.bak)、手法の一覧、ha_direct の手法名の組み立て"""
import importlib.util
import os
import sys

import pytest

from score_analysis import harmony, methods
from test_harmony import ENDS, PIECE, _xml

HERE = os.path.dirname(__file__)


def _load(name):
    sys.path.insert(0, os.path.join(HERE, '..', 'scripts', 'score'))
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, '..', 'scripts', 'score', name + '.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def scores(tmp_path):
    for d in ('p1', 'p2', 'p3'):
        os.makedirs(tmp_path / d)
    a = _xml(str(tmp_path / 'p1' / 'piece.xml'), PIECE, ENDS)
    b = _xml(str(tmp_path / 'p2' / 'piece.xml'), PIECE, ENDS)   # 同じファイル名(PEDB の奏者ごとの楽譜): 1 つだけ書く
    c = _xml(str(tmp_path / 'p3' / 'other.xml'), PIECE[:12], (4, 8, 12))
    return [a, b, c]


def test_コマンドと同じ結果(tmp_path, scores, capsys):
    mt = _load('method_tsv')
    out1, out2 = str(tmp_path / 'o1'), str(tmp_path / 'o2')
    mt.main(['auto', *scores, '--out', out1])
    printed = capsys.readouterr().out
    assert printed.strip() == f'auto: 2 曲、書いた 2、人が直したので書かなかった 0 -> {os.path.join(out1, "auto")}'
    c = methods.run('auto', scores, out2, log=lambda m: None)
    assert (c['n'], c['written'], c['edited']) == (2, 2, 0)
    for stem in ('piece.harmony.tsv', 'other.harmony.tsv'):
        t1 = open(os.path.join(out1, 'auto', stem)).read()
        t2 = open(os.path.join(out2, 'auto', stem)).read()
        assert t1 == t2 and '# 手法: auto(' in t1
    # 句だけの手法: 推定しないものが頭に入る
    methods.run('lbdm', scores[:1], out2)
    assert methods.header(os.path.join(out2, 'lbdm', 'piece.harmony.tsv'))['推定しないもの'] == '調・和声, 終止'


def test_人が直したものは書かない_overwrite_で_bak(tmp_path, scores):
    out = str(tmp_path / 'o')
    methods.run('auto', scores[:1], out)
    p = methods.method_path('auto', scores[0], out)
    with open(p, 'a') as f:
        f.write('x\n')
    assert harmony.is_edited(p)
    msgs = []
    c = methods.run('auto', scores[:1], out, log=msgs.append)
    assert c['edited'] == 1 and c['edited_paths'] == [p] and '人が直したファイル' in msgs[0]
    assert open(p).read().endswith('x\n')
    methods.run('auto', scores[:1], out, overwrite=True)
    assert open(p + '.bak').read().endswith('x\n') and not harmony.is_edited(p)


def test_進み具合と止める(tmp_path, scores):
    seen = []
    c = methods.run('auto', scores, str(tmp_path / 'o'), progress=lambda k, n, x: seen.append((k, n)))
    assert seen == [(0, 2), (1, 2), (2, 2)] and c['written'] == 2
    c = methods.run('auto', scores, str(tmp_path / 'o2'), cancelled=lambda: True)
    assert c['stopped'] and c['written'] == 0


def test_消す(tmp_path, scores):
    out = str(tmp_path / 'o')
    methods.run('auto', scores, out)
    p, q = methods.method_path('auto', scores[0], out), methods.method_path('auto', scores[2], out)
    with open(p, 'a') as f:
        f.write('x\n')
    with pytest.raises(methods.files.FileExists) as e:
        methods.delete('auto', scores, out)
    assert e.value.extra['edited'] == [p] and os.path.exists(p) and os.path.exists(q)   # 確かめるまで何も消さない
    r = methods.delete('auto', scores[2:], out)   # 自動の出力のままなら消す
    assert r['deleted'] == 1 and not os.path.exists(q)
    r = methods.delete('auto', scores, out, confirm=True)
    assert r['deleted'] == 1 and not os.path.exists(p) and open(p + '.bak').read().endswith('x\n')
    methods.delete('lbdm', scores, out)   # ないものを消しても何もしない


def test_一覧(tmp_path, scores):
    out = str(tmp_path / 'o')
    methods.run('lbdm', scores, out)
    os.makedirs(os.path.join(out, 'external_x'))
    rows = {r['name']: r for r in methods.listing(out, scores, model_path=str(tmp_path / 'none.npz'), current=scores[2])}
    assert list(rows)[:len(methods.CATALOG)] == methods.CATALOG and 'external_x' in rows
    lb = rows['lbdm']
    assert (lb['have'], lb['total'], lb['files'], lb['current']) == (2, 2, 2, 'auto') and lb['estimates'] == ['句'] and lb['created_text']
    assert rows['auto']['have'] == 0 and rows['auto']['runnable'] and rows['auto']['estimates'] == list(methods.ESTIMATES)
    assert not rows['ha_rule_e']['runnable'] and '--result' in rows['ha_rule_e']['reason']
    assert not rows['ha_direct']['runnable'] and '重み' in rows['ha_direct']['reason']
    assert not rows['external_x']['runnable'] and rows['external_x']['family'] == '外部'


@pytest.mark.parametrize('args,name', [
    (('measure', 'prob', 'none'), 'ha_direct'), (('half', 'vote', 'none'), 'ha_direct-half-vote'),
    (('slice', 'pool', 'keep'), 'ha_direct-slice-keep1'), (('measure', 'pool', 'carry'), 'ha_direct-pool-carry1'),
])
def test_ha_direct_の手法名(args, name):
    assert methods.ha_name(*args) == name
    unit, how, single = methods.ha_options3(name)
    assert (unit, single) == (args[0], args[2]) and (how == args[1] or args[0] == 'slice')
    with pytest.raises(ValueError):
        methods.ha_name('bar')
