#!/usr/bin/env python3
"""目的 3 の分析: 楽譜のリズム(拍節・シンコペーション・IMA・音価の比)と、演奏の強さ・間の取り方(T70)

仮説・指標・除外・判定の条件は docs/performance/rhythm_analysis.md(結果を見る前に書いてコミットした)。
  R1 拍の上の音は、拍の間の音より強い(velocity_z の回帰の係数 on_beat)
  R2 直前の間隔の伸びは 小節の頭 > ほかの拍 > 拍の間(ioi_stretch の回帰の 小節の頭 − ほかの拍、ほかの拍 − 拍の間)
  R3 シンコペーションの音は、同じ拍節の段・同じ長さのほかの音より強い(velocity_z の回帰の係数 sync)
  R4 拍節の段をそろえても、IMA の高い位置の音ほど強い(velocity_z の回帰の係数。IMA は演奏の中で標準化し、1 標準偏差あたり)
  R5a 3:1・1:3 の長短の比は楽譜より大きい / R5b 2:1・1:2 の比は楽譜より小さい(100 × 対数の差)
集計: 演奏ごとの係数・平均 -> 曲ごとの平均 -> 曲の平均。区間は曲を単位にしたブートストラップ(analyze_deviation.py と同じ)。

使い方: uv run python scripts/performance/analyze_rhythm.py --tables <make_note_tables.py の出力> [--out output/rhythm_analysis]
出力: <out>/report.md、<out>/perf_metrics.csv(コミットしない)
"""
import argparse
import concurrent.futures
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'src'))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from analyze_deviation import COMPOSERS, boot, by_piece, parse_name  # noqa: E402
from performance_analysis import note_table as nt  # noqa: E402

CAD_BEATS = 2.0     # 終止・フェルマータの前後のこの拍数(四分音符)以内を除く
END_BARS = 2        # 曲の最後のこの小節数を除く
MIN_PIECES = 10     # 曲がこれより少なければ判定しない
MIN_NOTES = 10      # 比べる側の音(出来事・組)がこれより少ない演奏は使わない
MAX_VIF = 10        # 分散拡大係数がこれを超える演奏は、その係数を使わない
SIZE = dict(vel=0.1, time=3.0)   # 支持とする最小の大きさ(velocity_z / 100 × 対数)
MAIN = [            # (列, 仮説, 予想の符号, 大きさの種類, 説明)
    ('R1', 'R1', 1, 'vel', '拍の上 − 拍の間(velocity_z)'),
    ('R2_bar_beat', 'R2', 1, 'time', '小節の頭 − ほかの拍(ioi_stretch)'),
    ('R2_beat_div', 'R2', 1, 'time', 'ほかの拍 − 拍の間(ioi_stretch)'),
    ('R3', 'R3', 1, 'vel', 'シンコペーション(velocity_z)'),
    ('R4', 'R4', 1, 'vel', 'IMA 1 標準偏差あたり(velocity_z)'),
    ('R5a', 'R5a', 1, 'time', '3:1・1:3 の比の誇張(100 × 対数)'),
    ('R5b', 'R5b', -1, 'time', '2:1・1:2 の比の誇張(100 × 対数)'),
]
LEVEL = {'bar': 'bar', 'group': 'beat', 'beat': 'beat', 'div1': 'div', 'div2': 'div', 'div3': 'div', 'div4': 'div'}


def load(tables):
    d = pd.read_csv(os.path.join(tables, 'all_notes.csv'), dtype=dict(ornament=str, voice=str, bar=str), low_memory=False)
    d['ornament'] = d.ornament.fillna('')
    return d


def near(beats, points, tol):
    """beats のそれぞれが points のどれかから tol 拍以内か"""
    points = np.asarray(points, float)
    if not len(points):
        return np.zeros(len(beats), bool)
    return np.abs(np.asarray(beats, float)[:, None] - points[None]).min(1) <= tol + 1e-6


def excluded(g, cadences=True):
    """1演奏の表の各行が、除く所(終止・フェルマータの前後、曲末)にあるか"""
    b = g.beat.values
    out = near(b, g.beat[g.ornament.str.contains('Fer')].unique(), CAD_BEATS)
    bars = list(dict.fromkeys(g.sort_values('beat').bar))
    out |= g.bar.isin(bars[-END_BARS:]).values
    if cadences:
        x = g[g.beats_to_cadence.notna()]
        out |= near(b, np.unique((x.beat + x.beats_to_cadence).round(6)), CAD_BEATS)
    return out


