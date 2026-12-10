"""楽譜分析: 局所の調・和声(ローマ数字・機能)・終止・句の境界(phrase.py)

入力は MusicXML(music_io.musicxml.read)。結果は「楽譜の位置(四分音符) -> 調・和音」の区間の並び(Harmony)。
人が読める・直せる TSV に保存でき、そのファイルがあれば自動分析より優先して使う(load_or_analyze)。

方法(すべて規則と少数の重みで、学習はしない)
1. 区切り: 拍の格子。x/4・x/2 拍子は四分音符、x/8 拍子は八分音符ごと(小節の頭で切り直す)。
   各区切りの「強さ」: 小節の頭 3 / 強い拍(4/4 の 3 拍目、2/2 の 2 拍目、複合拍子の付点四分の頭) 2 / 拍 1 / 拍の中 0
2. 音高クラスの重み: 区切りの中で鳴っている長さの割合に、区切りの頭で打つ音 x1.5・途中で打つ短い音(区切りの半分未満)x0.6・
   前から伸びている音 x0.7 を掛ける。非和声音(経過音・刺繍音)は、拍の中で短く鳴ることが多いので軽くなる。
   非和声音を一つずつ判定はしない(倚音・掛留のように拍の頭で長く鳴る非和声音は誤りの元になる)
3. 調: 区切りの前後(三角の窓、半幅は小節の長さの 2 倍、少なくとも 6 拍)の音高クラスと、Temperley(Kostka-Payne)の
   長調・短調のプロファイルとの相関。24 の調の Viterbi で、転調に罰(五度圏で遠いほど大きい)を与えて滑らかにする。
   その時点の調号と同じ音階の調(長調と平行短調)を少し優先する
4. 和音: 8 種の型(長・短・減三和音、属七・短七・半減七・減七・長七)x 12 の根音を、区切りごとに
   「和音の音の重み - 0.6 x 和音の外の音の重み - 欠けた音の罰 + 最低音が根音なら加点 + その調で全音階的なら加点」で採点し、
   Viterbi で滑らかにする(和音の変わり目は弱い位置ほど罰が大きい)。最低音(区切りの頭で鳴っている最も低い音)で転回形を決める
5. ローマ数字: 調の主音からの根音の音程と和音の型から。全音階の外の和音は、副次ドミナント(V/x, viio/x)か、
   b/# 付きの数字(bII, bVI など)にする。機能: I, iii, vi(短調では III, VI)が T、ii, IV(iv), bII が S、
   V, vii が D、副次ドミナントは D。終止の 6-4(I64 の次が同じ最低音の V)は D
6. 終止(PAC 完全終止 / IAC 不完全終止 / HC 半終止 / DC 偽終止): 和音の進行(V(7) -> I、V(7) -> vi、V で止まる)に、
   句の終わりらしさの点数(小節の頭か強い拍・到着した和音が 1 拍以上続く・上段の音が 1 拍以上伸びるか次の音まで間がある・
   前に S の和音か終止の 6-4)を足したものを終止の候補とする。PAC は V も I も基本形で、到着の最高音が主音のもの
   既定(T31 の決め方): しきい値を超えた候補を前から採り、終止の直後 2 拍以内の終止は数えない
7. 句(T32、phrase.py): 終止の候補も手がかりの一つにして句の頭を求める。
   P['cad_phrase'] = True にすると、終止を句の終わり(次の句の頭の前 1 小節と 1 拍)にある候補のうち点数の余裕が最も大きいもの
   1 つだけにする(しきい値は 1 点ゆるめる。句の途中の V -> I は終止にしない。次の句の頭にちょうど到着する V -> I は、
   ほかに候補がないときだけ採る)。ただし TEST では T31 の決め方より悪かったので、既定にはしていない
   (docs/score_analysis/evaluation.md)
"""
import collections
import copy
import os
import threading

import numpy as np

