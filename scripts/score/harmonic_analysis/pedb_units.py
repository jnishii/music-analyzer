"""PEDB のバッハの曲で、(b') ha_direct の 1 音の切り口の扱いと判定の単位を比べる(T55)。リポジトリの .venv で動く

PEDB の曲には人が確かめた和音名がないので、数字は記述的なもの(どれが正しいかは言えない):
  - 1 音の切り口の扱い(score_analysis/chord_units.py の single: keep 含める(T53)/ carry 除いて 1 音だけの単位は前の和音 / none 除いて和音なし)ごとに、
    keep から和音名の変わった単位の数と長さの割合、1 音だけの単位の数、変わり目の数、自作(harmony.py)・(a) Algorithm E との一致
  - harmonic_analysis.md の 5.6 の「明らかにおかしい例」の小節の和音名が、扱いごとにどうなるか
  - 単位(小節・半小節・拍・切り口)ごとの、和音のある単位の数・種類・変わり目と、手法の間の一致(既定の扱いで)
(a) は楽曲分析の手法の TSV(method_tsv.py ha_rule_e-slice の出力。chord の列)を読み、単位の中で重なる長さの多数にする。

使い方:
    python scripts/score/harmonic_analysis/pedb_units.py [--e-tsv output/score_analysis/methods/ha_rule_e-slice] <楽譜.xml> ...
"""

import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', '..', 'src'))
sys.path.insert(0, HERE)
from music_io import analysis_tsv, musicxml  # noqa: E402
from score_analysis import chord_dnn, chord_units  # noqa: E402
from pedb_summary import agree, auto_units, changes, pct  # noqa: E402

UNITS = ['measure', 'half', 'beat', 'slice']
SINGLES = ['keep', 'carry', 'none', 'pool']
D = chord_units.DEFAULT_SINGLE
REV = {v: k for k, v in chord_dnn.QUALITY.items()}
SYM_REV = {v: k for k, v in analysis_tsv.SYMBOL.items()}
# harmonic_analysis.md の 5.6 の例: (楽譜名, 小節番号)
CASES = [('bac-inv002', '1'), ('bac-inv002', '2'), ('bac-wtc101-p', '3'), ('bac-wtc101-p', '5'), ('bac-wtc101-p', '6'),
         ('bac-wtc101-p', '14'), ('bac-wtc101-p', '22'), ('bac-inv015', '4'), ('bac-inv002', '27'), ('bac-inv015', '22')]


def chord_cls(s):
    """TSV の chord の列(Bbmaj7 など)-> クラス名。空・読めなければ None"""
    s = (s or '').strip()
    if not s:
        return None
    k = 2 if len(s) > 1 and s[1] in '#b' else 1
    if s[:k] not in analysis_tsv.KEY_NAMES:
        return None
    t = SYM_REV.get(s[k:], '+' if s[k:] == '+' else None)
    if t is None:
        return None
    return f'{analysis_tsv.KEY_NAMES[s[:k]]}:{REV[t]}'


def tsv_segments(path, tpqn, measures):
    """手法の TSV の和音の表 -> [dict(start, end, cls)](chord の列)"""
    rows, head = [], None
    for line in open(path, encoding='utf-8'):
        if line.startswith('#') or not line.strip():
            continue
        c = line.rstrip('\n').split('\t')
        if 'pos' in c and 'bar' in c:
            head = c
            continue
        d = dict(zip(head, c))
        if 'roman' not in head:
            continue
        rows.append((measures[0]['start'] + round(float(d['pos']) * tpqn), chord_cls(d.get('chord'))))
    end = measures[-1]['start'] + measures[-1]['length']
    return [dict(start=a, end=rows[i + 1][0] if i + 1 < len(rows) else end, cls=c or 'none') for i, (a, c) in enumerate(rows)]


def unit_grid(tpqn, notes, measures, unit):
    if unit == 'slice':
        return [(s['start'], s['end'], s['down']) for s in chord_dnn.score_slices(tpqn, notes, measures)]
    return chord_dnn.score_units(tpqn, measures, unit)


def run(xml, model, e_dir):
    tpqn, notes, _, measures = musicxml.read(xml)
    notes = list(notes.values())
    name = os.path.splitext(os.path.basename(xml))[0]
    e_path = os.path.join(e_dir, name + '.harmony.tsv') if e_dir else None
    e_segs = tsv_segments(e_path, tpqn, measures) if e_path and os.path.exists(e_path) else None
    out = {}
    for u in UNITS:
        grid = unit_grid(tpqn, notes, measures, u)
        ws = [b - a for a, b, _ in grid]
        auto = auto_units(xml, grid, tpqn)
        e = chord_dnn.vote(e_segs, [s['cls'] for s in e_segs], grid) if e_segs else None
        for how in (['prob'] if u == 'slice' else ['prob', 'vote', 'pool']):
            res = {}
            for single in SINGLES:
                r = chord_units.judge(tpqn, notes, measures, model, [dict(mi=0, unit=u, how=how)], single)
                assert [(x['start'], x['end']) for x in r] == [(a, b) for a, b, _ in grid]
                res[single] = r
            for single in SINGLES:
                cls = [x['cls'] for x in res[single]]
                base = [x['cls'] for x in res['keep']]
                diff = [i for i, (a, b) in enumerate(zip(cls, base)) if a != b]
                fb = sum(1 for x in res['carry'] if x['only1'])
                out[(u, how, single)] = dict(
                    units=sum(1 for c in cls if c), changes=changes(cls), kinds=len({c for c in cls if c}),
                    diff=len(diff), diff_len=sum(ws[i] for i in diff) / sum(ws), only1=fb, n=len(cls),
                    auto=agree(cls, auto, ws), e=agree(cls, e, ws) if e else None, cls=cls, grid=grid)
        out[(u, 'auto')] = dict(cls=auto, e=agree(e, auto, ws) if e else None,
                                units=sum(1 for c in auto if c), changes=changes(auto), kinds=len({c for c in auto if c}))
        if e:
            out[(u, 'e')] = dict(cls=e, units=sum(1 for c in e if c), changes=changes(e), kinds=len({c for c in e if c}))
    return name, measures, out


