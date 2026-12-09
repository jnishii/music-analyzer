"""PEDB の曲の (b')・(a) の和音名を単位ごとにまとめて比べる(T53 の手順 3・6)。リポジトリの .venv で動く

単位(切り口・拍・半小節・小節)ごとに、手法ごとの 和音のある単位の数・和音名の種類の数・変わり目の数と、
(b') と (a)、(b') と自作(harmony.py の和音)、(a) と自作の一致率(根音 / 三和音 / 完全。compare.py の match_level)を出す。
(b') はまとめ方 prob(既定。確率 × 長さの和)・vote(切り口ごとに判定して多数決)・pool(まとめて 1 回判定)。
一致率は、拍・半小節・小節では同じ単位どうし、切り口では楽譜の切り口(chord_dnn.score_slices)ごとに各手法のその時刻の和音名を見て、
鳴っている長さで重み付ける。自作の和音は単位の中で重なる長さの多数(chord_dnn.vote)。

使い方:
    python scripts/score/harmonic_analysis/pedb_summary.py --e-dir <Algorithm_E の出力のフォルダ> <楽譜.xml> ...
    [--list <楽譜名>:<単位>] で、その曲の単位ごとの和音名を並べる(人が見て確かめるため)
"""

import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', '..', 'src'))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, HERE)
from music_io import musicxml  # noqa: E402
from score_analysis import chord_dnn, harmony  # noqa: E402
import method_tsv as mt  # noqa: E402
from compare import match_level  # noqa: E402

UNITS = ['slice', 'beat', 'half', 'measure']
REV = {v: k for k, v in chord_dnn.QUALITY.items()}


def level(a, b):
    if not a or not b:
        return 0
    return match_level(chord_dnn.label_name(a), chord_dnn.label_name(b))


def auto_units(xml, units, tpqn):
    """自作(harmony.py)の和音を単位ごとに(重なる長さの多数)"""
    h = harmony.analyze(xml)
    f = tpqn / h.tpqn
    segs = [dict(start=round(s['start'] * f), end=round(s['end'] * f)) for s in h.segs]
    labs = [f"{s['chord'][0]}:{REV[s['chord'][1]]}" if s.get('chord') else 'none' for s in h.segs]
    return chord_dnn.vote(segs, labs, units)


def at_times(items, times):
    """[(start, end, cls)] の、時刻ごとの和音名"""
    out, j = [], 0
    for t in times:
        while j + 1 < len(items) and items[j + 1][0] <= t:
            j += 1
        out.append(items[j][2] if items and items[j][0] <= t < items[j][1] else None)
    return out


def agree(xs, ys, ws):
    """両方に和音名のある所の、重み(長さ)の和と、根音 / 三和音 / 完全で合う重みの和"""
    n = l1 = l2 = l3 = 0
    for a, b, w in zip(xs, ys, ws):
        if not a or not b:
            continue
        lv = level(a, b)
        n += w
        l1 += w * (lv >= 1)
        l2 += w * (lv >= 2)
        l3 += w * (lv >= 3)
    return (n, l1, l2, l3)


def changes(seq):
    xs = [c for c in seq if c]
    return sum(a != b for a, b in zip(xs, xs[1:]))


def piece(xml, e_dir, model):
    tpqn, notes, _, measures = musicxml.read(xml)
    score = chord_dnn.score_slices(tpqn, list(notes.values()), measures)
    e_path = mt.find_result(e_dir, xml) if e_dir else None
    res = {}
    for u in UNITS:
        r = {}
        r['b'], _, _ = mt.ha_direct_units(xml, f'ha_direct-{u}-keep1', model)   # T53 の記録と同じ(1 音の切り口も含める)
        if u != 'slice':
            r['b_vote'], _, _ = mt.ha_direct_units(xml, f'ha_direct-{u}-vote-keep1', model)
            r['b_pool'], _, _ = mt.ha_direct_units(xml, f'ha_direct-{u}-pool-keep1', model)
        if e_path:
            r['e'], _, _ = mt.ha_rule_e_units(e_path, xml, f'ha_rule_e-{u}')
        if u == 'slice':
            times = [s['start'] for s in score]
            ws = [s['end'] - s['start'] for s in score]
            seqs = {k: at_times([(x['start'], x['end'], x['cls']) for x in v], times) for k, v in r.items()}
            seqs['auto'] = auto_units(xml, [(s['start'], s['end'], False) for s in score], tpqn)
        else:
            units = chord_dnn.score_units(tpqn, measures, u)
            ws = [b - a for a, b, _ in units]
            seqs = {k: [x['cls'] for x in v] for k, v in r.items()}
            seqs['auto'] = auto_units(xml, units, tpqn)
        stats = {k: dict(units=sum(1 for c in (v if u != 'slice' else [x['cls'] for x in r[k]]) if c),
                         kinds=len({c for c in (v if u != 'slice' else [x['cls'] for x in r[k]]) if c}),
                         changes=changes(v if u != 'slice' else [x['cls'] for x in r[k]]))
                 for k, v in seqs.items() if k != 'auto'}
        stats['auto'] = dict(units=sum(1 for c in seqs['auto'] if c), kinds=len({c for c in seqs['auto'] if c}),
                             changes=changes(seqs['auto']))
        pairs = {}
        for a, b in (('b', 'e'), ('b', 'auto'), ('e', 'auto'), ('b_vote', 'auto'), ('b_pool', 'auto')):
            if a in seqs and b in seqs:
                pairs[f'{a}~{b}'] = agree(seqs[a], seqs[b], ws)
        res[u] = dict(stats=stats, pairs=pairs, seqs=seqs, units=r)
    # 切り口の音高クラスの数(長さの割合): 1 / 2 / 3 以上
    tot = sum(s['end'] - s['start'] for s in score)
    k = [sum(s['end'] - s['start'] for s in score if (sum(s['abs']) == n if n < 3 else sum(s['abs']) >= 3)) / tot for n in (1, 2, 3)]
    res['_pcs'] = (len(score), k)
    return res