from music_io import analysis_tsv as _tsv
from music_io import audio, musicxml
# TSV の読み書きと Harmony の入れ物は music_io/analysis_tsv.py(T38)。これまでの名前で使えるように、ここにも並べる
from music_io.analysis_tsv import (  # noqa: F401
    AUTO_LINE, COLUMNS, DEFAULT_DIR, EDITED_LINE, FUNCTION_MAJOR, FUNCTION_MINOR, HEADER, KEY_NAMES, MAJOR_NAMES,
    MINOR_NAMES, PC_NAMES, SYMBOL, Harmony, _body, _expert_of, _fmt_num, _sha1, _split, from_rows,
    function_of, is_edited, key_name, parse_key, read, to_text, write)
from score_analysis import phrase



def default_path(xml_path, out_dir=None):
    """既定の置き場所: <out_dir>/<楽譜のファイル名(拡張子なし)>.harmony.tsv(out_dir の既定は harmony.DEFAULT_DIR)"""
    return _tsv.default_path(xml_path, out_dir or DEFAULT_DIR)


# Temperley(2001)の Kostka-Payne のプロファイル
PROFILE_MAJOR = np.array([0.748, 0.060, 0.488, 0.082, 0.670, 0.460, 0.096, 0.715, 0.104, 0.366, 0.057, 0.400])
PROFILE_MINOR = np.array([0.712, 0.084, 0.474, 0.618, 0.049, 0.460, 0.105, 0.747, 0.404, 0.067, 0.133, 0.330])

# 和音の型: 根音からの音程
CHORD_TYPES = {'M': (0, 4, 7), 'm': (0, 3, 7), 'o': (0, 3, 6), 'Mm7': (0, 4, 7, 10), 'mm7': (0, 3, 7, 10),
               'ø7': (0, 3, 6, 10), 'o7': (0, 3, 6, 9), 'MM7': (0, 4, 7, 11)}
SCALE_MAJOR = (0, 2, 4, 5, 7, 9, 11)
SCALE_MINOR = (0, 2, 3, 5, 7, 8, 9, 10, 11)   # 自然・和声・旋律的短音階を合わせたもの
DEGREE_MAJOR = {0: 'I', 2: 'II', 4: 'III', 5: 'IV', 7: 'V', 9: 'VI', 11: 'VII'}
DEGREE_MINOR = {0: 'I', 2: 'II', 3: 'III', 5: 'IV', 7: 'V', 8: 'VI', 10: 'VII', 11: 'VII'}
CHROMATIC_MAJOR = {1: 'bII', 3: 'bIII', 6: '#IV', 8: 'bVI', 10: 'bVII'}
CHROMATIC_MINOR = {1: 'bII', 4: '#III', 6: '#IV', 9: '#VI'}

# 重み(調整は bet-snt008-2 とインヴェンション1番の目視だけで行った。docs/score_analysis/evaluation.md)
P = dict(key_scale=12.0, key_change=8.0, key_dist=1.0, key_sig=0.05,
         outside=0.6, miss_root=0.3, miss_third=0.2, miss_fifth=0.05, seventh=0.15, bass_root=0.15, bass_tone=0.05,
         diatonic=0.12, applied=0.06, change=(0.35, 0.2, 0.08, 0.02), fifth_down=0.04,
         cad_auth=3, cad_half=5, cad_dec=4, cad_phrase=False, cad_relax=1)


# ---------------------------------------------------------------- 区切りと音高クラス

