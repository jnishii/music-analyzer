"""IDyOM を演奏に当てはめる(T52。docs/performance/idyom_performance.md)

1. 楽譜の IC(note_table の idyom_* の列。T54)を演奏のずれの説明変数にする回帰(演奏の固定効果・位置・音価を入れ、楽譜の位置でまとめたクラスター頑健な標準誤差)
2. 聞き手の予期: 旋律・バスの線の発音間隔の比を段階に分けた流れ(リズム)と、その段階を結んだ音高の流れを、演奏の時刻と楽譜の時刻の両方で作る
3. 表現の予測しやすさ: velocity_z とタイミングのずれ(timing_dev_ms)を段階に分けた流れ

流れは music_io.idyom の Event・Sequence(T48 の共通の形)で作り、出来事に楽譜の音符 ID を付ける。段階の幅は文書の 2.2 節で
データを見る前に決めたもの(PEDB を見て変えない)。IDyOM を動かすのは scripts/performance/idyom_performance.py。
"""
import csv
import math
from fractions import Fraction

import numpy as np

from music_io import idyom as mi
from music_io import musicxml
from score_analysis import idyom as si

# ---- 段階(文書の 2.2 節。データを見る前に決めた)
RATIO_STEPS = 8          # 発音間隔の比の段階: 1/8 オクターブ(約 9%)
RATIO_CLIP = 16          # ±16 段階(比 4 倍・1/4)で頭打ち
VEL_WIDTH = 0.5          # velocity_z の段階の幅
TIMING_WIDTH_MS = 20.0   # timing_dev_ms の段階の幅
LEVEL_CLIP = 5           # 強さ・タイミングは ±5 段階(11 段階)で頭打ち
NO_RATIO = 1             # 「比なし」(線の最初の 2 つの出来事)の符号

LINES = ('melody', 'bass')
KINDS = ('rhythm_score', 'rhythm_perf', 'pitch_score', 'pitch_perf', 'velocity', 'timing')
PITCH_SOURCE = '(cpitch cpint (cpint dur))'      # 音高の流れの使う観点(文書の 2.2 節)
CODE_SOURCE = '(cpitch)'                          # 段階の流れ(符号を cpitch に入れる)の使う観点
STEP = Fraction(1, 4)                             # 音高の流れの出来事の間隔(等間隔。16 分音符)
TRICUBE_HALF = 4.0                                # 解析 1 の P3・P4 でならす前後の拍(tempo.py と同じ尺度)


def ratio_bin(ioi, prev_ioi):
    """直前の間隔 ioi と、その前の間隔 prev_ioi の比の段階(round(8 × log2 比)、±16 で頭打ち)。どちらかが 0 以下なら None"""
    if ioi is None or prev_ioi is None or ioi <= 0 or prev_ioi <= 0:
        return None
    b = int(round(RATIO_STEPS * math.log2(float(ioi) / float(prev_ioi))))
    return max(-RATIO_CLIP, min(RATIO_CLIP, b))


def ratio_code(b):
    """比の段階 -> 正の整数の符号(比なしは NO_RATIO = 1、段階は 2〜34)"""
    return NO_RATIO if b is None else b + RATIO_CLIP + 2


def level(x, width, clip=LEVEL_CLIP):
    """連続値 -> 段階(round(x ÷ 幅)、±clip で頭打ち)。None はそのまま"""
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return None
    b = int(round(float(x) / width))
    return max(-clip, min(clip, b))


def level_code(b, clip=LEVEL_CLIP):
    """段階 -> 正の整数の符号(1〜2 × clip + 1)"""
    return b + clip + 1


# ---- note_table と線

NUM_COLS = ('beat', 'pitch', 'dur_beats', 'chord_size', 'staff', 'bar', 'onset', 'velocity_z', 'local_tempo_bpm', 'timing_dev_ms',
            'beats_to_cadence', 'beats_from_phrase_start') + tuple(mi.IDYOM_COLS)


def read_table(path):
    """note_table の CSV -> 行の list(数の列は float、空は None)"""
    rows = []
    with open(path, newline='') as f:
        for r in csv.DictReader(f):
            for c in NUM_COLS:
                v = r.get(c)
                r[c] = float(v) if v not in (None, '') else None
            rows.append(r)
    return rows