def coef(x, y, targets, controls):
    """最小二乗の係数 {目当ての列: 値}。目当ての列がほかの列とほとんど重なる(VIF が MAX_VIF を超える。分けられない)ときは None"""
    controls = [c for c in controls if x[c].nunique() > 1]
    Y = x[y].values.astype(float)
    std = lambda v: (v - v.mean()) / (v.std() or 1)  # noqa: E731
    C = np.column_stack([np.ones(len(x))] + [std(x[c].values.astype(float)) for c in controls])
    T = np.column_stack([x[c].values.astype(float) for c in targets])
    X = np.hstack([T, C])
    if len(x) < 30:
        return None
    for i in range(T.shape[1]):     # 目当ての列のばらつきのうち、ほかの列で説明できない割合(1 / VIF)
        o = np.delete(X, i, axis=1)
        rest = T[:, i] - o @ np.linalg.lstsq(o, T[:, i], rcond=None)[0]
        if rest.var() * MAX_VIF < T[:, i].var() + 1e-12:
            return None
    return dict(zip(targets, np.linalg.lstsq(X, Y, rcond=None)[0]))


def note_metrics(g, ex):
    """R1・R3・R4(音ごとの velocity_z の回帰)"""
    x = g[(g.status == 'ok') & (g.ornament == '') & g.velocity_z.notna() & g.metric_level.isin(LEVEL) & ~ex].copy()
    lev = x.metric_level.map(LEVEL)
    x['on_beat'] = (lev != 'div').astype(int)
    x['pitch2'] = (x.pitch - x.pitch.mean()) ** 2
    x['log_dur'] = np.log2(x.dur_beats)
    for r in ('top', 'inner', 'bottom'):
        x['role_' + r] = (x.chord_role == r).astype(int)
    x['lower'] = (x.staff == 2).astype(int)
    base = ['pitch', 'pitch2', 'role_top', 'role_inner', 'role_bottom', 'chord_size', 'lower', 'log_dur']
    for k in ('bar', 'group', 'beat', 'div1'):     # 基準は div2 以下
        x['lev_' + k] = (x.metric_level == k).astype(int)
    levels = ['lev_bar', 'lev_group', 'lev_beat', 'lev_div1']
    r, enough = {}, lambda s: min(s.sum(), (1 - s).sum()) >= MIN_NOTES  # noqa: E731
    if enough(x.on_beat):
        c = coef(x, 'velocity_z', ['on_beat'], base)
        r['R1'] = c and c['on_beat']
    x['sync'] = (x.syncopation > 0).astype(int)
    if enough(x.sync):
        c = coef(x, 'velocity_z', ['sync'], base + levels)
        r['R3'] = c and c['sync']
    y = x[x.ima_norm.notna()].copy()
    if len(y) and y.ima_norm.std() > 0:
        y['ima'] = (y.ima_norm - y.ima_norm.mean()) / y.ima_norm.std()
        c = coef(y, 'velocity_z', ['ima'], base + levels)
        r['R4'] = c and c['ima']
    # 探索: シンコペーションの音の、局所テンポの曲線からのずれ(早い < 0)
    s = x[x.timing_dev_ms.notna()]
    if len(s) and enough(s.sync):
        c = coef(s, 'timing_dev_ms', ['sync'], base + levels)
        r['x_sync_timing'] = c and c['sync']
    return r


def events(g):
    """出来事 [拍, 時刻, 局所テンポ]。note_table.event_series と同じ(NaN の行は除く)"""
    k = g[g.onset.notna() & g.local_tempo_bpm.notna() & g.chord_async_ms.notna()]
    return nt.event_series(k.to_dict('records')), nt.ioi_stretch(k.to_dict('records'))


