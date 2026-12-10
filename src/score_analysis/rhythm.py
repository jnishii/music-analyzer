"""リズムの情報(T44): 拍節の強さ・シンコペーション・内的拍節分析(IMA)・音価とリズムの型

楽譜(MusicXML)だけから、音符ごと(音符 ID = musicxml.read の ID。note_table の note_id と一対一)と位置ごとの値を求める。
方法・出典・妥当さの確かめは docs/score_analysis/rhythm.md。依存は music_io(と同じパッケージの chord_dnn.measure_offsets)だけ。

1. 拍節の強さ(metric_weight・metric_level): 拍子記号からの階層的な拍節の格子(Lerdahl & Jackendoff 1983 の拍節構造の点の数え方)。
   段は上から 小節 > (拍のまとまり)> 拍 > 拍の分割 4 段。
   - 複合拍子(拍の数が 3 の倍数で 6 以上か、3/8 など分母が 8 以上の 3 拍子): 拍は付点の音符(分母の音符 3 つ)、分割は 3・2・2・2
   - 単純拍子: 拍は分母の音符、分割は 2・2・2・2。連符の位置(単純拍子の 3 分割・複合拍子の 2 分割)は、同じ深さの段の代わりの分割として同じ重み
   - 拍のまとまり: 拍の数が偶数で 4 以上なら半分ずつ(4 拍子は 2 拍、8 拍は 4 拍と 2 拍、6 拍は 3 拍)。3・5・7 拍はなし
   - 重み = その位置を含む段の数(段の総数 − 含む最も上の段の深さ)。4/4 は 1 拍目 7、3 拍目 6、2・4 拍目 5、八分の裏 4、16 分 3(3/4 は 6・5・4、6/8 は 1 拍目 6、2 拍目 5、ほかの八分 4)。どの段にもない位置は 0
   - 拍子は小節ごと(途中で変わってよい)。拍子より短い小節(弱起・繰り返しで分けた小節)は chord_dnn.measure_offsets で
     拍子どおりの小節の中の位置に合わせる(T55 と同じ規則)
2. シンコペーション(syncopation。越えた位置は位置ごとの値の syncopations): Longuet-Higgins & Lee(1984)の考え方。弱い位置で始まった音が、休符なしに(タイを含めて)
   より強い位置を越えて鳴り続け、その強い位置で同じ声部に新しい発音がないとき、強さ = 越えた最も強い位置の重み − 始まりの重み。
   数える単位は声部(パート・段・voice)ごと(LHL は単旋律の規則なので、各声部を 1 本の旋律として当てる)。音の範囲は、その音の終わりと
   同じ声部の次の発音の早い方まで。LHL の休符によるシンコペーション(強い位置が休符)は、ユーザーの決定どおり数えない
3. 内的拍節分析(IMA、ima_weight・ima_spectral): Nestke & Noll(2001)、Volk(2008)。楽譜の全パートの発音の位置の集合 On から、
   局所の拍節(local meter: On の中の等間隔の 3 つ以上の発音の並びで、ほかの等間隔の並びに含まれない(極大な)もの。
   m = {s + i d : i = 0..k}、長さ k = 発音の数 − 1)を求め、
     metric weight   W(o)  = Σ_{m ∋ o, k_m ≥ ℓ} k_m^p           (発音 o を含む局所の拍節)
     spectral weight SW(t) = Σ_{t ∈ ext(m), k_m ≥ ℓ} k_m^p       (ext(m) = {s + i d : i は整数}。曲の最初の発音から最後の発音までの格子)
   ℓ = 2、p = 2(Volk 2008 の既定の例 W_{2,2}・SW_{2,2})。格子は発音の位置の差の最大公約数
4. 音価・リズムの型: 同じ声部の次の発音までの長さ(ioi_beats、四分音符)、その前の IOI との比(ioi_ratio)、前の発音の音の長さとの比
   (dur_ratio_prev、1 より大きければ短 -> 長)、付点の数(dots)、連符(tuplet、'3:2' など)
"""
import functools
import math
import os
from fractions import Fraction

import numpy as np

from music_io import musicxml
from score_analysis import chord_dnn

IMA_L, IMA_P = 2, 2   # Volk(2008)の W_{2,2}・SW_{2,2}
SUBDIV = 4            # 拍の下の分割の段の数
MAX_GRID = 200000     # IMA の格子の点の数の上限(これより多い楽譜は IMA を出さない)

