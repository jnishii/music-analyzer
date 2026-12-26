#!/usr/bin/env python3
"""目的 3 の分析: 付点型(3:1)の比が縮むのは、拍の前の間隔が伸びること(R2)だけで説明できるか(T71)

仮説と判定の条件は docs/performance/rhythm_analysis.md の 6 節(結果を見る前に書いてコミットした)。
同じ声部の続く 3 つの発音 a, b, c で a-b : b-c = 3:1 の組について、短い間隔 b-c の伸びを、同じ演奏の中の
**付点型でない間隔**(直前の間隔と同じ長さ)で、音価と行き先 c の拍節の段が同じものの平均と比べる(D)。
R2 だけなら D は 0。比の誇張 = 長い間隔の伸び L − 対応する普通の間隔の伸び B − D に分ける。
伸び = 100 × log(間隔 ÷ その始まりの局所テンポから予想される長さ)。除く所・集計は analyze_rhythm.py と同じ。

使い方: uv run python scripts/performance/analyze_dotted.py --tables <make_note_tables.py の出力> [--out output/rhythm_analysis]
出力: <out>/dotted.md、<out>/dotted_perf.csv(コミットしない)
"""
import argparse
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analyze_rhythm as ar  # noqa: E402
from analyze_deviation import boot, by_piece, parse_name  # noqa: E402

MIN_EVEN = 5     # 対応する普通の間隔がこれより少ない組は使わない
MIN_DOTTED = 5   # 付点の組がこれより少ない演奏は使わない
MIN_PIECES = 10
SIZE = 3.0       # 差があるとみなす大きさ。区間が ±SIZE に収まれば「差はない」とする
COLS = ['short', 'level', 'kind', 'L', 'S']


def triples(g, ex):
    """続く 3 つの発音の組: 短い方(2 つ目の間隔)の音価・行き先の段・種類(dotted 3:1 / even 1:1)・2 つの間隔の伸び。
    3 つとも正しく弾かれ、間に休符がないもの。同じ拍位置の組が複数の声部にあれば平均して 1 つにする"""
    g = g.assign(bad=ex)
    out = {}
    for _, v in g.groupby(['staff', 'voice'], dropna=False):
        ev = []
        for b, x in v.groupby('beat'):
            ok = (x.status == 'ok') & (x.ornament == '') & x.onset.notna() & x.local_tempo_bpm.notna() & ~x.bad
            lev = x.metric_level.iloc[0]
            ev.append((b, x.onset.median() if ok.all() else np.nan, x.local_tempo_bpm.median(), x.dur_beats.max(),
                       {'group': 'beat'}.get(lev, lev)))
        for (a, ta, sa, da, _), (b, tb, sb, db, _), (c, tc, _, _, lc) in zip(ev, ev[1:], ev[2:]):
            i, j = b - a, c - b
            if not (ta < tb < tc) or da < i - 1e-3 or db < j - 1e-3 or lc not in ar.LEVEL:
                continue
            kind = 'dotted' if abs(i / j - 3) < 0.01 else 'even' if abs(i / j - 1) < 0.01 else None
            if kind:
                stretch = lambda t, s, n: 100 * np.log(t * s / 60 / n)  # noqa: E731
                out.setdefault((a, b, c), []).append((round(j, 3), lc, kind, stretch(tb - ta, sa, i), stretch(tc - tb, sb, j)))
    return pd.DataFrame([v[0][:3] + tuple(np.mean([q[3:] for q in v], axis=0)) for v in out.values()], columns=COLS)


def perf_metrics(g):
    t = triples(g, ar.excluded(g))
    dot, r = t[t.kind == 'dotted'], {}
    even = t[t.kind == 'even'].groupby(['short', 'level']).S.agg(['mean', 'size'])
    base = [even.loc[k, 'mean'] if k in even.index and even.loc[k, 'size'] >= MIN_EVEN else np.nan for k in zip(dot.short, dot.level)]
    m = dot.assign(B=base).dropna(subset=['B'])
    if len(m) >= MIN_DOTTED:
        r.update(D=(m.S - m.B).mean(), L=m.L.mean(), B=m.B.mean(), exag=(m.L - m.S).mean(), n=len(m))
    to_beat = dot.level.isin(['bar', 'beat'])
    for name, s in (('exag_beat', dot[to_beat]), ('exag_div', dot[~to_beat])):   # 参考: 行き先が拍か拍の間か
        if len(s) >= MIN_DOTTED:
            r[name] = (s.L - s.S).mean()
    return r


def judge(r):
    m, lo, hi, n, pos, _ = r
    if n < MIN_PIECES:
        return f'判定しない({MIN_PIECES} 曲未満)'
    if lo > 0 and m >= SIZE and pos >= 2 / 3:
        return 'S1 を支持(R2 だけでは説明できない)'
    if -SIZE < lo and hi < SIZE:
        return 'R2 で説明できる(差は ±3 に収まる)'
    if hi < 0:
        return '逆向き(付点型の短い間隔のほうが伸びない)'
    return '決められない'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--tables', required=True)
    ap.add_argument('--out', default='output/rhythm_analysis')
    ap.add_argument('--boot', type=int, default=2000)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    m = pd.DataFrame({p: perf_metrics(g) for p, g in ar.load(a.tables).groupby('performance')}).T.astype(float)
    m.to_csv(os.path.join(a.out, 'dotted_perf.csv'))
    piece_of = lambda p: parse_name(p)[0]  # noqa: E731
    lines = [f'# 付点型(3:1)の比と拍の前の間(analyze_dotted.py の出力)\n\n表: {a.tables}\n',
             '| 指標(100 × 対数) | 値 [95% 区間] | 曲 / 演奏 | 正の曲 | 中央値 |', '|---|---|---|---|---|']
    for c, label in (('D', '**D 付点型の短い間隔 − 対応する普通の間隔**'), ('exag', '比の誇張(= L − B − D)'), ('L', 'L 長い間隔の伸び'),
                     ('B', 'B 対応する普通の間隔の伸び'), ('exag_beat', '参考: 短い音の次が拍の組の、比の誇張'),
                     ('exag_div', '参考: 短い音の次が拍の間の組の、比の誇張')):
        if c not in m:
            continue
        r = boot(by_piece(m[c], piece_of).values, a.boot)
        lines.append(f'| {label} | {r[0]:+.1f} [{r[1]:+.1f}, {r[2]:+.1f}] | {r[3]} / {m[c].notna().sum()} | {r[4]:.0%} | {r[5]:+.1f} |')
    both = m.reindex(columns=['exag_beat', 'exag_div']).dropna()
    r = boot(by_piece(both.exag_beat - both.exag_div, piece_of).values, a.boot)
    lines.append(f'| 参考: 同じ演奏の中の差(次が拍 − 拍の間) | {r[0]:+.1f} [{r[1]:+.1f}, {r[2]:+.1f}] | {r[3]} / {len(both)} | {r[4]:.0%} | {r[5]:+.1f} |')
    lines.append(f'\n判定(D): {judge(boot(by_piece(m.D, piece_of).values, a.boot))}')
    lines.append('\n曲ごとの D: ' + ', '.join(f'{k} {v:+.1f}' for k, v in by_piece(m.D, piece_of).sort_values().items()))
    print('\n'.join(lines))
    open(os.path.join(a.out, 'dotted.md'), 'w', encoding='utf-8').write('\n'.join(lines) + '\n')


if __name__ == '__main__':
    main()