def _beat_grid(tpqn, measures):
    """区切りのリスト: (開始tick, 終了tick, 小節の番号, 強さ)。強さ 3 小節の頭 / 2 強い拍 / 1 拍 / 0 拍の中"""
    grid = []
    for m in measures:
        bt, b = m['beat_type'], m['beats']
        unit = tpqn if bt <= 2 else tpqn // 2   # x/2 は四分音符、それ以外は八分音符
        compound = bt >= 8 and b % 3 == 0
        bar_len = tpqn * 4 * b // bt
        t = m['start']
        while t < m['start'] + m['length']:
            e = min(t + unit, m['start'] + m['length'])
            # 小節の中の位置(弱起の小節は、小節の終わりにそろえる)
            off = t - m['start'] + max(0, bar_len - m['length'])
            if off == 0:
                s = 3
            elif compound and off % (tpqn * 3 // 2) == 0:
                s = 2 if b >= 6 else 1
            elif not compound and bt <= 4 and b == 4 and off == bar_len // 2:
                s = 2
            elif not compound and bt == 2 and off % tpqn == 0:
                s = 2 if off == bar_len // 2 else 1
            elif not compound and off % tpqn == 0:
                s = 1
            else:
                s = 0
            grid.append((t, e, m['number'], s))
            t = e
    return grid


def _pc_weights(grid, notes):
    """区切りごとの音高クラスの重み (n, 12) と最低音(区切りの頭で鳴っている最も低い音、なければ区切りの中の最も低い音)"""
    starts = np.array([g[0] for g in grid])
    ends = np.array([g[1] for g in grid])
    W = np.zeros((len(grid), 12))
    bass = [None] * len(grid)
    for n in notes:
        on, off, p = n['stime'], n['stime'] + max(n['dur_ticks'], 1), n['pitch']
        i0 = max(0, np.searchsorted(ends, on, 'right'))
        for i in range(i0, len(grid)):
            s, e = starts[i], ends[i]
            if s >= off:
                break
            ov = min(e, off) - max(s, on)
            if ov <= 0:
                continue
            if on == s:
                f = 1.5
            elif on > s:
                f = 0.6 if (off - on) * 2 < (e - s) else 1.0
            else:
                f = 0.7
            W[i, p % 12] += ov / (e - s) * f
            # 最低音: 区切りの頭で鳴っている音を優先(区切りの途中で始まる音は、頭で何も鳴っていないときだけ)
            key = (0 if on <= s else 1, p)
            if bass[i] is None or key < bass[i]:
                bass[i] = key
    return W, [b[1] if b else None for b in bass]


# ---------------------------------------------------------------- 調

def _fifths_dist(a, b):
    """24 の調(0-11 長調, 12-23 短調)の間の距離。短調は平行長調に読み替えて五度圏で数え、長短が違えば 1 足す"""
    ta = a % 12 if a < 12 else (a + 3) % 12
    tb = b % 12 if b < 12 else (b + 3) % 12
    d = (ta - tb) * 7 % 12
    d = min(d, 12 - d)
    return d + (0 if (a < 12) == (b < 12) else 1) - (1 if ta == tb and a != b else 0)


def _viterbi(E, T):
    """E: (n, k) の得点(大きいほどよい), T: (k, k) の遷移の罰(transition[i->j])。最もよい列を返す"""
    n, k = E.shape
    score = E[0].copy()
    back = np.zeros((n, k), int)
    for i in range(1, n):
        cand = score[:, None] - T
        back[i] = cand.argmax(0)
        score = cand.max(0) + E[i]
    path = [int(score.argmax())]
    for i in range(n - 1, 0, -1):
        path.append(int(back[i, path[-1]]))
    return path[::-1]


def _keys(grid, W, measures, tpqn, p=P):
    centers = np.array([(g[0] + g[1]) / 2 for g in grid]) / tpqn
    mlen = np.median([m['length'] for m in measures]) / tpqn
    half = max(6.0, 2 * mlen)
    prof = np.array([np.roll(PROFILE_MAJOR, k) for k in range(12)] + [np.roll(PROFILE_MINOR, k) for k in range(12)])
    prof = (prof - prof.mean(1, keepdims=True)) / prof.std(1, keepdims=True)
    fifths_at = {m['number']: m['fifths'] for m in measures}
    E = np.zeros((len(grid), 24))
    for i, c in enumerate(centers):
        w = np.clip(1 - np.abs(centers - c) / half, 0, None)
        h = w @ W
        if h.std() > 0:
            E[i] = (prof @ ((h - h.mean()) / h.std())) / 12 * p['key_scale']
        # 調号と同じ音階の調(長調 fifths*7、平行短調)を少し優先
        f = fifths_at[grid[i][2]]
        maj = f * 7 % 12
        E[i, maj] += p['key_sig'] * p['key_scale']
        E[i, 12 + (maj + 9) % 12] += p['key_sig'] * p['key_scale']
    T = np.array([[0.0 if a == b else p['key_change'] + p['key_dist'] * _fifths_dist(a, b) for b in range(24)]
                  for a in range(24)])
    return [(k % 12, k >= 12) for k in _viterbi(E, T)]


# ---------------------------------------------------------------- 和音

LABELS = [(r, q) for q in CHORD_TYPES for r in range(12)]


def _chord_pcs(r, q):
    return {(r + i) % 12 for i in CHORD_TYPES[q]}


def _diatonic(r, q, tonic, minor):
    scale = {(tonic + i) % 12 for i in (SCALE_MINOR if minor else SCALE_MAJOR)}
    return _chord_pcs(r, q) <= scale


def _applied_target(r, q, tonic, minor):
    """副次ドミナントなら、解決先の音度の音程(主音から)。でなければ None"""
    deg = DEGREE_MINOR if minor else DEGREE_MAJOR
    if q in ('M', 'Mm7'):
        t = (r + 5 - tonic) % 12
    elif q in ('o', 'o7', 'ø7'):
        t = (r + 1 - tonic) % 12
    else:
        return None
    if t == 0 or t not in deg:
        return None
    if minor and t in (10, 11):   # 短調の VII は自然短音階の音(V/VII = IV の和音にしない)
        return None
    # 解決先が減三和音になる音度(長調 vii、短調 ii)は除く
    if (not minor and t == 11) or (minor and t == 2):
        return None
    return t


def _chords(grid, W, bass, keys, p=P):
    n = len(grid)
    tot = W.sum(1, keepdims=True)
    Wn = np.divide(W, tot, out=np.zeros_like(W), where=tot > 0)
    E = np.zeros((n, len(LABELS)))
    # 調ごとの加点(全音階的な和音・副次ドミナント)
    bonus = {k: [p['diatonic'] if _diatonic(r, q, *k) else p['applied'] if _applied_target(r, q, *k) is not None else 0.0
                 for r, q in LABELS] for k in set(keys)}
    for j, (r, q) in enumerate(LABELS):
        iv = CHORD_TYPES[q]
        mask = np.zeros(12, bool)
        for x in iv:
            mask[(r + x) % 12] = True
        inside = Wn[:, mask].sum(1)
        e = inside - p['outside'] * (1 - inside)
        e -= p['miss_root'] * (Wn[:, r] == 0)
        e -= p['miss_third'] * (Wn[:, (r + iv[1]) % 12] == 0)
        e -= p['miss_fifth'] * (Wn[:, (r + iv[2]) % 12] == 0)
        if len(iv) == 4:
            e -= p['seventh'] + 0.3 * (Wn[:, (r + iv[3]) % 12] == 0)
        for i in range(n):
            if bass[i] is not None:
                if bass[i] % 12 == r:
                    e[i] += p['bass_root']
                elif mask[bass[i] % 12]:
                    e[i] += p['bass_tone']
            e[i] += bonus[keys[i]][j]
        e[tot[:, 0] == 0] = 0
        E[:, j] = e
    # 遷移: 変わり目の罰は「変わった先の区切り」の強さで決まる。根音が 5 度下がる進行(V -> I など)は罰を減らす
    k = len(LABELS)
    roots = np.array([r for r, _ in LABELS])
    fifth_down = ((roots[None, :] - roots[:, None]) % 12 == 5)
    eye = np.eye(k, dtype=bool)
    score = E[0].copy()
    back = np.zeros((n, k), int)
    for i in range(1, n):
        T = np.full((k, k), p['change'][grid[i][3]]) - p['fifth_down'] * fifth_down
        T[eye] = 0
        cand = score[:, None] - T
        back[i] = cand.argmax(0)
        score = cand.max(0) + E[i]
    path = [int(score.argmax())]
    for i in range(n - 1, 0, -1):
        path.append(int(back[i, path[-1]]))
    path = path[::-1]
    return [LABELS[j] for j in path], tot[:, 0] > 0


def roman_numeral(r, q, bass, tonic, minor):
    """(ローマ数字, 機能)。bass は最低音の音高クラス(None なら基本形)"""
    d = (r - tonic) % 12
    seventh = len(CHORD_TYPES[q]) == 4
    inv = 0
    if bass is not None:
        b = (bass - r) % 12
        inv = {0: 0, 3: 1, 4: 1, 6: 2, 7: 2, 9: 3, 10: 3, 11: 3}.get(b, 0)
    fig = (['7', '65', '43', '42'] if seventh else ['', '6', '64', ''])[inv]
    qual = {'o': 'o', 'o7': 'o', 'ø7': 'ø', 'MM7': 'M'}.get(q, '')
    lower = q in ('m', 'o', 'mm7', 'ø7', 'o7')

    def num(base):
        if lower:
            i = len(base) - len(base.lstrip('b#'))
            return base[:i] + base[i:].lower()
        return base

    deg = DEGREE_MINOR if minor else DEGREE_MAJOR
    fn = FUNCTION_MINOR if minor else FUNCTION_MAJOR
    if _diatonic(r, q, tonic, minor) and d in deg:
        return num(deg[d]) + qual + fig, fn[d]
    t = _applied_target(r, q, tonic, minor)
    if t is not None:
        base = 'V' if q in ('M', 'Mm7') else 'vii'
        tr = deg[t]
        # 解決先の三和音の型(全音階の三和音: 長調 I ii iii IV V vi、短調 i III iv V VI)
        tminor = (t in (2, 4, 9)) if not minor else (t in (0, 5))
        tr = tr.lower() if tminor else tr
        return base + qual + fig + '/' + tr, 'D'
    chrom = (CHROMATIC_MINOR if minor else CHROMATIC_MAJOR).get(d) or deg.get(d) or '?'
    return num(chrom) + qual + fig, fn.get(d, '')



# ---------------------------------------------------------------- 終止

def _top_at(notes, t, staff=1):
    """位置 t で上段に始まる音のうち最も高い音(なければ t で鳴っている最も高い音)"""
    on = [n for n in notes if n['stime'] == t and n['staff'] == staff] or \
         [n for n in notes if n['stime'] == t] or \
         [n for n in notes if n['stime'] < t < n['stime'] + n['dur_ticks']]
    return max(on, key=lambda n: n['pitch']) if on else None


def _stop_after(notes, t, beat):
    """位置 t の後、上段で 1 拍以上の音が伸びるか、次の上段の音の始まりまで 1 拍以上あく"""
    top = _top_at(notes, t)
    if top is not None and top['dur_ticks'] >= beat:
        return True
    later = [n['stime'] for n in notes if n['staff'] == 1 and n['stime'] > t]
    return not later or min(later) - t >= beat


def _cadence_candidates(segs, notes, tpqn, p=P):
    """終止の候補: [dict(j=印を付ける区間の番号, kind, pts=句の終わりらしさの点数, thr=しきい値, at=到着(tick),
    beat, bar=小節の長さ(tick), half=半終止か)]。一つの区間に、完全・不完全・偽終止の候補と半終止の候補が 1 つずつまで"""
    out = []
    for j in range(1, len(segs)):
        a, b = segs[j - 1], segs[j]
        if b['chord'] is None or a['chord'] is None:
            continue
        tonic, minor = b['key']   # 前の和音も到着の調で見る(転調の境目が 1 拍ずれても終止を拾えるように)
        ra, qa = a['chord']
        rb, qb = b['chord']
        beat = tpqn * {'dotted': 3, 'half': 4}.get(b['beat_unit'], 2) // 2
        dom_a = (ra - tonic) % 12 == 7 and qa in ('M', 'Mm7')
        lt_a = (ra - tonic) % 12 == 11 and qa in ('o', 'o7', 'ø7')
        # 終止の 6-4 が同じ拍の中で V に解決して、区切りの上では I64 -> I に見えるもの(V を含むとみなす)
        c64_a = (ra - tonic) % 12 == 0 and a['bass'] == (tonic + 7) % 12 and a['strength'] >= 1
        tonic_b = (rb - tonic) % 12 == 0 and qb == ('m' if minor else 'M') and b['bass'] == tonic
        # 主音の最低音の上で V(7) の音が掛留・倚音として鳴り、同じ小節の中で I に解決するもの(I(974) など)は、
        # V(7) の位置を到着とみなす
        nxt = segs[j + 1] if j + 1 < len(segs) else None
        susp = (dom_a and (rb - tonic) % 12 == 7 and qb in ('M', 'Mm7') and b['bass'] == tonic and a['bass'] != tonic
                and b['strength'] >= 2 and nxt is not None and nxt['chord'] is not None and nxt['key'] == b['key']
                and (nxt['chord'][0] - tonic) % 12 == 0 and nxt['bass'] == tonic)
        end_b = nxt['end'] if susp else b['end']
        pts = {3: 2, 2: 1}.get(b['strength'], 0)
        pts += 1 if end_b - b['start'] >= beat else 0
        pts += 2 if _stop_after(notes, b['start'], beat) else 0
        before = segs[j - 2] if j >= 2 else None
        if before is not None and before['function'] == 'S' or a['cad64']:
            pts += 1
        # 弱い拍の短い V から入るもの(句の頭の弱起に多い)は、句の境界の手がかりとしては弱くする
        common = dict(beat=beat, bar=b['bar_len'], upbeat=a['end'] - a['start'] < beat and a['strength'] == 0 and not a['cad64'])
        if (dom_a or lt_a or c64_a) and (tonic_b or susp):
            top = _top_at(notes, nxt['start'] if susp else b['start'])
            if (dom_a or c64_a) and a['bass'] == ra and top is not None and top['pitch'] % 12 == tonic:
                kind = 'PAC'
            else:
                kind = 'IAC'
            out.append(dict(j=j, kind=kind, pts=pts, thr=p['cad_auth'], at=b['start'], half=False, **common))
        elif dom_a and (rb - tonic) % 12 == (8 if minor else 9) and qb in ('M', 'm'):
            out.append(dict(j=j, kind='DC', pts=pts, thr=p['cad_dec'], at=b['start'], half=False, **common))
        # 半終止: V(三和音、基本形)で止まる。終止の 6-4 から入るときは 6-4 の位置を到着とする
        dom_b = (rb - tonic) % 12 == 7 and qb == 'M' and b['bass'] == rb
        if dom_b:
            arr = j - 1 if a['cad64'] else j
            hp = {3: 2, 2: 1}.get(segs[arr]['strength'], 0)
            hp += 1 if b['end'] - segs[arr]['start'] >= 2 * beat else 0
            hp += 2 if _stop_after(notes, b['start'], beat) else 0
            if nxt is None or nxt['chord'] is None or nxt['function'] == 'T' or nxt['key'] != b['key']:
                hp += 1
            if before is not None and before['function'] == 'S' or a['cad64']:
                hp += 1
            out.append(dict(j=arr, kind='HC', pts=hp, thr=p['cad_half'], at=segs[arr]['start'], half=True,
                            beat=beat, bar=b['bar_len'], after=j))
    return out


def _select_t31(segs, cands):
    """T31 の決め方(句の境界を使わない): しきい値を超えた候補を前から採り、終止の直後(2 拍以内)の終止は数えない"""
    by_j = {}
    for c in cands:
        by_j.setdefault(c.get('after', c['j']), []).append(c)
    for j in sorted(by_j):
        b = segs[j]
        auth = [c for c in by_j[j] if not c['half']]
        beat = by_j[j][0]['beat']
        last = max((s for s in segs[:j] if s['cadence']), key=lambda s: s['start'], default=None)
        if last is not None and b['start'] - last['start'] <= 2 * beat:
            continue   # 終止の直後(2 拍以内)の終止は、同じ終止の続きとみなす
        if auth and auth[0]['pts'] >= auth[0]['thr']:
            b['cadence'] = auth[0]['kind']
            continue
        for c in by_j[j]:
            if c['half'] and c['pts'] >= c['thr']:
                segs[c['j']]['cadence'] = 'HC'


def _select_by_phrase(segs, cands, bounds, end, p=P):
    """句の終わりにある候補だけを終止とする。句の頭 s(と曲の終わり)ごとに、到着が s の前 1 小節と 1 拍
    (曲の終わりは 2 小節)の中で、前の句の頭より後の候補のうち、しきい値 - cad_relax を超えて点数の余裕が最も大きいもの
    (同じなら後のもの)を 1 つ採る。
    句の頭にちょうど到着する V -> I(句の終わりと次の句の頭が重なる)は、ほかに候補がないときだけ採る
    (V で止まって次の句が I で始まるときは、その前の V の半終止を採るように)"""
    ends = list(bounds[1:]) + [end]
    for k, s in enumerate(ends):
        lo = bounds[k]
        last = k == len(ends) - 1
        zone = [c for c in cands if lo < c['at'] <= s and s - c['at'] <= (2 * c['bar'] if last else c['bar'] + c['beat'])
                and c['pts'] >= c['thr'] - p['cad_relax'] and (c['at'] < s or not c['half'])]
        zone = [c for c in zone if c['at'] < s] or zone
        if zone:
            c = max(zone, key=lambda c: (c['pts'] - c['thr'], c['at']))
            segs[c['j']]['cadence'] = c['kind']


def _cadence_cues(cands):
    """句の境界の手がかりとしての終止の候補: [(到着(tick), 強さ 0〜1)]"""
    return [(c['at'], min(1.0, max(0.0, (c['pts'] - c['thr'] + 2) / 4)) * (0.5 if c.get('upbeat') else 1.0)) for c in cands]


# ---------------------------------------------------------------- 全体



def analyze_score(tpqn, notes, measures, p=P):
    """自動分析。notes: musicxml.read の音符の辞書の値(装飾音は除く)、measures: musicxml.read の小節"""
    notes = [n for n in notes if n.get('kind', 'chord') == 'chord' and n['pitch'] is not None]
    seen, uniq = set(), []
    for n in notes:   # 共有音(同じ時刻・同じ音高)は 1 つに
        if (n['stime'], n['pitch']) not in seen:
            seen.add((n['stime'], n['pitch']))
            uniq.append(n)
    notes = uniq
    if tpqn % 2:
        # 八分音符・付点四分音符の位置を整数の tick で表せるように、時刻を 2 倍にする(Harmony は四分音符で答えるので外からは同じ)
        notes = [dict(n, stime=n['stime'] * 2, dur_ticks=n['dur_ticks'] * 2) for n in notes]
        measures = [dict(m, start=m['start'] * 2, length=m['length'] * 2) for m in measures]
        tpqn *= 2
    grid = _beat_grid(tpqn, measures)
    W, bass = _pc_weights(grid, notes)
    keys = _keys(grid, W, measures, tpqn, p)
    chords, sounding = _chords(grid, W, bass, keys, p)
    mstart = {m['number']: m for m in measures}
    unit = {m['number']: ('dotted' if m['beat_type'] >= 8 and m['beats'] % 3 == 0 else
                          'half' if m['beat_type'] == 2 else 'quarter') for m in measures}
    segs = []
    for i, g in enumerate(grid):
        b = bass[i] % 12 if bass[i] is not None else None
        ch = chords[i] if sounding[i] else None
        lab = (keys[i], ch, b if ch else None)
        if segs and segs[-1]['_lab'] == lab or (segs and ch is None and not sounding[i]):
            segs[-1]['end'] = g[1]
            continue
        m = mstart[g[2]]
        segs.append(dict(_lab=lab, start=g[0], end=g[1], bar=g[2], strength=g[3], key=keys[i], chord=ch, bass=b,
                         beat_unit=unit[g[2]], bar_len=tpqn * 4 * m['beats'] // m['beat_type'], cadence='', cad64=False))
    for j, s in enumerate(segs):
        m = mstart[s['bar']]
        s['beat'] = (s['start'] - m['start']) / tpqn + 1
        if s['chord'] is None:
            s['roman'], s['function'] = 'N', ''
        else:
            s['roman'], s['function'] = roman_numeral(*s['chord'], s['bass'], *s['key'])
    # 終止の 6-4: I64 の次が同じ最低音の V
    for a, b in zip(segs, segs[1:]):
        if a['chord'] and b['chord'] and a['key'] == b['key']:
            tonic, minor = a['key']
            if (a['chord'][0] - tonic) % 12 == 0 and a['roman'].endswith('64') and \
                    (b['chord'][0] - tonic) % 12 == 7 and a['bass'] == b['bass']:
                a['cad64'] = True
                a['function'] = 'D'
    # 終止: 候補を作り、句の境界を求め(候補も手がかりの一つ)、句の終わりにある候補を終止とする
    cands = _cadence_candidates(segs, notes, tpqn, p)
    bounds = phrase.boundaries(tpqn, notes, measures, _cadence_cues(cands))
    if p.get('cad_phrase'):
        _select_by_phrase(segs, cands, bounds, measures[-1]['start'] + measures[-1]['length'], p)
    else:
        _select_t31(segs, cands)
    for s in segs:
        s.pop('_lab')
    # 句の頭は和音の区切りとは別に持つ(T56。以前は句の頭で和音を分けていた)
    h = Harmony(tpqn, segs, phrases=bounds, measures=measures)
    h.cadence_candidates = cands   # 確認用(終止の候補)
    return h


# 自動分析の結果は楽譜の中身(SHA-1)で覚えておく(T60)。PEDB では演奏ごとのフォルダに同じ楽譜の写しがあり、
# ファイルの場所で引くと 42 曲を 100 回分析していた。結果は楽譜だけで決まるので、中身が同じなら同じ結果を返してよい
# 呼ぶ側が結果を書き換える(expert・source・phrases など)ことがあるので、覚えておいたものの写しを返す
_AUTO_MAX = 64
_auto = collections.OrderedDict()     # SHA-1 -> Harmony(古いものから捨てる)
_digests = {}                         # (場所, 更新時刻, 大きさ) -> SHA-1(同じファイルを読み直さない)
_auto_lock = threading.Lock()


def _digest(path):
    st = os.stat(path)
    key = (path, st.st_mtime_ns, st.st_size)
    d = _digests.get(key)
    if d is None:
        d = _digests[key] = audio.sha1_file(path)
        if len(_digests) > 4 * _AUTO_MAX:
            _digests.clear()
            _digests[key] = d
    return d


def analyze(path):
    """MusicXML のファイルを自動分析する(中身が同じ楽譜は、場所が違っても覚えておいた結果を返す)"""
    path = os.path.abspath(path)
    with _auto_lock:
        d = _digest(path)
        h = _auto.get(d)
        if h is not None:
            _auto.move_to_end(d)
            return copy.deepcopy(h)
    tpqn, notes, _, measures = musicxml.read(path)
    h = analyze_score(tpqn, list(notes.values()), measures)
    with _auto_lock:
        h = _auto.setdefault(d, h)   # 別のスレッドが先に入れていればそれを使う
        _auto.move_to_end(d)
        while len(_auto) > _AUTO_MAX:
            _auto.popitem(last=False)
    return copy.deepcopy(h)


# ---------------------------------------------------------------- ファイル(人が直せる TSV)



def load_or_analyze(xml_path, path=None, out_dir=None, expert_dir=None):
    """使う順: 人が直した TSV > 専門家の注釈(注釈から作った TSV か、注釈そのもの) > 自動の TSV > 自動分析。
    TSV の既定は default_path。専門家の注釈の置き場所は expert_dir(既定は expert.expert_dir())。
    句の列のない古い TSV と、句の印のない注釈では、句だけ自動分析のものを使う(phrase_source が 'auto')"""
    from score_analysis import expert
    path = path or default_path(xml_path, out_dir)
    h = None
    if os.path.exists(path) and (is_edited(path) or _expert_of(path)):
        tpqn, _, _, measures = musicxml.read(xml_path)
        h = read(path, tpqn, measures)
    if h is None:
        h = expert.harmony_for(xml_path, expert_dir)
    if h is not None:
        if h.phrases is None:
            auto = analyze(xml_path)
            h.phrases = sorted(round(t * h.tpqn / auto.tpqn) for t in auto.phrases)
            h.phrase_source = 'auto'
        return h
    if os.path.exists(path):
        tpqn, _, _, measures = musicxml.read(xml_path)
        h = read(path, tpqn, measures)
        if h.phrases is None:
            auto = analyze(xml_path)
            h.phrases = sorted(round(t * h.tpqn / auto.tpqn) for t in auto.phrases)
            h.phrase_source = 'auto'
        return h
    return analyze(xml_path)