# 音符ごとの表(note_table)の列(performance_analysis/note_table.py の RHYTHM_COLS と同じ)
RHYTHM_COLS = ['metric_weight', 'metric_level', 'syncopation', 'ima_weight', 'ima_spectral', 'ima_norm', 'ima_rank_diff',
               'ioi_beats', 'ioi_ratio', 'dur_ratio_prev', 'dots', 'tuplet']
LEVEL_JA = {'bar': '小節の頭', 'group': '拍のまとまり', 'beat': '拍', 'div1': '拍の分割 1', 'div2': '拍の分割 2',
            'div3': '拍の分割 3', 'div4': '拍の分割 4', 'off': '格子の外'}


# ---------------------------------------------------------------- 1. 拍節の格子

def is_compound(beats, beat_type):
    return beats % 3 == 0 and (beats >= 6 or beat_type >= 8)


def meter_levels(beats, beat_type, tpqn):
    """拍子 -> 段の並び [(名前, 周期(tick、Fraction), 代わりの周期 or None)](上から)。
    代わりの周期は連符の位置(単純拍子の 3 分割、複合拍子の 2 分割。その段より下もそれを 2 分割)"""
    unit = Fraction(tpqn * 4, beat_type)
    comp = is_compound(beats, beat_type)
    beat = unit * 3 if comp else unit
    nb = beats // 3 if comp else beats
    full = unit * beats
    levels = [('bar', full, None)]
    g = nb
    while g % 2 == 0 and g > 2:   # 拍のまとまり: 偶数の拍の数を半分ずつ
        g //= 2
        levels.append(('group', beat * g, None))
    if nb > 1:
        levels.append(('beat', beat, None))
    prim, alt = beat, beat
    divs = (3, 2, 2, 2) if comp else (2, 2, 2, 2)
    alts = (2, 2, 2, 2) if comp else (3, 2, 2, 2)
    for i in range(SUBDIV):
        prim, alt = prim / divs[i], alt / alts[i]
        levels.append((f'div{i + 1}', prim, alt))
    return levels


class Meter:
    """楽譜の小節ごとの拍節の格子。weight(t) で位置 t(tick)の重みと段の名前、strongest(a, b) で (a, b) の中の最も強い位置"""

    def __init__(self, tpqn, measures):
        self.tpqn = tpqn
        self.measures = measures
        self.starts = np.array([m['start'] for m in measures]) if measures else np.zeros(0)
        self.offs = chord_dnn.measure_offsets(tpqn, measures)
        self._levels = {}

    def levels(self, mi):
        m = self.measures[mi]
        k = (m['beats'], m['beat_type'])
        if k not in self._levels:
            self._levels[k] = meter_levels(m['beats'], m['beat_type'], self.tpqn)
        return self._levels[k]

    def measure_of(self, t):
        return max(0, int(np.searchsorted(self.starts, t, 'right')) - 1)

    def _virtual(self, mi, t):
        return t - self.measures[mi]['start'] + self.offs[mi]

    def weight(self, t):
        """(重み, 段の名前)。重みは段の総数 − 含む最も上の段の深さ(どの段にもなければ (0, 'off'))"""
        if not self.measures:
            return 0, 'off'
        mi = self.measure_of(t)
        v = self._virtual(mi, t)
        lv = self.levels(mi)
        for depth, (name, per, alt) in enumerate(lv):
            if v % per == 0 or (alt is not None and v % alt == 0):
                return len(lv) - depth, name
        return 0, 'off'

    def strongest(self, a, b):
        """a < t < b の位置のうち最も強いもの (重み, 位置 t) か None。小節をまたいでよい(次の小節の頭も候補)。
        連符の代わりの周期(単純拍子の 3 分割など)の点は候補にしない"""
        if b <= a or not self.measures:
            return None
        best = None
        mi = self.measure_of(a)
        while mi < len(self.measures) and self.measures[mi]['start'] < b:
            m = self.measures[mi]
            S, E, off = m['start'], m['start'] + m['length'], self.offs[mi]
            top = min(b, E)
            lv = self.levels(mi)
            for depth, (name, per, _) in enumerate(lv):
                w = len(lv) - depth
                if best is not None and w <= best[0]:
                    break
                ts = []
                for P in (per,):   # 連符の代わりの周期は越える位置にしない(ない格子を越えたことになるので)
                    k = max(math.ceil(Fraction(off) / P), math.floor(Fraction(a - S + off) / P) + 1)
                    t = S - off + k * P
                    if t < top:
                        ts.append(t)
                if ts:
                    t = Fraction(min(ts))
                    best = (w, int(t) if t.denominator == 1 else float(t))
                    break
            mi += 1
        return best

    def grid_points(self, depth_name='div1'):
        """段 depth_name(を含む)より上のすべての点 [(t, 重み, 段の名前)](表示の格子。代わりの周期は使わない)"""
        out = []
        for mi, m in enumerate(self.measures):
            lv = self.levels(mi)
            names = [x[0] for x in lv]
            stop = names.index(depth_name) + 1 if depth_name in names else len(lv)
            per = lv[stop - 1][1]
            v0 = self.offs[mi]
            k = math.ceil(Fraction(v0) / per)
            while True:
                v = per * k
                t = m['start'] + v - v0
                if t >= m['start'] + m['length']:
                    break
                tt = int(t) if Fraction(t).denominator == 1 else float(t)
                w, name = self.weight(tt)
                out.append((tt, w, name))
                k += 1
        return out