def line_ids(xml_path):
    """楽譜の旋律・バスの線(T54 の既定 voice)の音符 ID の並び: dict(melody=[...], bass=[...])"""
    _, notes, _, _ = musicxml.read(xml_path)
    ls = si.score_lines(notes, 'voice')
    return {k: [n['note_id'] for n in ls[k]] for k in LINES}


def bar_starts(xml_path):
    """小節の頭の位置(四分音符、楽譜の頭が 0)の集合"""
    tpqn, _, _, measures = musicxml.read(xml_path)
    return {round(m['start'] / tpqn, 6) for m in measures}


def line_events(rows, ids):
    """線の音符 ID の並びのうち、演奏で正しく弾かれた音(status ok・発音時刻あり)を楽譜の順に。行の dict の list"""
    by = {r['note_id']: r for r in rows}
    out = []
    for i in ids:
        r = by.get(i)
        if r is not None and r.get('status') == 'ok' and r.get('onset') is not None and not r.get('ornament'):
            out.append(r)
    return out


def perf_sequences(evs, name, keysig=0, mode=0):
    """線の出来事(line_events)-> 流れ(KINDS)ごとの Sequence。出来事に楽譜の音符 ID を付ける。
    rhythm_*: 発音間隔の比の段階の符号を cpitch に。pitch_*: 音高を cpitch、比の段階の符号を dur に(onset は等間隔)。
    velocity・timing: 段階の符号を cpitch に。*_score は楽譜の時刻(四分音符)、*_perf は演奏の時刻(秒)から比を求める"""
    t_score = [Fraction(r['beat']).limit_denominator(960) for r in evs]
    t_perf = [r['onset'] for r in evs]

    def bins(ts):
        out = []
        for k in range(len(ts)):
            if k < 2:
                out.append(None)
            else:
                out.append(ratio_bin(ts[k] - ts[k - 1], ts[k - 1] - ts[k - 2]))
        return out

    b_s, b_p = bins(t_score), bins(t_perf)
    seqs = {}

    def mk(events):
        return mi.Sequence(name=name, events=events, keysig=keysig, mode=mode)

    for tag, bb in (('score', b_s), ('perf', b_p)):
        seqs[f'rhythm_{tag}'] = mk([mi.Event(onset=k * STEP, dur=STEP, pitch=ratio_code(b), note_ids=(r['note_id'],),
                                             label=('' if b is None else str(b)))
                                    for k, (r, b) in enumerate(zip(evs, bb))])
        seqs[f'pitch_{tag}'] = mk([mi.Event(onset=k * STEP, dur=Fraction(ratio_code(b), 24), pitch=int(r['pitch']),
                                            note_ids=(r['note_id'],), label=('' if b is None else str(b)))
                                   for k, (r, b) in enumerate(zip(evs, bb))])
    vb = [level(r.get('velocity_z'), VEL_WIDTH) for r in evs]
    tb = [level(r.get('timing_dev_ms'), TIMING_WIDTH_MS) for r in evs]
    seqs['velocity'] = mk([mi.Event(onset=k * STEP, dur=STEP, pitch=level_code(b), note_ids=(r['note_id'],), label=str(b))
                           for k, (r, b) in enumerate(zip(evs, vb)) if b is not None])
    seqs['timing'] = mk([mi.Event(onset=k * STEP, dur=STEP, pitch=level_code(b), note_ids=(r['note_id'],), label=str(b))
                         for k, (r, b) in enumerate(zip(evs, tb)) if b is not None])
    return seqs


# ---- 位置の印(解析 1 の説明変数・解析 2・3 の位置ごとの集計)

def positions(rows, bars):
    """行(note_table)ごとの位置の印: {note_id: dict(arrival, pre_cad, phrase_head, bar_head, beat_head, last2, near_cad, near_head)}"""
    cads = sorted({r['beat'] for r in rows if r.get('cadence')})
    last_bar = max(r['bar'] for r in rows if r.get('bar') is not None)
    out = {}
    for r in rows:
        b = r['beat']
        bar_head = round(b, 6) in bars
        btc = r.get('beats_to_cadence')
        arrival = bool(r.get('cadence'))
        bfp = r.get('beats_from_phrase_start')
        near_cad = any(abs(c - b) <= 2 + 1e-9 for c in cads)
        out[r['note_id']] = dict(
            arrival=arrival,
            pre_cad=(not arrival and btc is not None and 0 < btc <= 2 + 1e-9),
            phrase_head=(bfp is not None and abs(bfp) < 1e-9),
            bar_head=bar_head,
            beat_head=(not bar_head and abs(b - round(b)) < 1e-9),
            last2=(r.get('bar') is not None and r['bar'] >= last_bar - 1),
            near_cad=near_cad,
            near_head=(bfp is not None and bfp <= 2 + 1e-9))
    return out


