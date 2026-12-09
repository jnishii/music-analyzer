"""和音名を直接当てる DNN((b')、T53)の順伝播と、楽譜からの入力の作り方。numpy だけで動く

(b') は ISMIR 2019(Ju ら)の Model 3「direct harmonic analysis」を scikit-learn の多層パーセプトロンで作り直したもの
(docs/score_analysis/harmonic_analysis.md の 2 節)。学習はリポジトリの外の環境で
scripts/score/harmonic_analysis/export_model.py が行い、重みを numpy の .npz に書く(既定は models/ha_direct_bcmcl.npz。
git の管理外。BCMCL は CC BY 4.0 なので出典を meta に書く)。ここでは scikit-learn を使わずに同じ計算をする
(ReLU の隠れ層 -> 出力の softmax -> 最大のクラス。MLPClassifier.predict と同じ)。

入力(1 つの切り口・単位あたり 39 次元。前後 1 つと並べて 117 次元。train_models.py の feat_direct と同じ順):
    鳴っている音高クラス(12)・そのうち新しく鳴った音高クラス(12)・低音の音高クラス(12)・拍(小節の頭 / 拍の頭 / 拍の裏 の 3)
出力のクラス: 'none' か '<根音の音高クラス>:<種類>'(種類は music21 の書き方: '' 長三和音、'm'、'o'、'+'、'7'、'm7'、'/o7'、'o7'、'M7')

判定の単位(unit): 'slice'(切り口。どこかで音が鳴るか止むたびに区切る。コラールの学習と同じ)/ 'beat' / 'half'(半小節)/ 'measure'(小節)。
単位ごとのまとめ方(how):
    'prob'  (i') 切り口ごとの確率に重なる長さを掛けて単位の中で足し、最大のクラス(既定。BCMCL の交差検証で最も高い。harmonic_analysis.md 5.2)
    'vote'  (i)  切り口ごとに判定し、単位の中で鳴っている長さの重みで多数決する
    'pool'  (ii) 単位の中で鳴った音高クラスをまとめた入力で 1 回判定する(新しい音は単位の中で打った音、低音は単位の頭で鳴っている最低音)
半小節は拍の数の半分(奇数なら前を長く。3/4 拍子は 2 拍 + 1 拍)。拍は x/4 は四分音符、x/2 は二分音符、6/8 などの複合拍子は付点四分音符。
"""
import json
import os

import numpy as np

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
DEFAULT_MODEL = os.path.join(REPO, 'models', 'ha_direct_bcmcl.npz')
UNITS = ('slice', 'beat', 'half', 'measure')
HOWS = ('prob', 'vote', 'pool')

# 和音名の書き方(music21。B- は変ロ)
PC_NAME = ['C', 'C#', 'D', 'E-', 'E', 'F', 'F#', 'G', 'A-', 'A', 'B-', 'B']
# music21 の種類 -> harmony.py の和音の型(analysis_tsv.SYMBOL の鍵)。'+'(増三和音)は harmony.py にない
QUALITY = {'': 'M', 'm': 'm', 'o': 'o', '7': 'Mm7', 'm7': 'mm7', '/o7': 'ø7', 'o7': 'o7', 'M7': 'MM7', '+': '+'}


def model_path(path=None):
    """重みの場所: 引数 > 環境変数 CHORD_DNN_MODEL > models/ha_direct_bcmcl.npz"""
    return path or os.environ.get('CHORD_DNN_MODEL') or DEFAULT_MODEL


class Model:
    """MLPClassifier(ReLU、多クラス)の重みを .npz から読んで順伝播する"""

    def __init__(self, coefs, intercepts, classes, meta=None):
        self.coefs = [np.asarray(w, dtype=np.float64) for w in coefs]
        self.intercepts = [np.asarray(b, dtype=np.float64) for b in intercepts]
        self.classes = [str(c) for c in classes]
        self.meta = meta or {}

    @classmethod
    def load(cls, path=None):
        path = model_path(path)
        with np.load(path, allow_pickle=False) as z:
            n = int(z['n_layers'])
            coefs = [z[f'W{i}'] for i in range(n)]
            inter = [z[f'b{i}'] for i in range(n)]
            classes = list(z['classes'])
            meta = json.loads(str(z['meta'])) if 'meta' in z else {}
        return cls(coefs, inter, classes, meta)

    def proba(self, X):
        a = np.asarray(X, dtype=np.float64)
        last = len(self.coefs) - 1
        for i, (w, b) in enumerate(zip(self.coefs, self.intercepts)):
            a = a @ w + b
            if i < last:
                np.maximum(a, 0, out=a)
        a = a - a.max(axis=1, keepdims=True)
        np.exp(a, out=a)
        return a / a.sum(axis=1, keepdims=True)

    def predict(self, X):
        P = self.proba(X)
        return [self.classes[i] for i in P.argmax(axis=1)]


