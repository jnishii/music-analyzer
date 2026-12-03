"""楽譜分析: フレーズ(句)の境界

入力は MusicXML の音符と小節(music_io.musicxml.read)と、終止の候補(harmony.py が作る)。
結果は句の頭の位置(tick)の並び。harmony.py の終止の判定は、句の終わりにある候補だけを終止とする。

方法(規則と少数の重みで、学習はしない)
1. 旋律: 上段(staff 1)の「上の輪郭」。各打鍵の位置で上段の最も高い音のうち、それより前から鳴っている上段の音より
   低くないもの(伸ばした旋律の下で動く内声を除く)。上段が 1 小節以上休む所は、すべての段の上の輪郭で埋める
2. 句の頭の候補: 旋律の音の始まり。各候補の点数は次の手がかりの重みつきの和
   - 休み: 前の旋律の音の終わりから、この音までの間(1 拍で 1)
   - 間隔: 前の旋律の音からこの音までの打鍵の間隔が、その前と後の間隔のどちらよりも長いこと(短い方との比が 4 倍で 1)
   - 跳躍: 前の旋律の音からの大きな跳躍(完全 4 度を超えると増え、短 7 度で 1)
   - フェルマータ: 前の旋律の音にフェルマータ
   - 全体の休み: どの声部も鳴っていない間のあと
   - 終止: 終止の候補の到着の後 1 小節と 1 拍以内(候補の点数に比例。到着と同じ位置は半分)
   - 拍節: 小節の頭(1)か、小節の頭の直前の 1 拍の中(弱起、0.5)
   - 繰り返し: 曲の頭の旋律の形(4 つの音程とリズム、小節の中の位置)がそのまま戻る(4 小節に 1 回より多く戻る形は使わない)
3. 句の分け方: 「候補の点数 - 境界 1 つの罰」と「句の長さの罰(2・4・8・16 小節から遠いほど大きい。1.5 小節より短い句は大きく)」の
   和が最大になる分け方を、動的計画法で選ぶ
"""
import math

import numpy as np

# 重み(調整は bet-snt008-2 だけで行った。docs/score_analysis_evaluation.md)
P = dict(rest=1.0, ioi=1.0, leap=0.3, fermata=1.5, silence=0.5, cadence=1.5, meter=0.5, repeat=1.0, motif=4,
         boundary=1.5, length=2.0, short=2.0, max_bars=32)


def _beat(m, tpqn):
    """小節の拍の長さ(tick)。複合拍子は付点四分音符、x/2 拍子は二分音符"""
    if m['beat_type'] >= 8 and m['beats'] % 3 == 0:
        return tpqn * 3 // 2
    return tpqn * 4 // m['beat_type']


def skyline(notes, staff=1):
    """上の輪郭: [(始まり, 終わり, 音高, フェルマータか)]。staff が None ならすべての段。
    notes: 装飾音を除いた音符(stime, dur_ticks, pitch, staff, ornament)"""
    upper = sorted((n for n in notes if (staff is None or n['staff'] == staff) and n['pitch'] is not None),
                   key=lambda n: (n['stime'], -n['pitch']))
    out, sounding = [], []   # sounding: (終わり, 音高) 前から鳴っている音
    i = 0
    while i < len(upper):
        t = upper[i]['stime']
        j = i
        while j < len(upper) and upper[j]['stime'] == t:
            j += 1
        top = upper[i]
        sounding = [s for s in sounding if s[0] > t]
        if not sounding or top['pitch'] >= max(p for _, p in sounding):
            out.append((t, t + max(top['dur_ticks'], 1), top['pitch'], 'Fer' in (top.get('ornament') or '')))
        sounding += [(n['stime'] + max(n['dur_ticks'], 1), n['pitch']) for n in upper[i:j]]
        i = j
    return out


def melody(notes, gap):
    """旋律: 上段の上の輪郭。上段が gap(tick)以上休む所は、すべての段の上の輪郭で埋める(旋律が下段に移る所)"""
    top = skyline(notes, 1)
    if not top:
        return skyline(notes, None)
    every = skyline(notes, None)
    out = list(top)
    edges = [(-math.inf, top[0][0])] + [(a[1], b[0]) for a, b in zip(top, top[1:])] + [(top[-1][1], math.inf)]
    for lo, hi in edges:
        if hi - lo >= gap:
            out += [m for m in every if lo < m[0] < hi]
    return sorted(out)


def _measure_at(measures, starts, t):
    return measures[max(0, int(np.searchsorted(starts, t, 'right')) - 1)]