def beat_metrics(g, ex, median_tempo=False):
    """R2(出来事ごとの、直前の間隔の伸び)"""
    ev, st = events(g)
    if median_tempo and ev:     # 感度の確かめ: 局所テンポでなく演奏の中央のテンポに対する伸び
        med = np.median([t for _, _, t in ev])
        st = {b1: 100 * np.log((t1 - t0) / ((b1 - b0) * 60 / med)) for (b0, t0, _), (b1, t1, _) in zip(ev[:-1], ev[1:-1]) if t1 > t0}
    lev = {round(b, 6): v for b, v in zip(g.beat, g.metric_level) if isinstance(v, str)}
    bad = {round(b, 6) for b in g.beat[ex]}
    prev = {ev[i][0]: ev[i - 1][0] for i in range(1, len(ev))}
    rows = [dict(y=v, lev=LEVEL[lev[b]], log_db=np.log2(b - prev[b])) for b, v in st.items()
            if b not in bad and lev.get(b) in LEVEL]
    x = pd.DataFrame(rows, columns=['y', 'lev', 'log_db'])
    n = x.lev.value_counts()
    r = {}
    x['log_db2'] = (x.log_db - x.log_db.mean()) ** 2
    if min(n.get('bar', 0), n.get('beat', 0)) >= MIN_NOTES:
        z = x[x.lev != 'div'].assign(t=lambda v: (v.lev == 'bar').astype(int))
        c = coef(z, 'y', ['t'], ['log_db', 'log_db2'])
        r['R2_bar_beat'] = c and c['t']
    if min(n.get('beat', 0), n.get('div', 0)) >= MIN_NOTES:
        z = x[x.lev != 'bar'].assign(t=lambda v: (v.lev == 'beat').astype(int))
        c = coef(z, 'y', ['t'], ['log_db', 'log_db2'])
        r['R2_beat_div'] = c and c['t']
    return r


def ratio_pairs(g, ex):
    """R5: 同じ声部で続く 2 つの発音間隔の (楽譜の比(長 ÷ 短), 演奏の比の誇張(100 × 対数), 長短の順)。
    3 つの発音がすべて正しく弾かれ、間に休符がないものだけ。間隔は、その始まりの局所テンポで割ってから比べる(テンポの流れを除く)。
    同じ 3 つの拍位置の組が複数の声部にあれば平均して 1 つにする"""
    g = g.assign(bad=ex)
    out = {}
    for _, v in g.groupby(['staff', 'voice'], dropna=False):
        ev = []
        for b, x in v.groupby('beat'):
            ok = x[(x.status == 'ok') & (x.ornament == '') & x.onset.notna() & x.local_tempo_bpm.notna()]
            good = len(ok) == len(x) and not x.bad.any()
            ev.append((b, ok.onset.median() if good else np.nan, ok.local_tempo_bpm.median() if good else np.nan, x.dur_beats.max()))
        for (a, ta, sa, da), (b, tb, sb, db), (c, tc, _, _) in zip(ev, ev[1:], ev[2:]):
            i1, i2 = b - a, c - b
            if not np.isfinite([ta, tb, tc]).all() or tb <= ta or tc <= tb or da < i1 - 1e-3 or db < i2 - 1e-3:
                continue
            nominal = max(i1, i2) / min(i1, i2)
            if min(abs(nominal - 2), abs(nominal - 3)) > 0.01:
                continue
            p1, p2 = (tb - ta) * sa, (tc - tb) * sb
            long_first = i1 > i2
            r = (p1 / p2 if long_first else p2 / p1) / nominal
            out.setdefault((a, b, c), []).append((round(nominal), 100 * np.log(r), long_first))
    return pd.DataFrame([(v[0][0], np.mean([q[1] for q in v]), v[0][2]) for v in out.values()], columns=['ratio', 'exag', 'long_first'])


def ratio_metrics(g, ex):
    p, r = ratio_pairs(g, ex), {}
    for k, name in ((3, 'R5a'), (2, 'R5b')):
        q = p[p.ratio == k]
        if len(q) >= MIN_NOTES:
            r[name] = q.exag.mean()
        for first, tag in ((True, '_long_short'), (False, '_short_long')):   # 探索: 長短の順ごと
            s = q[q.long_first == first]
            if len(s) >= MIN_NOTES:
                r['x_' + name + tag] = s.exag.mean()
    return r


def perf_metrics(g):
    """1演奏の指標: (主な結果, 感度: 終止のまわりを除かない, 感度: R2 を演奏の中央のテンポで)"""
    ex, ex2 = excluded(g), excluded(g, cadences=False)
    every = lambda e: {**note_metrics(g, e), **beat_metrics(g, e), **ratio_metrics(g, e)}  # noqa: E731
    return every(ex), every(ex2), beat_metrics(g, ex, median_tempo=True)


def metrics(d, jobs=1):
    """演奏 × 指標の表を 3 つ(perf_metrics の順)"""
    perfs, gs = zip(*d.groupby('performance'))
    if jobs == 1:
        rs = list(map(perf_metrics, gs))
    else:
        with concurrent.futures.ProcessPoolExecutor(jobs) as pool:
            rs = list(pool.map(perf_metrics, gs))
    return [pd.DataFrame([r[k] for r in rs], index=perfs).astype(float) for k in range(3)]