# ---------------------------------------------------------------- 入力

def meter3(down, onbeat):
    """拍の 3 次元: 小節の頭 / 拍の頭 / 拍の裏"""
    if down:
        return [1.0, 0.0, 0.0]
    return [0.0, 1.0, 0.0] if onbeat else [0.0, 0.0, 1.0]


def feature(sl, k=0):
    """1 つの切り口(か単位)の 39 次元。k 半音移した形(学習で 12 の調に移すため)"""
    bass = [0.0] * 12
    if sl.get('bass') is not None:
        bass[(sl['bass'] + k) % 12] = 1.0
    return list(np.roll(sl['abs'], k)) + list(np.roll(sl['on'], k)) + bass + meter3(sl['down'], sl['onbeat'])


def windowed(rows, w=1):
    """前後 w の切り口の特徴を並べる(端は 0)"""
    rows = np.asarray(rows, dtype=np.float32).reshape(len(rows), -1)
    n, d = rows.shape
    pad = np.zeros((w, d), dtype=np.float32)
    big = np.vstack([pad, rows, pad])
    return np.hstack([big[k:k + n] for k in range(2 * w + 1)])


def beat_len(m, tpqn):
    """拍の長さ(tick)。x/4 は四分音符、x/2 は二分音符、6/8・9/8・12/8 は付点四分音符、ほかの x/8 は八分音符"""
    bt, nb = m['beat_type'], m['beats']
    if bt >= 8 and nb % 3 == 0 and nb > 3:
        return tpqn * 4 * 3 // bt
    return tpqn * 4 // bt


def score_slices(tpqn, notes, measures):
    """楽譜の音(musicxml.read の音符の辞書の値)から切り口を作る。
    切り口は、どこかで音が鳴るか止むか小節が変わるたびに区切った区間で、鳴っている音があるもの(music21 の chordify と同じ考え方)。
    拍の位置(down・onbeat)は拍子どおりの小節の中の位置で決める(弱起の小節の頭は小節の頭ではない。measure_offsets)。
    返す切り口: dict(start, end(tick), abs, on(12 の 0/1), bass(最低音の音高クラス), low(最低音の MIDI), down, onbeat)"""
    ns = [n for n in notes if n.get('kind', 'chord') == 'chord' and n.get('pitch') is not None and n['dur_ticks'] > 0]
    cuts = {m['start'] for m in measures} | {measures[-1]['start'] + measures[-1]['length']}
    for n in ns:
        cuts.add(n['stime'])
        cuts.add(n['stime'] + n['dur_ticks'])
    cuts = sorted(cuts)
    mstarts = [m['start'] for m in measures]
    offs = measure_offsets(tpqn, measures)
    out = []
    order = sorted(ns, key=lambda n: n['stime'])
    j = 0
    active = []
    for a, b in zip(cuts, cuts[1:]):
        while j < len(order) and order[j]['stime'] < b:
            active.append(order[j])
            j += 1
        active = [n for n in active if n['stime'] + n['dur_ticks'] > a]
        sounding = [n for n in active if n['stime'] < b]
        if not sounding:
            continue
        ab, on = [0] * 12, [0] * 12
        for n in sounding:
            ab[n['pitch'] % 12] = 1
            if n['stime'] == a:
                on[n['pitch'] % 12] = 1
        low = min(n['pitch'] for n in sounding)
        mi = max(0, int(np.searchsorted(mstarts, a, 'right')) - 1)
        m = measures[mi]
        bl = beat_len(m, tpqn)
        g = m['start'] - offs[mi]   # 拍子どおりの小節の頭(弱起・分けた小節では小節の頭より前。T55)
        down = a == g
        out.append(dict(start=a, end=b, abs=ab, on=on, bass=low % 12, low=low, down=down,
                        onbeat=(not down) and (a - g) % bl == 0))
    return out