def main():
    ap = argparse.ArgumentParser(description="(b') ha_direct の 1 音の切り口の扱いと判定の単位を PEDB の曲で比べる(T55)")
    ap.add_argument('xml', nargs='+')
    ap.add_argument('--e-tsv', help='(a) Algorithm E の切り口ごとの手法の TSV のフォルダ(method_tsv.py ha_rule_e-slice の出力)')
    ap.add_argument('--model', help="(b') の重み")
    args = ap.parse_args()
    model = chord_units.load_model(args.model)
    allres = [run(x, model, args.e_tsv) for x in args.xml]

    print('## 1 音の切り口の扱い(keep から変わった単位 / 長さの割合、1 音だけの単位、変わり目、自作との一致・(a) との一致 根音/三和音/完全 %)')
    print('| 単位 | まとめ方 | 扱い | 変わった単位 | 変わった長さ | 1 音だけの単位 | 変わり目 | 自作と | (a) と |')
    print('|---|---|---|---|---|---|---|---|---|')
    for u in UNITS:
        for how in (['prob'] if u == 'slice' else ['prob', 'vote', 'pool']):
            for single in SINGLES:
                tot = dict(diff=0, n=0, dl=0.0, only1=0, changes=0, auto=[0, 0, 0, 0], e=[0, 0, 0, 0])
                for _, _, out in allres:
                    r = out[(u, how, single)]
                    tot['diff'] += r['diff']
                    tot['n'] += r['n']
                    tot['dl'] += r['diff_len'] / len(allres)
                    tot['only1'] += r['only1']
                    tot['changes'] += r['changes']
                    tot['auto'] = [a + b for a, b in zip(tot['auto'], r['auto'])]
                    if r['e']:
                        tot['e'] = [a + b for a, b in zip(tot['e'], r['e'])]
                print(f"| {u} | {how} | {single} | {tot['diff']} / {tot['n']} | {100 * tot['dl']:.1f}% | {tot['only1']} | "
                      f"{tot['changes']} | {pct(tot['auto'])} | {pct(tot['e'])} |")
    print()
    print('## 曲ごと(小節・prob): keep から変わった単位、1 音だけの単位')
    for name, _, out in allres:
        r = out[('measure', 'prob', 'carry')]
        rn = out[('measure', 'prob', 'none')]
        print(f"- {name}: carry {r['diff']} / {r['n']}、none {rn['diff']} / {rn['n']}、1 音だけの単位 {r['only1']}")
    print()
    print('## 5.6 の例(小節。prob の 1 音の切り口の扱いごと、まとめ方 pool(keep)、自作、(a))')
    print("| 曲・小節 | keep | carry | none | pool(1 音だけの単位) | まとめ方 pool | 自作 | (a) |")
    print('|---|---|---|---|---|---|---|---|')
    by = {name: (measures, out) for name, measures, out in allres}
    for name, bar in CASES:
        if name not in by:
            continue
        measures, out = by[name]
        i = next(k for k, m in enumerate(measures) if str(m['number']) == bar)
        cells = [chord_dnn.label_name(out[('measure', 'prob', s)]['cls'][i]) or '·' for s in SINGLES]
        cells.append(chord_dnn.label_name(out[('measure', 'pool', 'keep')]['cls'][i]) or '·')
        cells.append(chord_dnn.label_name(out[('measure', 'auto')]['cls'][i]) or '·')
        cells.append(chord_dnn.label_name(out[('measure', 'e')]['cls'][i]) or '·' if ('measure', 'e') in out else '-')
        print(f"| {name} {bar} | " + ' | '.join(cells) + ' |')
    print()
    print('## 単位ごと(既定の扱い。和音のある単位 / 種類 / 変わり目、5 曲の合計。一致は根音/三和音/完全 %)')
    print("| 単位 | (b') prob | (b') vote | (b') pool | (a) | 自作 | prob と自作 | prob と (a) | (a) と自作 | pool と自作 |")
    print('|---|---|---|---|---|---|---|---|---|---|')
    for u in UNITS:
        def cnt(key):
            if not all(key in out for _, _, out in allres):
                return '-'
            return ' / '.join(str(sum(out[key][k] for _, _, out in allres)) for k in ('units', 'kinds', 'changes'))

        def ag(key, what):
            t = [0, 0, 0, 0]
            for _, _, out in allres:
                if key in out and out[key].get(what):
                    t = [a + b for a, b in zip(t, out[key][what])]
            return pct(t)
        print(f"| {u} | {cnt((u, 'prob', D))} | {cnt((u, 'vote', D))} | {cnt((u, 'pool', D))} | {cnt((u, 'e'))} | "
              f"{cnt((u, 'auto'))} | {ag((u, 'prob', D), 'auto')} | {ag((u, 'prob', D), 'e')} | {ag((u, 'auto'), 'e')} | "
              f"{ag((u, 'pool', D), 'auto')} |")


if __name__ == '__main__':
    main()
