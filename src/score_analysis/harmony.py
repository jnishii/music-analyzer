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
   (docs/score_analysis_evaluation.md)
"""
import functools
import hashlib
import os

import numpy as np

from music_io import files, musicxml
from score_analysis import phrase

# 既定の置き場所(git の管理外)
DEFAULT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'output', 'score_analysis')

PC_NAMES = ['C', 'C#', 'D', 'Eb', 'E', 'F', 'F#', 'G', 'Ab', 'A', 'Bb', 'B']
KEY_NAMES = {'C': 0, 'C#': 1, 'Db': 1, 'D': 2, 'D#': 3, 'Eb': 3, 'E': 4, 'Fb': 4, 'E#': 5, 'F': 5, 'F#': 6, 'Gb': 6,
             'G': 7, 'G#': 8, 'Ab': 8, 'A': 9, 'A#': 10, 'Bb': 10, 'B': 11, 'Cb': 11, 'B#': 0}
# 調の名前(大文字=長調、小文字=短調)。調号の少ない方の綴り
MAJOR_NAMES = ['C', 'Db', 'D', 'Eb', 'E', 'F', 'F#', 'G', 'Ab', 'A', 'Bb', 'B']
MINOR_NAMES = ['c', 'c#', 'd', 'eb', 'e', 'f', 'f#', 'g', 'g#', 'a', 'bb', 'b']

# Temperley(2001)の Kostka-Payne のプロファイル
PROFILE_MAJOR = np.array([0.748, 0.060, 0.488, 0.082, 0.670, 0.460, 0.096, 0.715, 0.104, 0.366, 0.057, 0.400])
PROFILE_MINOR = np.array([0.712, 0.084, 0.474, 0.618, 0.049, 0.460, 0.105, 0.747, 0.404, 0.067, 0.133, 0.330])

# 和音の型: 根音からの音程
CHORD_TYPES = {'M': (0, 4, 7), 'm': (0, 3, 7), 'o': (0, 3, 6), 'Mm7': (0, 4, 7, 10), 'mm7': (0, 3, 7, 10),
               'ø7': (0, 3, 6, 10), 'o7': (0, 3, 6, 9), 'MM7': (0, 4, 7, 11)}
# 和音記号(ファイルの chord の列。参考)
SYMBOL = {'M': '', 'm': 'm', 'o': 'dim', 'Mm7': '7', 'mm7': 'm7', 'ø7': 'm7b5', 'o7': 'dim7', 'MM7': 'maj7'}
SCALE_MAJOR = (0, 2, 4, 5, 7, 9, 11)
SCALE_MINOR = (0, 2, 3, 5, 7, 8, 9, 10, 11)   # 自然・和声・旋律的短音階を合わせたもの
DEGREE_MAJOR = {0: 'I', 2: 'II', 4: 'III', 5: 'IV', 7: 'V', 9: 'VI', 11: 'VII'}
DEGREE_MINOR = {0: 'I', 2: 'II', 3: 'III', 5: 'IV', 7: 'V', 8: 'VI', 10: 'VII', 11: 'VII'}
CHROMATIC_MAJOR = {1: 'bII', 3: 'bIII', 6: '#IV', 8: 'bVI', 10: 'bVII'}
CHROMATIC_MINOR = {1: 'bII', 4: '#III', 6: '#IV', 9: '#VI'}
FUNCTION_MAJOR = {0: 'T', 2: 'S', 4: 'T', 5: 'S', 7: 'D', 9: 'T', 11: 'D', 1: 'S', 3: 'T', 8: 'S', 10: 'S', 6: 'D'}
FUNCTION_MINOR = {0: 'T', 2: 'S', 3: 'T', 5: 'S', 7: 'D', 8: 'T', 10: 'D', 11: 'D', 1: 'S', 4: 'T', 6: 'D', 9: 'S'}

# 重み(調整は bet-snt008-2 とインヴェンション1番の目視だけで行った。docs/score_analysis_evaluation.md)
P = dict(key_scale=12.0, key_change=8.0, key_dist=1.0, key_sig=0.05,
         outside=0.6, miss_root=0.3, miss_third=0.2, miss_fifth=0.05, seventh=0.15, bass_root=0.15, bass_tone=0.05,
         diatonic=0.12, applied=0.06, change=(0.35, 0.2, 0.08, 0.02), fifth_down=0.04,
         cad_auth=3, cad_half=5, cad_dec=4, cad_phrase=False, cad_relax=1)

COLUMNS = ['bar', 'beat', 'pos', 'key', 'roman', 'function', 'cadence', 'phrase', 'chord', 'bass']
HEADER = """\
# 楽譜分析(調・和声・終止・句)。1 行が 1 つの和音で、次の行の位置まで続く
# 自動分析(score_analysis/harmony.py)の結果。このファイルがあれば、自動分析より優先して使う
# 列
#   bar      小節番号(MusicXML の measure の number)
#   beat     小節の中の位置(四分音符単位、小節の頭が 1。6/8 拍子の 2 拍目は 2.5)
#   pos      曲頭からの位置(四分音符、参考。読み込みでは bar と beat を使い、bar が空のときだけ pos を使う)
#   key      局所の調(大文字=長調 C F# Bb、小文字=短調 a c# eb)。空なら前の行と同じ
#   roman    ローマ数字(V7, ii6, V65/V, viio7, bII6 など。N は和音なし)。空なら前の行と同じ
#   function 機能(T / S / D)。空なら roman と key から決め直す(roman を直したら、ここを空にするとよい)
#   cadence  この位置に到着する終止(PAC 完全終止 / IAC 不完全終止 / HC 半終止 / DC 偽終止 / 空。
#            専門家の注釈には EC 回避された終止 / PC 変格終止 もある)
#   phrase   { ならこの位置から句(フレーズ)が始まる(空なら句の途中)。句の頭だけを足すときは bar・beat・phrase だけの行を足す。
#            この列のない古いファイルでは、句は自動分析で決める
#   chord, bass  和音と最低音の音名(参考。読み込みでは使わない)
# 直し方: 値を書き換える・行を足す・行を消す。行の順は問わない(位置で並べ直す)。
# 下の auto-sha1 は自動の出力のままかを見分ける印(消してもよい。消すと「人が直したファイル」とみなし、自動では上書きしない)
"""


def key_name(tonic, minor):
    return (MINOR_NAMES if minor else MAJOR_NAMES)[tonic % 12]


def parse_key(s):
    """'C', 'f#', 'Bb' -> (主音の音高クラス, 短調か)。読めなければ None"""
    s = (s or '').strip()
    if not s or s[0].upper() not in 'ABCDEFG':
        return None
    name = s[0].upper() + s[1:].replace('♯', '#').replace('♭', 'b')
    if name not in KEY_NAMES:
        return None
    return KEY_NAMES[name], s[0].islower()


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


def function_of(roman, tonic, minor):
    """ローマ数字の文字列から機能を決める(人が roman を直したとき用)。読めなければ ''"""
    s = (roman or '').strip()
    if not s or s == 'N':
        return ''
    if '/' in s:
        return 'D'
    acc = 0
    while s and s[0] in 'b#':
        acc += -1 if s[0] == 'b' else 1
        s = s[1:]
    for name in ('VII', 'VI', 'IV', 'V', 'III', 'II', 'I'):
        if s.upper().startswith(name):
            base = {'I': 0, 'II': 2, 'III': 4, 'IV': 5, 'V': 7, 'VI': 9, 'VII': 11}[name]
            if minor and name in ('III', 'VI', 'VII') and acc == 0:
                base -= 1
                if name == 'VII' and s.startswith('vii'):
                    base += 1   # 短調の vii(導音の和音)
            d = (base + acc) % 12
            return (FUNCTION_MINOR if minor else FUNCTION_MAJOR).get(d, '')
    return ''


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

class Harmony:
    """区間(seg)のリスト。seg: dict(start, end(tick), bar, beat, key(主音, 短調か), roman, function, cadence, chord, bass)
    phrases: 句の頭の位置(tick)の並び(分からなければ None)
    source は 'auto'(自動分析) / 'file'(自動の出力のままのファイル) / 'edited'(人が直したファイル) /
    'expert'(専門家の注釈。score_analysis/expert.py。注釈から作ったままの TSV も)。
    expert: 専門家の注釈から作ったなら、どの注釈か(TSV の頭に書く。人が直したファイルでも元の注釈を残す)"""

    def __init__(self, tpqn, segs, source='auto', path=None, phrases=None):
        self.tpqn, self.segs, self.source, self.path = tpqn, segs, source, path
        self.expert = None
        self.phrases = sorted(phrases) if phrases is not None else None
        self.phrase_source = source if phrases is not None else None   # 句をどこから得たか(古い TSV では 'auto')
        self._starts = np.array([s['start'] for s in segs])
        self._cad = sorted((s['start'], s['cadence']) for s in segs if s.get('cadence'))

    def at(self, q):
        """位置 q(四分音符)を含む区間(q より前に区間がなければ最初の区間)"""
        if not self.segs:
            return None
        i = int(np.searchsorted(self._starts, q * self.tpqn + 1e-6, 'right')) - 1
        return self.segs[max(i, 0)]

    def cadences(self):
        """[(位置(四分音符), 種類)]"""
        return [(t / self.tpqn, k) for t, k in self._cad]

    def phrase_starts(self):
        """句の頭の位置(四分音符)のリスト(分からなければ None)"""
        return None if self.phrases is None else [t / self.tpqn for t in self.phrases]

    def phrase_at(self, q):
        """位置 q(四分音符)を含む句: (番号(1 から), 頭(tick), 次の句の頭か曲の終わり(tick))。句が分からなければ None。
        最初の句の頭より前の位置は、最初の句に含める"""
        if not self.phrases or not self.segs:
            return None
        t = q * self.tpqn
        i = max(0, int(np.searchsorted(self.phrases, t + 1e-6, 'right')) - 1)
        start = self.phrases[i] if i > 0 else min(self.phrases[0], self.segs[0]['start'])
        end = self.phrases[i + 1] if i + 1 < len(self.phrases) else max(self.segs[-1]['end'], t)
        return i + 1, start, end

    def note_columns(self, q):
        """位置 q(四分音符)に始まる音の列: key, roman, function, cadence, beats_to_cadence, next_cadence,
        phrase, phrase_pos, beats_from_phrase_start, beats_to_phrase_end"""
        s = self.at(q)
        r = dict(key='', roman='', function='', cadence='', beats_to_cadence=None, next_cadence='',
                 phrase=None, phrase_pos=None, beats_from_phrase_start=None, beats_to_phrase_end=None)
        if s is None:
            return r
        r.update(key=key_name(*s['key']) if s['key'] else '', roman=s['roman'], function=s['function'])
        t = q * self.tpqn
        for c, k in self._cad:
            if c >= t - 1e-6:
                r.update(beats_to_cadence=(c - t) / self.tpqn, next_cadence=k)
                if abs(c - t) < 1e-6:
                    r['cadence'] = k
                break
        ph = self.phrase_at(q)
        if ph is not None:
            k, a, b = ph
            r.update(phrase=k, phrase_pos=min(1.0, max(0.0, (t - a) / (b - a))) if b > a else 0.0,
                     beats_from_phrase_start=max(0.0, t - a) / self.tpqn, beats_to_phrase_end=max(0.0, b - t) / self.tpqn)
        return r


def _split_at_phrases(segs, bounds, measures, tpqn):
    """句の頭が区間の途中にあれば、そこで区間を 2 つに分ける(ファイルの行で句の頭を表せるように)。印 phrase を付ける"""
    mst = np.array([m['start'] for m in measures])
    out = []
    bs = sorted(bounds)
    k = 0
    for s in segs:
        s = dict(s, phrase=False)
        while k < len(bs) and bs[k] < s['start']:
            k += 1
        while k < len(bs) and bs[k] < s['end']:
            t = bs[k]
            k += 1
            if t == s['start']:
                s['phrase'] = True
                continue
            m = measures[max(0, int(np.searchsorted(mst, t, 'right')) - 1)]
            first = dict(s, end=t)
            s = dict(s, start=t, bar=m['number'], beat=(t - m['start']) / tpqn + 1, cadence='', strength=0, phrase=True)
            out.append(first)
        out.append(s)
    return out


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
    segs = _split_at_phrases(segs, bounds, measures, tpqn)
    h = Harmony(tpqn, segs, phrases=bounds)
    h.cadence_candidates = cands   # 確認用(終止の候補)
    return h


@functools.lru_cache(maxsize=64)
def _analyze_cached(path, mtime):
    tpqn, notes, _, measures = musicxml.read(path)
    return analyze_score(tpqn, list(notes.values()), measures)


def analyze(path):
    """MusicXML のファイルを自動分析する(同じファイルは覚えておく)"""
    return _analyze_cached(os.path.abspath(path), os.path.getmtime(path))


# ---------------------------------------------------------------- ファイル(人が直せる TSV)

def default_path(xml_path, out_dir=None):
    """既定の置き場所: <out_dir>/<楽譜のファイル名(拡張子なし)>.harmony.tsv"""
    stem = os.path.splitext(os.path.basename(xml_path))[0]
    return os.path.join(out_dir or DEFAULT_DIR, stem + '.harmony.tsv')


def _fmt_num(x):
    return f'{x:.3f}'.rstrip('0').rstrip('.')


def _body(h):
    lines = ['\t'.join(COLUMNS)]
    phr = set(h.phrases or ())
    for s in h.segs:
        chord = '' if s.get('chord') is None else PC_NAMES[s['chord'][0]] + SYMBOL.get(s['chord'][1], s['chord'][1])
        lines.append('\t'.join([str(s['bar']), _fmt_num(s['beat']), _fmt_num(s['start'] / h.tpqn),
                                key_name(*s['key']) if s['key'] else '', s['roman'], s['function'], s['cadence'],
                                '{' if s['start'] in phr else '', chord, PC_NAMES[s['bass']] if s.get('bass') is not None else '']))
    return '\n'.join(lines) + '\n'


def _sha1(body):
    return hashlib.sha1(body.encode('utf-8')).hexdigest()


AUTO_LINE = '# 自動分析(score_analysis/harmony.py)の結果。このファイルがあれば、自動分析より優先して使う\n'
EDITED_LINE = '# 人が直したファイル(auto-sha1 の印を付けないので、自動分析では上書きしない)。このファイルがあれば、自動分析より優先して使う\n'


def to_text(h, edited=False, notes=()):
    """TSV の文字列。edited なら「人が直したファイル」として書く(auto-sha1 の印を付けないので is_edited が真になり、
    自動では上書きされない)。notes は頭に足す注記の行(# は付けなくてよい。例: どの推定を元に直したか)"""
    body = _body(h)
    head = HEADER.replace(AUTO_LINE, EDITED_LINE) if edited else HEADER
    if getattr(h, 'expert', None):   # 専門家の注釈から作った分析(人が直しても、元の注釈の名前は残す。T35)
        if not edited:
            head = head.replace('# 自動分析(score_analysis/harmony.py)の結果。',
                                '# 専門家の注釈から作った分析(score_analysis/expert.py)。')
        head += f'# expert: {h.expert}\n'
    head += ''.join(f'# {x}\n' for x in notes)
    return head + ('' if edited else f'# auto-sha1: {_sha1(body)}\n') + body


def write(h, path, overwrite=False):
    """TSV に書く。path があれば、自動の出力のまま(人が直していない)ときだけ置き換える。人が直したファイルは
    overwrite=True のときだけ置き換え、元を .bak に残す。置き換えなかったら files.FileExists"""
    if os.path.exists(path):
        if h.source == 'auto' and not overwrite and not is_edited(path) and _expert_of(path):
            raise files.FileExists(path, f'専門家の注釈から作ったファイルなので、自動分析では上書きしません: {path}', suggestion=None)
        if is_edited(path):
            if not overwrite:
                raise files.FileExists(path, f'人が直したファイルなので上書きしません: {path}', suggestion=None)
            files.backup(path)
        overwrite = True
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    return files.write_text(path, to_text(h), overwrite=overwrite)


def _split(path):
    text = open(path, encoding='utf-8-sig').read()
    mark, body = None, []
    for line in text.splitlines():
        if line.startswith('#'):
            if line.startswith('# auto-sha1:'):
                mark = line.split(':', 1)[1].strip()
            continue
        if line.strip():
            body.append(line)
    return mark, '\n'.join(body) + '\n'


def _expert_of(path):
    """TSV の頭の「# expert:」(専門家の注釈から作ったファイルなら、どの注釈か)。なければ None"""
    for line in open(path, encoding='utf-8-sig'):
        if not line.startswith('#'):
            break
        if line.startswith('# expert:'):
            return line.split(':', 1)[1].strip()
    return None


def is_edited(path):
    """自動の出力から変わっているか(auto-sha1 の印がない・合わない)"""
    mark, body = _split(path)
    return mark != _sha1(body)


def read(path, tpqn, measures):
    """TSV を読んで Harmony にする。measures: musicxml.read の小節(bar・beat を位置にするため)"""
    mark, body = _split(path)
    lines = body.splitlines()
    head = [c.strip() for c in lines[0].split('\t')]
    rows = [dict(zip(head, [x.strip() for x in line.split('\t')]), _line=k) for k, line in enumerate(lines[1:], 2)]
    origin = _expert_of(path)
    source = 'edited' if mark != _sha1(body) else 'expert' if origin else 'file'
    h = from_rows(rows, tpqn, measures, source=source, path=path, columns=head)
    h.expert = origin
    return h


def from_rows(rows, tpqn, measures, source='edited', path=None, columns=None):
    """行(列名 -> 文字列の dict。TSV の 1 行と同じ列: bar, beat, pos, key, roman, function, cadence, phrase)から
    Harmony を作る。read と、画面での修正(annotator)が使う。
    columns: 列名の並び(省くと行の列名の和)。phrase の列がなければ句は None(古い形のファイル。load_or_analyze が補う)。
    行の _line は誤りの知らせに出す行番号(省くと 1 からの並びの番号)"""
    if tpqn % 2:   # 八分音符の位置を整数の tick で表せるように(analyze_score と同じ)
        measures = [dict(m, start=m['start'] * 2, length=m['length'] * 2) for m in measures]
        tpqn *= 2
    where = path or '修正'
    head = list(columns) if columns is not None else sorted({k for r in rows for k in r if k != '_line'})
    if 'key' not in head or 'roman' not in head:
        raise ValueError(f'列 key と roman が必要です: {where}')
    by_num = {}
    for m in measures:
        by_num.setdefault(str(m['number']), m)
    parsed = []
    for i, c in enumerate(rows):
        k = c.get('_line', i + 1)
        c = {a: '' if b is None else str(b).strip() for a, b in c.items() if a != '_line'}
        bar = c.get('bar', '')
        try:
            if bar:
                if bar not in by_num:
                    raise ValueError(f'小節 {bar} がありません')
                start = by_num[bar]['start'] + round((float(c.get('beat') or 1) - 1) * tpqn)
            else:
                start = round(float(c['pos']) * tpqn)
        except (ValueError, KeyError) as e:
            raise ValueError(f'{where} の {k} 行目の位置が読めません: {e}')
        parsed.append((start, k, c, bar))
    parsed.sort(key=lambda r: (r[0], r[1]))
    segs, key, roman = [], None, ''
    for i, (start, k, c, bar) in enumerate(parsed):
        if c.get('key'):
            key = parse_key(c['key'])
            if key is None:
                raise ValueError(f'{where} の {k} 行目の調が読めません: {c["key"]}')
        if c.get('roman'):
            roman = c['roman']
        fn = c.get('function') or (function_of(roman, *key) if key else '')
        m = by_num.get(bar) or max((x for x in measures if x['start'] <= start), key=lambda x: x['start'],
                                   default=measures[0])
        end = parsed[i + 1][0] if i + 1 < len(parsed) else measures[-1]['start'] + measures[-1]['length']
        cad = c.get('cadence', '').upper()
        segs.append(dict(start=start, end=end, bar=m['number'], beat=(start - m['start']) / tpqn + 1, key=key,
                         roman=roman, function=fn, cadence=cad, chord=None, bass=None))
    # 句の頭(phrase の列が空でない行)。列のない古いファイルは None(load_or_analyze が自動分析で補う)
    phrases = sorted({start for start, _, c, _ in parsed if c.get('phrase')}) if 'phrase' in head else None
    return Harmony(tpqn, segs, source=source, path=path, phrases=phrases)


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