def measure_offsets(tpqn, measures):
    """小節ごとの「拍子どおりの小節の頭から、この小節の頭までの長さ」(tick)。拍子より短い小節の拍・半小節の位置を決めるため(T55)。
    - 最初の小節が短い: 弱起。拍子どおりの小節の後ろの部分とみなす(オフセット = 足りない長さ)
    - 短い小節の次の短い小節で、2 つを足すと拍子どおりの長さ: 繰り返しなどで 2 つに分けた小節の後ろの部分(オフセット = 前の小節の長さ)
    - ほかの短い小節(曲の終わりなど)と、拍子どおりか長い小節: 0(小節の頭から数える)"""
    out = []
    for k, m in enumerate(measures):
        full = m['beats'] * tpqn * 4 // m['beat_type']
        off = 0
        if m['length'] < full:
            if k == 0:
                off = full - m['length']
            else:
                p = measures[k - 1]
                pfull = p['beats'] * tpqn * 4 // p['beat_type']
                if p['length'] < pfull and out[-1] == 0 and p['length'] + m['length'] == full:
                    off = p['length']
        out.append(off)
    return out


def score_units(tpqn, measures, unit):
    """単位の区間の並び [(start, end, down)](tick)。unit は 'beat' / 'half' / 'measure'。
    拍は拍子の拍(beat_len)。半小節は拍子の拍の数の半分(奇数なら前を長く。3/4 拍子は 2 拍 + 1 拍、6/8 は付点四分 1 つずつ)。
    拍子は小節ごとの値(途中で変わる楽譜も小節ごと)。拍子より短い小節は measure_offsets で拍子どおりの小節の中の位置に合わせる
    (弱起の 1 拍の小節は、拍では 1 つ、半小節では後ろの半分の一部)。拍子より長い小節の半小節は、実際の拍の数の半分"""
    out = []
    offs = measure_offsets(tpqn, measures)
    for m, off in zip(measures, offs):
        s, e = m['start'], m['start'] + m['length']
        if e <= s:
            continue
        bl = beat_len(m, tpqn)
        g = s - off   # 拍子どおりの小節の頭(仮想)
        if unit == 'measure':
            cuts = [s]
        elif unit == 'beat':
            cuts = [s] + [t for t in range(g + bl, e, bl) if t > s]
        elif unit == 'half':
            nb = max(1, round(m['beats'] * 4 / m['beat_type'] * tpqn / bl))   # 小節の拍の数(複合拍子は付点四分の数)
            if off == 0 and e - s > nb * bl:   # 拍子より長い小節: 実際の拍の数の半分
                nb = -(-(e - s) // bl)
            first = g + (nb + 1) // 2 * bl
            cuts = [s] + ([first] if s < first < e else [])
        else:
            raise ValueError(f'知らない単位: {unit}')
        cuts.append(e)
        for a, b in zip(cuts, cuts[1:]):
            out.append((a, b, a == g))   # down: 拍子どおりの小節の頭(弱起の小節の頭は小節の頭ではない)
    return out


def _overlap(sl, a, b):
    return max(0, min(sl['end'], b) - max(sl['start'], a))


def pool(slices, units):
    """(ii) 単位ごとの入力: 鳴った音高クラスの和・単位の中で打った音・単位の頭で鳴っている低音(なければ最初の切り口の低音)。
    units: [(start, end, down)]。鳴っている音のない単位は None"""
    out = []
    i0 = 0
    for a, b, down in units:
        while i0 < len(slices) and slices[i0]['end'] <= a:
            i0 += 1
        inside = []
        i = i0
        while i < len(slices) and slices[i]['start'] < b:
            if slices[i]['end'] > a:
                inside.append(slices[i])
            i += 1
        if not inside:
            out.append(None)
            continue
        ab, on = [0] * 12, [0] * 12
        for sl in inside:
            for p in range(12):
                ab[p] |= sl['abs'][p]
                if sl['start'] >= a:
                    on[p] |= sl['on'][p]
        head = next((sl for sl in inside if sl['start'] <= a < sl['end']), inside[0])
        out.append(dict(start=a, end=b, abs=ab, on=on, bass=head['bass'], low=head.get('low'), down=down, onbeat=not down))
    return out


def vote(slices, labels, units, probs=None, ties=False):
    """(i) 単位ごとに、切り口の判定を重なる長さで重み付けた多数決。同じ重みなら単位の中で先に鳴った和音。
    probs(切り口ごとの {クラス名: 確率})を渡すと、確率 × 重なる長さの和で決める。
    labels: 切り口ごとのクラス名。返すのは単位ごとのクラス名(鳴っていない単位は None)。
    ties=True なら、重みが最大のクラスすべて(先に鳴った順のリスト。評価の正解用)"""
    out = []
    i0 = 0
    for a, b, _ in units:
        while i0 < len(slices) and slices[i0]['end'] <= a:
            i0 += 1
        acc, first = {}, {}
        i = i0
        while i < len(slices) and slices[i]['start'] < b:
            w = _overlap(slices[i], a, b)
            if w > 0:
                if probs is not None:
                    for c, p in probs[i].items():
                        acc[c] = acc.get(c, 0.0) + w * p
                        first.setdefault(c, i)
                elif labels[i] != 'none':
                    acc[labels[i]] = acc.get(labels[i], 0.0) + w
                    first.setdefault(labels[i], i)
            i += 1
        acc.pop('none', None)
        if not acc:
            out.append([] if ties else None)
            continue
        best = max(acc.values())
        top = sorted((c for c in acc if acc[c] >= best - 1e-9), key=lambda c: first[c])
        out.append(top if ties else top[0])
    return out


def predict_units(model, slices, units, how='prob'):
    """単位ごとのクラス名(None は鳴っていない単位)。units が None なら切り口ごと"""
    if units is None:
        return model.predict(windowed([feature(sl) for sl in slices])) if slices else []
    if how in ('vote', 'prob'):
        if not slices:
            return [None] * len(units)
        P = model.proba(windowed([feature(sl) for sl in slices]))
        labels = [model.classes[j] for j in P.argmax(axis=1)]
        probs = [dict(zip(model.classes, row)) for row in P] if how == 'prob' else None
        return vote(slices, labels, units, probs=probs)
    if how == 'pool':
        pooled = pool(slices, units)
        rows = [feature(u) if u else [0.0] * 39 for u in pooled]
        pred = model.predict(windowed(rows)) if rows else []
        return [p if u else None for p, u in zip(pred, pooled)]
    raise ValueError(f'知らないまとめ方: {how}')


# ---------------------------------------------------------------- 和音名

def parse_class(c):
    """クラス名 -> (根音の音高クラス, music21 の種類)。'none' や None は None"""
    if not c or c == 'none':
        return None
    r, q = c.split(':', 1)
    return int(r), q


def label_name(c):
    """クラス名 -> music21 の和音名(B-/o7、Dm7、F#o など)"""
    p = parse_class(c)
    return '' if p is None else PC_NAME[p[0]] + p[1]


_STEP = {'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}


def name_to_class(name):
    """music21 の和音名(harmonic_analysis の出力。'?'・'!' の印は除く)-> クラス名。読めない・知らない種類なら None"""
    s = (name or '').replace('?', '').replace('!', '').strip()
    if not s or s[0] not in _STEP:
        return None
    i = 1
    while i < len(s) and s[i] in '#-':
        i += 1
    q = s[i:]
    if q not in QUALITY:
        return None
    return f"{(_STEP[s[0]] + s[1:i].count('#') - s[1:i].count('-')) % 12}:{q}"


def analyze(tpqn, notes, measures, model, unit='measure', how='prob'):
    """楽譜の和音名を単位ごとに判定する。返すのは [dict(start, end(tick), cls(クラス名か None), bass(単位の頭の最低音の音高クラス))]。
    同じ和音名が続いても単位ごとに 1 つ(まとめるのは呼ぶ側)"""
    slices = score_slices(tpqn, notes, measures)
    if unit == 'slice':
        pred = predict_units(model, slices, None)
        return [dict(start=sl['start'], end=sl['end'], cls=c if c != 'none' else None, bass=sl['bass'])
                for sl, c in zip(slices, pred)]
    units = score_units(tpqn, measures, unit)
    pred = predict_units(model, slices, units, how)
    heads = pool(slices, units)
    return [dict(start=a, end=b, cls=c, bass=h['bass'] if h else None) for (a, b, _), c, h in zip(units, pred, heads)]