def judge(r, sign, size):
    """判定。r は boot の戻り値 (平均, 下, 上, 曲の数, 正の割合, 中央値)"""
    m, lo, hi, n, pos, _ = r
    if n < MIN_PIECES:
        return f'測れない({MIN_PIECES} 曲未満)'
    clear, same = (lo > 0 if sign > 0 else hi < 0), (pos if sign > 0 else 1 - pos) >= 2 / 3
    if clear and same and abs(m) >= SIZE[size]:
        return '支持'
    if (hi < 0 if sign > 0 else lo > 0):
        return '逆向き'
    return '支持しない' + ('(向きは合うが、' + '・'.join(t for t, bad in (('小さい', abs(m) < SIZE[size]), ('曲でそろわない', not same)) if bad) + ')'
                       if clear else '')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--tables', required=True)
    ap.add_argument('--out', default='output/rhythm_analysis')
    ap.add_argument('--boot', type=int, default=2000)
    ap.add_argument('--jobs', type=int, default=4)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    d = load(a.tables)
    piece_of = lambda p: parse_name(p)[0]  # noqa: E731
    lines = []

    def say(s=''):
        print(s)
        lines.append(s)

    def table(m, title):
        say(f'## {title}')
        say()
        say('| 指標 | 値 [95% 区間] | 曲 / 演奏 | 予想の向きの曲 | 中央値 | 判定 |')
        say('|---|---|---|---|---|---|')
        for col, h, sign, size, label in MAIN:
            if col not in m:
                continue
            v = m[col]
            r = boot(by_piece(v, piece_of).values, a.boot)
            nd = 3 if size == 'vel' else 1
            same = r[4] if sign > 0 else 1 - r[4]
            say(f'| {h} {label} | {r[0]:+.{nd}f} [{r[1]:+.{nd}f}, {r[2]:+.{nd}f}] | {r[3]} / {v.notna().sum()} | {same:.0%} | {r[5]:+.{nd}f} | {judge(r, sign, size)} |')
        say()
    say(f'# リズムと演奏のずれ(analyze_rhythm.py の出力)\n\n表: {a.tables}。演奏 {d.performance.nunique()}、曲 {d.performance.map(piece_of).nunique()}')
    say()
    m, m_cad, m_med = metrics(d, a.jobs)
    m.to_csv(os.path.join(a.out, 'perf_metrics.csv'))
    table(m, '主な結果')
    table(m_cad, '感度: 終止のまわりを除かない')
    table(m_med, '感度: R2 を演奏の中央のテンポに対する伸びで')
    say('## 探索(結論には使わない)')
    say()
    for col, label, nd in (('x_sync_timing', 'シンコペーションの音の発音のずれ(ms。負 = 早い)', 1), ('x_R5a_long_short', '3:1(長 → 短)', 1),
                           ('x_R5a_short_long', '1:3(短 → 長)', 1), ('x_R5b_long_short', '2:1(長 → 短)', 1), ('x_R5b_short_long', '1:2(短 → 長)', 1)):
        if col in m:
            r = boot(by_piece(m[col], piece_of).values, a.boot)
            say(f'- {label}: {r[0]:+.{nd}f} [{r[1]:+.{nd}f}, {r[2]:+.{nd}f}]({r[3]} 曲、正 {r[4]:.0%})')
    say()
    cols = [c[0] for c in MAIN]
    say('| 分け方 | ' + ' | '.join(cols) + ' |')
    say('|---' * (len(cols) + 1) + '|')
    groups = [(n, [p for p in m.index if p.startswith(k + '-')]) for k, n in COMPOSERS.items()]
    groups += [('奏者 ' + k, [p for p in m.index if p.endswith('-' + k)]) for k in ('p1', 'p2')]
    for name, ps in groups:
        cells = []
        for c in cols:
            r = boot(by_piece(m.loc[ps, c], piece_of).values, a.boot) if c in m else (np.nan,) * 6
            nd = 2 if c in ('R1', 'R3', 'R4') else 1
            cells.append(f'{r[0]:+.{nd}f}({r[3]} 曲)' if r[3] and np.isfinite(r[0]) else '-')
        say(f'| {name} | ' + ' | '.join(cells) + ' |')
    open(os.path.join(a.out, 'report.md'), 'w', encoding='utf-8').write('\n'.join(lines) + '\n')


if __name__ == '__main__':
    main()