def candidates(tpqn, notes, measures, cadences=(), p=P):
    """句の頭の候補: [(位置(tick), 点数, 手がかりの内訳 dict)]。
    cadences: 終止の候補 [(到着の位置(tick), 強さ 0〜1)]"""
    bar_med = int(np.median([m['length'] for m in measures]))
    mel = melody(notes, bar_med)
    if len(mel) < 2:
        return []
    starts = np.array([m['start'] for m in measures])
    by_on = sorted(notes, key=lambda n: n['stime'])
    on_all = np.array([n['stime'] for n in by_on])
    reach = np.maximum.accumulate([n['stime'] + max(n['dur_ticks'], 1) for n in by_on])   # それまでに始まった音の最も遅い終わり
    iois = np.diff([m[0] for m in mel]).astype(float)

    def motif(k):
        """k 番目の音から始まる旋律の形(音程とリズムと小節の中の位置。移高しても同じ)"""
        if k + p['motif'] >= len(mel):
            return None
        m = _measure_at(measures, starts, mel[k][0])
        full = tpqn * 4 * m['beats'] // m['beat_type']
        return (mel[k][0] - m['start'] + max(0, full - m['length']),) + tuple(
            (mel[i + 1][2] - mel[i][2], mel[i + 1][0] - mel[i][0]) for i in range(k, k + p['motif']))
    opening = motif(0)
    repeats = {k for k in range(1, len(mel)) if opening is not None and motif(k) == opening}
    if len(repeats) > len(measures) / 4:
        repeats = set()   # どこにでもある形(同じ音の連続など)は手がかりにしない
    out = []
    for k in range(1, len(mel)):
        t, prev = mel[k][0], mel[k - 1]
        m = _measure_at(measures, starts, t)
        beat = _beat(m, tpqn)
        bar_len = tpqn * 4 * m['beats'] // m['beat_type']
        f = {}
        f['rest'] = min(max(0, t - prev[1]) / beat, 1.0)
        # 前の音が、その前後の打鍵の間隔のどちらよりも長い(間隔の山)
        r = min(iois[k - 1] / iois[k - 2] if k >= 2 else 4.0, iois[k - 1] / iois[k] if k < len(iois) else 4.0)
        f['ioi'] = float(np.clip(math.log2(r) / 2, 0, 1)) if r > 0 else 0.0
        f['leap'] = float(np.clip((abs(mel[k][2] - prev[2]) - 5) / 7, 0, 1))
        f['fermata'] = 1.0 if prev[3] else 0.0
        # 全体の休み: t より前に始まった音がすべて、t より前に終わっている
        i = int(np.searchsorted(on_all, t, 'left'))
        f['silence'] = 1.0 if i > 0 and reach[i - 1] < t else 0.0
        # 終止の到着の後(到着と同じ位置は、句の終わりと次の句の頭が重なる場合として半分)
        f['cadence'] = max([s for a, s in cadences if a < t <= a + bar_len + beat] +
                           [s / 2 for a, s in cadences if a == t], default=0.0)
        # 拍節: 弱起の小節は小節の終わりにそろえる
        off = t - m['start'] + max(0, bar_len - m['length'])
        nxt = m['start'] + m['length']
        f['meter'] = 1.0 if off == 0 else 0.5 if nxt - t <= beat else 0.0
        # 曲の頭の旋律の形がそのまま戻る
        f['repeat'] = 1.0 if k in repeats else 0.0
        score = sum(p[k_] * v for k_, v in f.items())
        out.append((t, score, f))
    return out


def boundaries(tpqn, notes, measures, cadences=(), p=P):
    """句の頭の位置(tick)の並び。最初の要素は曲の最初の音の位置"""
    notes = [n for n in notes if n.get('kind', 'chord') == 'chord' and n['pitch'] is not None]
    if not notes:
        return [measures[0]['start']] if measures else [0]
    first = min(n['stime'] for n in notes)
    cands = [c for c in candidates(tpqn, notes, measures, cadences, p) if c[0] > first]
    end = measures[-1]['start'] + measures[-1]['length']
    starts = np.array([m['start'] for m in measures])

    def bars(a, b):
        """a から b までの小節の数(小節の長さの違いを考えて)"""
        x = 0.0
        for i in range(max(0, int(np.searchsorted(starts, a, 'right')) - 1), len(measures)):
            m = measures[i]
            lo, hi = max(a, m['start']), min(b, m['start'] + m['length'])
            if hi <= lo:
                if m['start'] >= b:
                    break
                continue
            x += (hi - lo) / (tpqn * 4 * m['beats'] / m['beat_type'])
        return x

    def length_cost(L, last=False):
        if L <= 0:
            return 1e9
        dev = min(abs(math.log2(L / n)) for n in (2, 4, 8, 16))
        c = p['length'] * dev
        if L < 1.5 and not last:
            c += p['short']
        return c

    pos = [first] + [c[0] for c in cands]
    gain = [0.0] + [c[1] - p['boundary'] for c in cands]
    bar_at = [bars(first, x) for x in pos]   # 曲頭からの小節の数
    n = len(pos)
    best = np.full(n, -1e18)
    back = np.zeros(n, int)
    best[0] = 0.0
    for j in range(1, n):
        for i in range(j - 1, -1, -1):
            L = bar_at[j] - bar_at[i]
            if L > p['max_bars'] and i < j - 1:
                break   # 長すぎる句は考えない(すぐ前の候補だけは、長くても考える)
            v = best[i] + gain[j] - length_cost(L)
            if v > best[j]:
                best[j], back[j] = v, i
    total_end = bars(first, end)
    fin, arg = -1e18, 0
    for i in range(n):
        L = total_end - bar_at[i]
        if L > p['max_bars'] and i < n - 1:
            continue
        v = best[i] - length_cost(L, last=True) * 0.5
        if v > fin:
            fin, arg = v, i
    path = [arg]
    while path[-1] != 0:
        path.append(back[path[-1]])
    return [pos[i] for i in reversed(path)]