def pct(x):
    if not x or not x[0]:
        return '-'
    return '/'.join(f'{100 * v / x[0]:.0f}' for v in x[1:])


def main():
    ap = argparse.ArgumentParser(description="PEDB の曲の (b')・(a) の和音名を単位ごとにまとめて比べる")
    ap.add_argument('xml', nargs='+')
    ap.add_argument('--e-dir', help='Algorithm_E の出力(<楽譜名>_*.xml)のフォルダ')
    ap.add_argument('--model', help="(b') の重み")
    ap.add_argument('--list', action='append', default=[], help='<楽譜名>:<単位> の和音名を小節ごとに並べる')
    args = ap.parse_args()
    model = chord_dnn.Model.load(args.model)
    allres = {}
    for x in args.xml:
        allres[os.path.splitext(os.path.basename(x))[0]] = (x, piece(x, args.e_dir, model))
    print('## 切り口の響き(切り口の数、鳴っている音高クラスが 1 つ / 2 つ / 3 つ以上の長さの割合)')
    for name, (_, res) in allres.items():
        n, k = res['_pcs']
        print(f"- {name}: {n} 切り口、{' / '.join(f'{100 * v:.0f}%' for v in k)}")
    print()
    print('## 単位ごとの数(和音のある単位 / 和音名の種類 / 変わり目)')
    print("| 曲 | 単位 | (b') prob | (b') vote | (b') pool | (a) E | 自作 |")
    print('|---|---|---|---|---|---|---|')
    for name, (_, res) in allres.items():
        for u in UNITS:
            st = res[u]['stats']
            cell = lambda k: '-' if k not in st else f"{st[k]['units']} / {st[k]['kinds']} / {st[k]['changes']}"  # noqa: E731
            print(f"| {name} | {u} | {cell('b')} | {cell('b_vote')} | {cell('b_pool')} | {cell('e')} | {cell('auto')} |")
    print()
    print('## 一致率(根音 / 三和音 / 完全、%。鳴っている長さで重み付け)')
    print("| 曲 | 単位 | (b') と (a) | (b') と自作 | (a) と自作 | (b') vote と自作 | (b') pool と自作 |")
    print('|---|---|---|---|---|---|---|')
    keys = ('b~e', 'b~auto', 'e~auto', 'b_vote~auto', 'b_pool~auto')
    tot = {u: {k: [0, 0, 0, 0] for k in keys} for u in UNITS}
    for name, (_, res) in allres.items():
        for u in UNITS:
            p = res[u]['pairs']
            for k in keys:
                if p.get(k):
                    tot[u][k] = [a + b for a, b in zip(tot[u][k], p[k])]
            print(f"| {name} | {u} | " + ' | '.join(pct(p.get(k)) for k in keys) + ' |')
    for u in UNITS:
        print(f"| 5 曲 | {u} | " + ' | '.join(pct(tot[u][k]) for k in keys) + ' |')
    for spec in args.list:
        name, u = spec.split(':')
        x, res = allres[name]
        tpqn, _, _, measures = musicxml.read(x)
        print(f'\n## {name} の {u} ごとの和音名((b\') prob | (b\') vote | (b\') pool | (a) E | 自作)')
        r = res[u]
        units = [(d['start'], d['end']) for d in r['units']['b']]
        for i, (a, b) in enumerate(units):
            m = max((mm for mm in measures if mm['start'] <= a), key=lambda mm: mm['start'])
            row = [chord_dnn.label_name(r['seqs'][k][i]) if k in r['seqs'] and i < len(r['seqs'][k]) else '-'
                   for k in ('b', 'b_vote', 'b_pool', 'e', 'auto')]
            print(f"{m['number']}:{(a - m['start']) / tpqn + 1:g}\t" + '\t'.join(c or '·' for c in row))


if __name__ == '__main__':
    main()