def tricube_mean(x, v, half=TRICUBE_HALF):
    """x(拍、昇順でなくてよい)ごとに、前後 half 拍の三重立方重みの v の平均(v の None・nan は除く)"""
    x = np.asarray(x, float)
    v = np.array([np.nan if a is None else a for a in v], float)
    ok = ~np.isnan(v)
    out = np.full(len(x), np.nan)
    for i, x0 in enumerate(x):
        d = np.abs(x[ok] - x0)
        w = np.clip(1 - (d / half) ** 3, 0, None) ** 3
        if w.sum() > 0:
            out[i] = (w * v[ok]).sum() / w.sum()
    return out


# ---- 回帰(固定効果 + クラスター頑健な標準誤差。依存を足さず numpy で)

def ols_cluster(X, y, groups, names=None):
    """最小二乗と、クラスター頑健な標準誤差(CR1)。X は定数項を含む行列、groups はクラスターの名前の list。
    戻り値: dict(beta, se, names, n, clusters)"""
    X, y = np.asarray(X, float), np.asarray(y, float)
    n, k = X.shape
    xtx_inv = np.linalg.pinv(X.T @ X)
    beta = xtx_inv @ X.T @ y
    u = y - X @ beta
    meat = np.zeros((k, k))
    gs = {}
    for i, g in enumerate(groups):
        gs.setdefault(g, []).append(i)
    for idx in gs.values():
        s = X[idx].T @ u[idx]
        meat += np.outer(s, s)
    G = len(gs)
    c = (G / (G - 1)) * ((n - 1) / (n - k)) if G > 1 and n > k else 1.0
    V = c * xtx_inv @ meat @ xtx_inv
    return dict(beta=beta, se=np.sqrt(np.clip(np.diag(V), 0, None)), names=names, n=n, clusters=G,
                r2=1 - (u @ u) / (((y - y.mean()) ** 2).sum() or 1.0))


def design(data, x_cols, fe_col):
    """data: dict の list。x_cols の列と、fe_col(演奏など)の固定効果のダミー(最初の値を基準)と定数項の行列。戻り値: (X, 列の名前)"""
    levels = sorted({d[fe_col] for d in data})
    names = ['const'] + list(x_cols) + [f'{fe_col}={v}' for v in levels[1:]]
    X = np.zeros((len(data), len(names)))
    X[:, 0] = 1
    for i, d in enumerate(data):
        for j, c in enumerate(x_cols, 1):
            X[i, j] = float(d[c])
        if d[fe_col] != levels[0]:
            X[i, 1 + len(x_cols) + levels.index(d[fe_col]) - 1] = 1
    return X, names


def fit(data, y_col, x_cols, fe_col='performance', cluster_col='cluster'):
    """固定効果の回帰。x_cols の最初の列の係数・標準誤差・95% 区間を返す(ほかの係数も names と beta にある)"""
    data = [d for d in data if d.get(y_col) is not None and all(d.get(c) is not None for c in x_cols)
            and not any(isinstance(d.get(c), float) and math.isnan(d.get(c)) for c in [y_col] + list(x_cols))]
    if len(data) < len(x_cols) + 5:
        return None
    X, names = design(data, x_cols, fe_col)
    r = ols_cluster(X, [d[y_col] for d in data], [d[cluster_col] for d in data], names)
    b, s = r['beta'][1], r['se'][1]
    return dict(coef=float(b), se=float(s), lo=float(b - 1.96 * s), hi=float(b + 1.96 * s), n=r['n'], clusters=r['clusters'],
                r2=float(r['r2']), coefs={nm: float(v) for nm, v in zip(names, r['beta']) if not nm.startswith(fe_col)})