# ---------------------------------------------------------------- 3. IMA

def _primes(n):
    out, p = [], 2
    while p * p <= n:
        if n % p == 0:
            out.append(p)
            while n % p == 0:
                n //= p
        p += 1
    if n > 1:
        out.append(n)
    return out


def _runs(x, d):
    """長さ L の真偽の並び x を周期 d で見たときの (runlen, start_row)。行列 (行 r, 列 c) は位置 r*d + c。
    runlen[r, c] は (r, c) から続く発音の数(発音でなければ 0)、start_row[r, c] はその連なりの頭の行(発音でなければ -1)"""
    L = len(x)
    rows = -(-L // d)
    M = np.zeros(rows * d, dtype=bool)
    M[:L] = x
    M = M.reshape(rows, d)
    r = np.arange(rows)[:, None]
    z = np.where(M, rows, r)
    nxt = np.minimum.accumulate(z[::-1], axis=0)[::-1]
    runlen = nxt - r
    head = M & np.vstack([np.ones((1, d), dtype=bool), ~M[:-1]])
    start = np.maximum.accumulate(np.where(head, r, -1), axis=0)
    start = np.where(M, start, -1)
    return M, runlen, start


def ima(onsets, ell=IMA_L, p=IMA_P):
    """発音の位置(整数の格子。重複なし)-> (metric weight {位置: W}, spectral weight の並び(最初の発音から最後の発音まで), 局所の拍節の数)。
    局所の拍節は極大な等間隔の並び(発音 3 つ以上)。極大でないもの(周期 d の並びが周期 d/q(q は素数)の並びに含まれる)は除く"""
    on = sorted(set(int(o) for o in onsets))
    if len(on) < 3:
        return {o: 0.0 for o in on}, np.zeros(max(0, on[-1] - on[0] + 1) if on else 0), 0
    o0 = on[0]
    L = on[-1] - o0 + 1
    x = np.zeros(L, dtype=bool)
    x[np.array(on) - o0] = True
    W = np.zeros(L)
    SW = np.zeros(L)
    cache = {}

    def runlen_flat(e):
        if e not in cache:
            if len(cache) > 256:
                cache.clear()
            _, rl, _ = _runs(x, e)
            cache[e] = rl.reshape(-1)[:L]
        return cache[e]
    n_meters = 0
    for d in range(1, (L - 1) // 2 + 1):
        if not (x[:L - 2 * d] & x[d:L - d] & x[2 * d:]).any():
            continue
        M, rl, start = _runs(x, d)
        rows = M.shape[0]
        rr = np.arange(rows)[:, None]
        heads = M & (start == rr)
        k = np.where(heads, rl - 1, 0)
        ok = heads & (k >= ell)
        if not ok.any():
            continue
        sr, sc = np.nonzero(ok)
        s_pos = sr * d + sc
        ks = k[sr, sc]
        maximal = np.ones(len(s_pos), dtype=bool)
        for q in _primes(d):
            e = d // q
            maximal &= ~(runlen_flat(e)[s_pos] - 1 >= ks * q)
        if not maximal.any():
            continue
        w = np.zeros((rows, d))
        w[sr[maximal], sc[maximal]] = ks[maximal].astype(float) ** p
        n_meters += int(maximal.sum())
        member = np.where(M, w[np.clip(start, 0, None), np.arange(d)[None, :]], 0.0)
        W += member.reshape(-1)[:L]
        S = w.sum(axis=0)   # 列(位置 mod d)ごとの重みの和
        SW += np.tile(S, rows)[:L]
    return {o: float(W[o - o0]) for o in on}, SW, n_meters


# ---------------------------------------------------------------- まとめ

def _rank_pct(v):
    """平均の順位を 0〜1 にしたもの(同じ値は同じ順位)"""
    v = np.asarray(v, dtype=float)
    if len(v) < 2:
        return np.zeros(len(v))
    order = np.argsort(v, kind='mergesort')
    ranks = np.empty(len(v))
    ranks[order] = np.arange(len(v))
    for val in np.unique(v):
        idx = v == val
        ranks[idx] = ranks[idx].mean()
    return ranks / (len(v) - 1)


def _corr(a, b):
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    if len(a) < 3 or a.std() == 0 or b.std() == 0:
        return None
    return float(np.corrcoef(a, b)[0, 1])


def _num(x):
    return int(x) if float(x).is_integer() else round(float(x), 6)


def analyze(tpqn, notes, measures, details=None):
    """notes: musicxml.read の音符の辞書、details: {音符 ID: dict(dots, tuplet)}(musicxml.note_elements)。
    戻り値 dict: notes {音符 ID: 列の値(RHYTHM_COLS と sync_to)}、onsets [位置ごとの値]、grid(表示の拍節の格子)、
    spectral(IMA の spectral weight の格子)、syncopations、stats"""
    details = details or {}
    meter = Meter(tpqn, measures)
    ns = {i: n for i, n in notes.items() if n.get('kind', 'chord') == 'chord' and n.get('pitch') is not None}
    out = {i: {} for i in ns}
    # 1. 拍節の強さ
    for i, n in ns.items():
        w, name = meter.weight(n['stime'])
        out[i].update(metric_weight=w, metric_level=name)
    # 声部ごとの発音の並び
    streams = {}
    for i, n in ns.items():
        part = i.split('-')[0]
        streams.setdefault((part, n.get('staff', 1), n.get('voice', 0)), []).append(i)
    for key, ids in streams.items():
        onsets = sorted({ns[i]['stime'] for i in ids})
        nxt = {a: (onsets[k + 1] if k + 1 < len(onsets) else None) for k, a in enumerate(onsets)}
        prv = {a: (onsets[k - 1] if k > 0 else None) for k, a in enumerate(onsets)}
        maxdur = {}
        for i in ids:
            a = ns[i]['stime']
            maxdur[a] = max(maxdur.get(a, 0), ns[i]['dur_ticks'])
        for i in ids:
            n = ns[i]
            a, dur = n['stime'], n['dur_ticks']
            b = a + dur if nxt[a] is None else min(a + dur, nxt[a])
            # 2. シンコペーション
            s = meter.strongest(a, b)
            wn = out[i]['metric_weight']
            if s is not None and s[0] > wn:
                out[i].update(syncopation=s[0] - wn, sync_to=s[1])
            else:
                out[i].update(syncopation=0, sync_to=None)
            # 4. 音価・リズムの型
            ioi = (nxt[a] - a) if nxt[a] is not None else None
            pioi = (a - prv[a]) if prv[a] is not None else None
            out[i]['ioi_beats'] = _num(ioi / tpqn) if ioi else None
            out[i]['ioi_ratio'] = round(ioi / pioi, 4) if ioi and pioi else None
            pd = maxdur.get(prv[a]) if prv[a] is not None else None
            out[i]['dur_ratio_prev'] = round(dur / pd, 4) if pd and dur else None
            dt = details.get(i, {})
            out[i]['dots'] = dt.get('dots', 0)
            tp = dt.get('tuplet')
            out[i]['tuplet'] = f'{tp[0]}:{tp[1]}' if tp else ''
    # 3. IMA(全パートの発音)
    pos = sorted({n['stime'] for n in ns.values()})
    stats = dict(n_notes=len(ns), n_onsets=len(pos), ima_l=IMA_L, ima_p=IMA_P)
    spectral, grid_unit = [], None
    if len(pos) >= 3:
        g = 0
        for t in pos[1:]:
            g = math.gcd(g, t - pos[0])
        L = (pos[-1] - pos[0]) // g + 1
        grid_unit = g
        stats['ima_grid'] = L
        if L <= MAX_GRID:
            Wd, SW, nm = ima([(t - pos[0]) // g for t in pos])
            stats['local_meters'] = nm
            wmax = max(Wd.values()) or 1.0
            swmax = float(SW.max()) or 1.0
            w_of = {t: Wd[(t - pos[0]) // g] for t in pos}
            sw_of = {t: float(SW[(t - pos[0]) // g]) for t in pos}
            mw = [meter.weight(t)[0] for t in pos]
            rd = _rank_pct([w_of[t] for t in pos]) - _rank_pct(mw)
            rd_of = dict(zip(pos, rd))
            for i, n in ns.items():
                t = n['stime']
                out[i].update(ima_weight=round(w_of[t], 4), ima_spectral=round(sw_of[t], 4), ima_norm=round(w_of[t] / wmax, 4),
                              ima_rank_diff=round(float(rd_of[t]), 4))
            stats.update(ima_max=wmax, spectral_max=swmax,
                         corr_pearson=_corr(mw, [w_of[t] for t in pos]),
                         corr_spearman=_corr(_rank_pct(mw), _rank_pct([w_of[t] for t in pos])),
                         corr_spectral=_corr(mw, [sw_of[t] for t in pos]))
            step = max(1, L // 6000)   # 画面に送る spectral weight の格子(多ければ間引く)
            spectral = [[_num((pos[0] + k * g) / tpqn), round(float(SW[k]) / swmax, 4)] for k in range(0, L, step)]
        else:
            stats['ima_skipped'] = f'格子の点が多すぎます({L} > {MAX_GRID})'
    for i in ns:
        for c in ('ima_weight', 'ima_spectral', 'ima_norm', 'ima_rank_diff'):
            out[i].setdefault(c, None)
    # 位置ごと
    by_pos = {}
    for i, n in ns.items():
        by_pos.setdefault(n['stime'], []).append(i)
    onsets = []
    for t in pos:
        ids = sorted(by_pos[t])
        r = out[ids[0]]
        sy = max(out[i]['syncopation'] for i in ids)
        onsets.append(dict(q=_num(t / tpqn), w=r['metric_weight'], level=r['metric_level'], ima=r['ima_norm'],
                           ima_w=r['ima_weight'], sw=r['ima_spectral'], rank_diff=r['ima_rank_diff'], sync=sy, ids=ids))
    syncs = sorted((_num(ns[i]['stime'] / tpqn), _num(out[i]['sync_to'] / tpqn), out[i]['syncopation'], i,
                    _num((ns[i]['stime'] + ns[i]['dur_ticks']) / tpqn)) for i in ns if out[i]['syncopation'] > 0)
    # 集計: 段ごとの IMA の重み(0〜1)の平均と、シンコペーション
    by_level = {}
    for o in onsets:
        by_level.setdefault(o['level'], []).append(o)
    order = ['bar', 'group', 'beat', 'div1', 'div2', 'div3', 'div4', 'off']
    stats['by_level'] = [dict(level=k, name=LEVEL_JA[k], n=len(by_level[k]),
                              ima=(round(float(np.mean([o['ima'] for o in by_level[k] if o['ima'] is not None])), 4)
                                   if any(o['ima'] is not None for o in by_level[k]) else None),
                              sync=sum(1 for o in by_level[k] if o['sync'] > 0))
                         for k in order if k in by_level]
    stats['n_sync_notes'] = sum(1 for i in ns if out[i]['syncopation'] > 0)
    stats['n_sync_onsets'] = sum(1 for o in onsets if o['sync'] > 0)
    stats['sync_strength'] = {str(s): sum(1 for i in ns if out[i]['syncopation'] == s)
                              for s in sorted({out[i]['syncopation'] for i in ns if out[i]['syncopation'] > 0})}
    grid = [[_num(t / tpqn), w, name] for t, w, name in meter.grid_points('div1')]
    return dict(notes=out, onsets=onsets, grid=grid, spectral=spectral, syncopations=syncs, stats=stats,
                grid_unit=_num(grid_unit / tpqn) if grid_unit else None)


@functools.lru_cache(maxsize=8)
def _analyze_cached(path, mtime):
    tpqn, notes, _, measures = musicxml.read(path)
    _, els = musicxml.note_elements(path)
    details = {e['note_id']: e for e in els}
    return analyze(tpqn, notes, measures, details)


def analyze_xml(path):
    """楽譜のファイル -> analyze の結果(同じファイル・更新時刻は覚えておく。呼ぶ側は書き換えないこと)"""
    path = os.path.abspath(path)
    return _analyze_cached(path, os.path.getmtime(path))


def note_columns(path):
    """{音符 ID: {RHYTHM_COLS の列: 値}}(note_table の列)"""
    r = analyze_xml(path)
    return {i: {c: v.get(c) for c in RHYTHM_COLS} for i, v in r['notes'].items()}
