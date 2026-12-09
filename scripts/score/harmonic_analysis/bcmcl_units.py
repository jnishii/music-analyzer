"""BCMCL の切り口(slices.py の出力)を score_analysis.chord_dnn の形にし、判定の単位(拍・半小節・小節)ごとの正解を作る(T53)

export_model.py と eval_units.py が使う。学習の環境(Python 3.12 + numpy + scikit-learn)で動く。
chord_dnn は numpy だけに依存するので、学習の環境からも読み込める(単位のまとめ方を PEDB と同じコードにするため)。

位置は tick(四分音符 = TPQN)。小節は切り口の小節番号と拍(music21 の beat)から作る:
小節の頭 = 切り口の位置 - (beat - 1) × 拍の長さ(弱起の小節は拍子どおりの小節の後ろの部分になる)、拍の数は曲の中の beat の最大(の整数部分)。
単位の正解は、単位に重なる切り口の Algorithm D の和音名(2 つあれば 1 つ目)を、重なる長さで重み付けた多数。
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', '..', 'src'))
sys.path.insert(0, HERE)
from score_analysis import chord_dnn  # noqa: E402
from compare import carried, parse_label, piece_name, xml_dir, xml_slices  # noqa: E402

TPQN = 48


def to_class(labels):
    """D の和音名のリスト -> クラス名('none' か '根音:種類')"""
    pl = parse_label(labels[0]) if labels else None
    return f'{pl[0]}:{pl[1]}' if pl else 'none'


def shift_class(c, k):
    if c == 'none':
        return c
    r, q = c.split(':', 1)
    return f'{(int(r) + k) % 12}:{q}'


def load(slices_dir, ref_dir):
    """{曲名: dict(slices(chord_dnn の形), cls(切り口ごとの正解), soprano, measures)}"""
    refs = {p: carried(xml_slices(path)) for p, path in xml_dir(ref_dir).items()}
    pieces = {}
    for fn in sorted(os.listdir(slices_dir)):
        if not fn.endswith('.json'):
            continue
        p = piece_name(fn)
        if p not in refs:
            continue
        with open(os.path.join(slices_dir, fn)) as f:
            d = json.load(f)
        if len(d['slices']) != len(refs[p]):
            print(f'{p}: 切り口の数が D と合わない。使わない', file=sys.stderr)
            continue
        sls, mstart, nb = [], {}, 1
        for s in d['slices']:
            bl = round(TPQN * 4 / s['den'])
            start = round(s['off'] * TPQN)
            down = s['bs'] >= 1.0
            sls.append(dict(start=start, end=start + round(s['ql'] * TPQN), abs=s['abs'], on=s['on'], bass=s['bass'],
                            down=down, onbeat=(not down) and float(s['beat']).is_integer(), m=s['m'], den=s['den']))
            mstart.setdefault(s['m'], start - round((s['beat'] - 1) * bl))
            nb = max(nb, int(s['beat']))
        den = d['slices'][0]['den']
        bl = round(TPQN * 4 / den)
        ms = sorted(mstart.items(), key=lambda x: x[1])
        measures = []
        for k, (m, st) in enumerate(ms):
            end = ms[k + 1][1] if k + 1 < len(ms) else max(x['end'] for x in sls)
            measures.append(dict(number=m, start=st, length=end - st, beats=nb, beat_type=den))
        cls_all = [[c for c in (to_class([x]) for x in r) if c != 'none'] for r in refs[p]]
        pieces[p] = dict(slices=sls, cls=[to_class(r) for r in refs[p]], cls_all=cls_all, soprano=d['soprano'], measures=measures)
    return pieces


def unit_truth(piece, units, ties=False):
    """単位ごとの正解のクラス(重なる長さで重み付けた多数。同じ重みなら先に鳴った和音。和音名がなければ None)。
    ties=True なら重みが最大のクラスすべてのリスト(評価ではどれかに合えば一致とする。多数決の同点の決め方で正解と予測が
    たまたまそろうのを避けるため)"""
    return chord_dnn.vote(piece['slices'], piece['cls'], units, ties=ties)


def units_of(piece, unit):
    return chord_dnn.score_units(TPQN, piece['measures'], unit)


def changes(seq):
    """和音名の変わり目の数(鳴っていない単位は飛ばす)"""
    xs = [c for c in seq if c]
    return sum(a != b for a, b in zip(xs, xs[1:]))
