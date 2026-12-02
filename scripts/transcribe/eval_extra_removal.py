#!/usr/bin/env python3
"""余分な音(楽譜にないモデルの音)を消す・つなぐ判定を、PEDB で評価する(T25)

採譜モデル(Kong)の出力を楽譜と対応付け(alignment.align)、楽譜のどの音とも対応しない音(余分な音)ごとに特徴を求め、
「消すのが正しいか」を予測する。正解は同時記録 MIDI: どの音とも対応しなければ採譜の誤り(消すのが正しい)。

今の規則(annotator/score.py、eval_score_autofix.py): 余分な音はすべて削除を提案し、種類で信頼度だけ変える
  再検出 同じ音高の直前の音が、この音の始まる直前(30ms 以内)に終わっている
  倍音   1〜2 オクターブ・12度下の音が ±50ms 以内に始まっている
  その他 それ以外
比べる判定: 特徴を組み合わせたロジスティック回帰(numpy だけ)。DEV の曲で学習・調整し、TEST の曲で報告する。
あわせて曲単位の交差検証(1曲抜き、全曲)の数字も出す(学習する曲と測る曲を分ける)。

割れた音をつなぐ(T22): 余分な音のすぐ前(または後ろ)に同じ高さの音があれば、消すかわりに1音にする提案がある。
つないだ音と、消したときに残る音を、同時記録 MIDI の離鍵(ペダルを離していた音)と音の終わり(ペダルで伸びた分を含む)と比べる。

特徴は演奏ごとに --cache に保存する(録音を読むので時間がかかる)。
前提: output/transcription/kong_frames/<演奏名>.npz(save_kong_frames.py)
使い方: python3 scripts/transcribe/eval_extra_removal.py [--data DIR] [--frames DIR] [--cache DIR]
"""
import argparse
import glob
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'src'))
from alignment import align, notation  # noqa: E402
from music_io import audio, midi, musicxml, pedb  # noqa: E402
from piano_transcribe import evaluate as ev, onset_check, refine  # noqa: E402

DEV_PIECES = ['bac-inv001', 'chp-etd003', 'moz-snt331-1', 'chp-nct002', 'deb-pld108', 'bet-snt014-1', 'sch-knd007']
KINDS = ['再検出', '倍音', 'その他']
CAP = 2.0   # 時間の特徴の上限(秒。前後に同じ高さの音がなければこの値)


def _cap(x):
    return float(min(CAP, max(-CAP, x)))


def perf_features(root, frames, p):
    """1演奏の余分な音の特徴。戻り値: dict(rows=[...], merges=[...])"""
    f = pedb.perf_files(root, p)
    z = np.load(os.path.join(frames, p + '.npz'))
    out = {k: z[k].astype(np.float32) for k in ('reg_onset_output', 'velocity_output', 'frame_output')}
    kn = z['notes'].astype(float)
    ref = midi.read_midi_notes(f['mid'])
    o = ev.constant_offset(kn, ref)
    ref = ref.copy()
    ref[:, :2] += o   # 正解を録音の時刻に直す
    rped = midi.read_midi_pedal(f['mid']) + o
    sound = ev.extend_by_pedal(ref, rped)
    pdown = lambda t: bool(((rped[:, 0] <= t) & (t < rped[:, 1])).any()) if len(rped) else False
    x, sr = audio.load_wav(f['wav'])
    xml = sorted(glob.glob(os.path.join(f['dir'], '*.xml')))[0]
    tpqn, score, dups = musicxml.load_musicxml(xml)

    order = np.lexsort((kn[:, 2], kn[:, 0]))   # align.align の演奏音の番号はこの並び
    sk = kn[order]
    pairs = ev.match_notes(sk, ref)
    ref_of = {e: r for e, r in pairs}   # 並べ替えた後の番号 -> 正解の番号
    rows, miss = align.align(tpqn, score, dups, kn)
    aligned = {r['id'] for r in rows if r['note_id'] in score}
    ev_t = {}
    for r in rows:
        if r['status'] == 0 and r['err'] == 0 and r['note_id'] in score:
            ev_t.setdefault(score[r['note_id']]['stime'] / tpqn, []).append(r['on'])
    tm = notation.TimeMap(list(ev_t), [float(np.median(v)) for v in ev_t.values()])
    beat_to_time = lambda b: float(np.interp(b, tm.b, tm.t)) if len(tm.b) > 1 else 0.0
    miss_t = [(score[i]['pitch'], beat_to_time(score[i]['stime'] / tpqn)) for i in miss if i in score]
    # 装飾(トリルなど)の近く: 装飾の付いた楽譜の音・装飾の実際の音・装飾音符に対応した演奏音の時刻
    orn_t = np.array([r['on'] for r in rows if r['note_id'] in score and
                      (r['status'] == 1 or score[r['note_id']]['ornament'] or score[r['note_id']]['kind'] != 'chord')])

    res, merges = [], []
    for r in rows:
        if r['note_id'] != '*':
            continue
        j = int(r['id'])
        on, off, pch, vel = sk[j]
        same = np.flatnonzero((sk[:, 2] == pch) & (np.arange(len(sk)) != j))
        before = same[sk[same, 0] < on]
        after = same[sk[same, 0] > on]
        k_prev = int(before[np.argmax(sk[before, 0])]) if len(before) else None
        k_next = int(after[np.argmin(sk[after, 0])]) if len(after) else None
        # 今の規則(score.py と同じ)
        prev_rule = np.flatnonzero((sk[:, 2] == pch) & (sk[:, 0] < on - 0.03) & (sk[:, 1] >= on - 0.03))
        harm_rule = np.any(np.isin(pch - sk[:, 2], [12, 19, 24]) & (np.abs(sk[:, 0] - on) <= 0.05))
        kind = '再検出' if len(prev_rule) else ('倍音' if harm_rule else 'その他')
        # 下の音(1〜2 オクターブ・12度下)で発音の近いもの
        low = np.flatnonzero(np.isin(pch - sk[:, 2], [12, 19, 24]) & (np.abs(sk[:, 0] - on) <= 0.1))
        kl = int(low[np.argmin(np.abs(sk[low, 0] - on))]) if len(low) else None
        # 録音の手がかり
        _, peak = refine.find_onset(out, pch, on, 0.03)
        k = int(pch) - refine.BEGIN_NOTE
        n0 = int(round(on * refine.FPS))
        fr = out['frame_output'][:, k]
        frame_pre = float(fr[max(0, n0 - 6):max(1, n0 - 1)].mean())   # 発音の 10〜60ms 前に、その高さが鳴っていたか
        on_low = float(out['reg_onset_output'][max(0, n0 - 3):n0 + 4, int(sk[kl, 2]) - refine.BEGIN_NOTE].max()) \
            if kl is not None else 0.0
        others = [int(q) for q in sk[(sk[:, 0] <= on + 0.05) & (sk[:, 1] >= on - 0.05) & (sk[:, 2] != pch), 2]]
        pf, pinfo = onset_check.partial_flux(x, sr, pch, on, 0.03, others)
        bf, binfo = onset_check.broadband_flux(x, sr, on, 0.03, pch)
        near_miss = min([abs(t - on) for q, t in miss_t if q == pch] + [CAP])
        near_miss_semi = min([abs(t - on) for q, t in miss_t if 0 < abs(q - pch) <= 2] + [CAP])
        res.append(dict(
            perf=p, piece=pedb.piece_of(p), kind=kind, error=bool(j not in ref_of),
            on=float(on), pitch=int(pch), vel=float(vel), dur=float(off - on),
            prev_dt=_cap(on - sk[k_prev, 0]) if k_prev is not None else CAP,
            prev_gap=_cap(on - sk[k_prev, 1]) if k_prev is not None else CAP,
            prev_dvel=float(vel - sk[k_prev, 3]) if k_prev is not None else 0.0,
            prev_aligned=k_prev in aligned if k_prev is not None else False,
            next_dt=_cap(sk[k_next, 0] - on) if k_next is not None else CAP,
            next_gap=_cap(sk[k_next, 0] - off) if k_next is not None else CAP,
            next_aligned=k_next in aligned if k_next is not None else False,
            low_dt=float(abs(sk[kl, 0] - on)) if kl is not None else 0.1,
            low_dvel=float(vel - sk[kl, 3]) if kl is not None else 0.0,
            low_interval=int(pch - sk[kl, 2]) if kl is not None else 0,
            low_onset=on_low, peak=float(peak), frame_pre=frame_pre,
            pf_found=bool(pf is not None and abs(pf - on) <= 0.02),
            pf_rise=float(pinfo['rise']) if pinfo['rise'] is not None else np.nan,
            pf_bands=int(pinfo['bands']),
            bb_found=bool(bf is not None and abs(bf - on) <= 0.02),
            bb_rise=float(binfo['rise']) if binfo['rise'] is not None else np.nan,
            density=int(np.sum(np.abs(sk[:, 0] - on) <= 0.05)) - 1,
            near_miss=_cap(near_miss), near_miss_semi=_cap(near_miss_semi),
            near_orn=_cap(np.min(np.abs(orn_t - on))) if len(orn_t) else CAP))
        # つなぐ提案(score.py と同じ選び方): 前の音(規則の再検出)か、この音の終わり +30ms 以内に始まる後ろの音
        nxt = np.flatnonzero((sk[:, 2] == pch) & (sk[:, 0] > on) & (sk[:, 0] <= off + 0.03))
        if len(prev_rule):
            kk, side = int(prev_rule[np.argmax(sk[prev_rule, 0])]), 'prev'
        elif len(nxt):
            kk, side = int(nxt[np.argmin(sk[nxt, 0])]), 'next'
        else:
            continue
        a, b = (kk, j) if side == 'prev' else (j, kk)
        rk = ref_of.get(kk)
        merges.append(dict(
            perf=p, piece=pedb.piece_of(p), side=side, error=bool(j not in ref_of), other_real=rk is not None,
            other_aligned=bool(kk in aligned),
            # 消したときに残る音(相手の音そのまま)と、つないだ音(最初の発音、最後の離鍵)
            del_on=float(sk[kk, 0]), del_off=float(sk[kk, 1]),
            mrg_on=float(sk[a, 0]), mrg_off=float(max(sk[a, 1], sk[b, 1])),
            ref_on=float(ref[rk, 0]) if rk is not None else np.nan,
            ref_off=float(ref[rk, 1]) if rk is not None else np.nan,
            ref_sound=float(sound[rk, 1]) if rk is not None else np.nan,
            ref_pedal=pdown(ref[rk, 1]) if rk is not None else False))
    return dict(rows=res, merges=merges)


def load_all(root, frames, cache, perfs):
    os.makedirs(cache, exist_ok=True)
    R, M = [], []
    for i, p in enumerate(perfs):
        path = os.path.join(cache, p + '.json')
        if not os.path.exists(path):
            d = perf_features(root, frames, p)
            with open(path, 'w') as fp:
                json.dump(d, fp, ensure_ascii=False)
            print(f'[{i + 1}/{len(perfs)}] {p}: 余分な音 {len(d["rows"])}', file=sys.stderr, flush=True)
        with open(path) as fp:
            d = json.load(fp)
        R += d['rows']
        M += d['merges']
    return R, M


# ---- 判定器 ----
# 特徴(数値)。時間は対数、山の前後の比は対数で入れる
def design(R, names):
    cols = []
    for nm in names:
        if nm == 'kind_redetect':
            v = [r['kind'] == '再検出' for r in R]
        elif nm == 'kind_harmonic':
            v = [r['kind'] == '倍音' for r in R]
        elif nm in ('prev_dt', 'next_dt', 'near_miss', 'near_miss_semi', 'near_orn', 'dur', 'low_dt'):
            v = [np.log(max(r[nm], 0.005)) for r in R]
        elif nm in ('prev_gap', 'next_gap'):
            v = [np.sign(r[nm]) * np.log1p(abs(r[nm]) / 0.01) for r in R]
        elif nm in ('pf_rise', 'bb_rise'):
            v = [np.log(r[nm]) if r[nm] is not None and np.isfinite(r[nm]) and r[nm] > 0 else 0.0 for r in R]
        elif nm == 'has_low':
            v = [r['low_interval'] > 0 for r in R]
        else:
            v = [r[nm] for r in R]
        cols.append(np.asarray(v, float))
    return np.stack(cols, 1)


FEATURES = {
    '規則の種類だけ': ['kind_redetect', 'kind_harmonic'],
    '音だけ(時間の並び)': ['kind_redetect', 'kind_harmonic', 'prev_dt', 'prev_gap', 'prev_dvel', 'next_dt', 'next_gap',
                     'has_low', 'low_dt', 'low_dvel', 'vel', 'dur', 'pitch', 'density'],
    '+ 採譜モデルの出力': ['kind_redetect', 'kind_harmonic', 'prev_dt', 'prev_gap', 'prev_dvel', 'next_dt', 'next_gap',
                     'has_low', 'low_dt', 'low_dvel', 'vel', 'dur', 'pitch', 'density', 'peak', 'frame_pre',
                     'low_onset'],
    '+ 録音の立ち上がり': ['kind_redetect', 'kind_harmonic', 'prev_dt', 'prev_gap', 'prev_dvel', 'next_dt', 'next_gap',
                     'has_low', 'low_dt', 'low_dvel', 'vel', 'dur', 'pitch', 'density', 'peak', 'frame_pre',
                     'low_onset', 'pf_found', 'pf_rise', 'bb_found', 'bb_rise'],
    '+ 楽譜の文脈': ['kind_redetect', 'kind_harmonic', 'prev_dt', 'prev_gap', 'prev_dvel', 'next_dt', 'next_gap',
                'has_low', 'low_dt', 'low_dvel', 'vel', 'dur', 'pitch', 'density', 'peak', 'frame_pre',
                'low_onset', 'pf_found', 'pf_rise', 'bb_found', 'bb_rise', 'prev_aligned', 'next_aligned',
                'near_miss', 'near_miss_semi', 'near_orn'],
}


def fit_logistic(X, y, l2=1.0, iters=50):
    """L2 正則化つきロジスティック回帰(ニュートン法)。X は標準化して切片を足す。戻り値: 予測の関数"""
    mu, sd = X.mean(0), X.std(0) + 1e-9
    Z = np.hstack([np.ones((len(X), 1)), (X - mu) / sd])
    w = np.zeros(Z.shape[1])
    reg = np.full(Z.shape[1], l2)
    reg[0] = 0
    for _ in range(iters):
        p = 1 / (1 + np.exp(-np.clip(Z @ w, -30, 30)))
        g = Z.T @ (p - y) + reg * w
        H = (Z * (p * (1 - p))[:, None]).T @ Z + np.diag(reg) + 1e-9 * np.eye(len(w))
        step = np.linalg.solve(H, g)
        w -= step
        if np.abs(step).max() < 1e-6:
            break
    pred = lambda X2: 1 / (1 + np.exp(-np.clip(np.hstack([np.ones((len(X2), 1)), (X2 - mu) / sd]) @ w, -30, 30)))
    pred.w, pred.mu, pred.sd = w, mu, sd
    return pred


def by_piece_cv(R, names, l2):
    """曲単位の交差検証(1曲抜き)の予測"""
    X, y = design(R, names), np.array([r['error'] for r in R], float)
    pc = np.array([r['piece'] for r in R])
    s = np.zeros(len(R))
    for q in np.unique(pc):
        tr = pc != q
        s[~tr] = fit_logistic(X[tr], y[tr], l2)(X[~tr])
    return s


def auc(s, y):
    y = np.asarray(y, bool)
    if y.all() or not y.any():
        return np.nan
    r = np.argsort(np.argsort(s)) + 1.0
    # 同じ値は平均の順位にする
    _, inv, cnt = np.unique(s, return_inverse=True, return_counts=True)
    sums = np.bincount(inv, r)
    r = (sums / cnt)[inv]
    return (r[y].sum() - y.sum() * (y.sum() + 1) / 2) / (y.sum() * (~y).sum())


def operating(s, y, thr):
    """しきい値 thr 以上を消すとき: (消す数, 消すのが正しい割合, 拾えた誤りの割合, 本物を消した数)"""
    y = np.asarray(y, bool)
    d = s >= thr
    return d.sum(), (y[d].mean() if d.any() else np.nan), (d & y).sum() / max(y.sum(), 1), (d & ~y).sum()


def thr_for_precision(s, y, target):
    """消すのが正しい割合が target 以上になる最も低いしきい値(DEV で決める)"""
    y = np.asarray(y, bool)
    o = np.argsort(-s)
    prec = np.cumsum(y[o]) / np.arange(1, len(y) + 1)
    ok = np.flatnonzero(prec >= target)
    return float(s[o][ok.max()]) if len(ok) else 1.01


def pct(x):
    return f'{x:6.1%}' if np.isfinite(x) else '     -'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--data')
    ap.add_argument('--frames', default='output/transcription/kong_frames')
    ap.add_argument('--cache', default='output/transcription/extra_features')
    ap.add_argument('--l2', type=float, default=None, help='正則化の強さ(省略時は DEV の1曲抜きで選ぶ)')
    a = ap.parse_args()
    root = pedb.data_dir(a.data)
    perfs = [p for p in pedb.list_performances(root) if os.path.exists(os.path.join(a.frames, p + '.npz'))]
    R, M = load_all(root, a.frames, a.cache, perfs)
    is_dev = np.array([r['piece'] in DEV_PIECES for r in R])
    y = np.array([r['error'] for r in R], bool)
    kind = np.array([r['kind'] for r in R])
    Rd = [r for r, d in zip(R, is_dev) if d]
    Rt = [r for r, d in zip(R, is_dev) if not d]
    yd, yt, kt = y[is_dev], y[~is_dev], kind[~is_dev]
    n_dev = len({r['perf'] for r in Rd})
    n_test = len({r['perf'] for r in Rt})
    print(f'== 演奏 {len(perfs)}(DEV {n_dev}、TEST {n_test})、余分な音 {len(R):,}(DEV {len(Rd):,}、TEST {len(Rt):,}) ==')

    print('\n1. 今の規則(すべて削除を提案。種類は信頼度だけ)— TEST')
    print('  種類     数     うち採譜の誤り(= 消すのが正しい割合)')
    for k in KINDS:
        m = kt == k
        print(f'  {k:4}  {m.sum():6,}   {pct(yt[m].mean())}')
    print(f'  全体  {len(yt):6,}   {pct(yt.mean())}')

    # 正則化の強さと特徴の組を DEV の1曲抜きで選ぶ
    print('\n2. 判定器の比較(AUC)。DEV は DEV の中の1曲抜き、TEST は DEV で学習したもの、全曲は1曲抜き')
    l2s = [a.l2] if a.l2 is not None else [0.1, 1, 10, 100]
    best = {}
    print('  特徴の組                 l2     DEV(1曲抜き)  TEST     全曲(1曲抜き)')
    for nm, names in FEATURES.items():
        cv = {l2: auc(by_piece_cv(Rd, names, l2), yd) for l2 in l2s}
        l2 = max(cv, key=cv.get)
        f = fit_logistic(design(Rd, names), yd.astype(float), l2)
        st = f(design(Rt, names))
        sa = by_piece_cv(R, names, l2)
        best[nm] = (l2, f, st, sa)
        print(f'  {nm:20} {l2:6g}   {cv[l2]:.3f}         {auc(st, yt):.3f}    {auc(sa, y):.3f}')
    for k in KINDS:
        m = kt == k
        print(f'  TEST の {k}: ' + '  '.join(f'{nm} {auc(best[nm][2][m], yt[m]):.3f}' for nm in FEATURES))

    main_nm = '+ 楽譜の文脈'
    l2, f, st, sa = best[main_nm]
    sd = by_piece_cv(Rd, FEATURES[main_nm], l2)
    print(f'\n3. 判定器「{main_nm}」で消す音を選ぶ(しきい値は DEV の1曲抜きの予測で、消すのが正しい割合が目標に届く最低の値)— TEST')
    print('  目標     しきい値   消す数   消すのが正しい  拾えた誤り  本物を消した数')
    n, pr, rc, fp = operating(np.ones(len(yt)), yt, 0.5)
    print(f'  今の規則(全部)       {n:6,}   {pct(pr)}         {pct(rc)}      {fp:5,}')
    for tgt in [0.90, 0.95, 0.98]:
        th = thr_for_precision(sd, yd, tgt)
        n, pr, rc, fp = operating(st, yt, th)
        print(f'  {tgt:.0%}      {th:.3f}    {n:6,}   {pct(pr)}         {pct(rc)}      {fp:5,}')
    print('  種類ごと(目標 95%):')
    th = thr_for_precision(sd, yd, 0.95)
    for k in KINDS:
        m = kt == k
        n, pr, rc, fp = operating(st[m], yt[m], th)
        print(f'    {k:4} {m.sum():5,} 音: 消す {n:5,}  正しい {pct(pr)}  拾えた誤り {pct(rc)}  本物を消した {fp:4,}'
              f'(今の規則: 正しい {pct(yt[m].mean())})')
    print('  信頼度の段(TEST の予測確率ごとの、消すのが正しい割合):')
    for lo, hi in [(0, .5), (.5, .8), (.8, .9), (.9, .95), (.95, .98), (.98, 1.01)]:
        m = (st >= lo) & (st < hi)
        print(f'    {lo:.2f}〜{min(hi, 1):.2f}: {m.sum():5,} 音  {pct(yt[m].mean() if m.any() else np.nan)}')

    print('\n3b. 発音の出力の山(peak)だけの段(学習なし。段の区切りは DEV を見て決めた)— DEV / TEST の消すのが正しい割合')
    pk_d = np.array([r['peak'] for r in Rd])
    pk_t = np.array([r['peak'] for r in Rt])
    for lo, hi in [(0, .5), (.5, .6), (.6, .7), (.7, .8), (.8, .9), (.9, 1.01)]:
        a_, b_ = (pk_d >= lo) & (pk_d < hi), (pk_t >= lo) & (pk_t < hi)
        print(f'  {lo:.1f}〜{min(hi, 1):.1f}: DEV {a_.sum():5,} 音 {pct(yd[a_].mean() if a_.any() else np.nan)}   '
              f'TEST {b_.sum():5,} 音 {pct(yt[b_].mean() if b_.any() else np.nan)}   ' +
              '  '.join(f'{k} {((kt == k) & b_).sum()}/{pct(yt[(kt == k) & b_].mean())}' for k in KINDS
                        if ((kt == k) & b_).any()))
    for th in [0.7, 0.9]:
        n, pr, rc, fp = operating(-pk_t, yt, -th + 1e-9)
        print(f'  peak < {th}: 消す {n:,}  正しい {pct(pr)}  拾えた誤り {pct(rc)}  本物を消した {fp:,}')
    m = pk_t >= 0.9
    print(f'  peak ≥ 0.9: {m.sum():,} 音のうち採譜の誤り {pct(yt[m].mean())}(残すほうがよい)')

    print('\n4. 効く特徴(DEV 全体で学習した標準化係数。正は「消すのが正しい」寄り)')
    names = FEATURES[main_nm]
    for i in np.argsort(-np.abs(f.w[1:])):
        print(f'  {names[i]:16} {f.w[1 + i]:+.2f}')
    print('  1つずつ抜いたときの TEST の AUC の下がり方:')
    base = auc(st, yt)
    drops = []
    for nm in names:
        rest = [q for q in names if q != nm]
        f2 = fit_logistic(design(Rd, rest), yd.astype(float), l2)
        drops.append((base - auc(f2(design(Rt, rest)), yt), nm))
    print('  ' + '  '.join(f'{nm} {d:+.3f}' for d, nm in sorted(drops, reverse=True)[:8]))

    print('\n5. つなぐ(T22)か消すか — TEST。相手の音が本物(同時記録 MIDI と対応)の場合')
    Mt = [m for m in M if m['piece'] not in DEV_PIECES]
    for side, label in [('prev', '前の音とつなぐ'), ('next', '後ろの音とつなぐ')]:
        G = [m for m in Mt if m['side'] == side]
        if not G:
            continue
        err = np.array([m['error'] for m in G])
        print(f'  {label}: {len(G):,} 件、余分な音が採譜の誤り {err.mean():.1%}、相手の音が本物 '
              f'{np.mean([m["other_real"] for m in G]):.1%}')
        H = [m for m in G if m['other_real'] and m['error']]
        if not H:
            continue
        for ped, pl in [(False, 'ペダルを離していた(離鍵が観測できる)'), (True, 'ペダルを踏んでいた')]:
            S = [m for m in H if m['ref_pedal'] == ped]
            if not S:
                continue
            g = lambda key, refk: np.array([abs(m[key] - m[refk]) * 1000 for m in S])
            dk, mk = g('del_off', 'ref_off'), g('mrg_off', 'ref_off')
            ds, ms = g('del_off', 'ref_sound'), g('mrg_off', 'ref_sound')
            do, mo = g('del_on', 'ref_on'), g('mrg_on', 'ref_on')
            print(f'    {pl}: {len(S):,} 件')
            print(f'      離鍵の絶対誤差の中央値   消す {np.median(dk):6.0f} ms  つなぐ {np.median(mk):6.0f} ms'
                  f'(つなぐほうが近い {np.mean(mk < dk):.0%})')
            print(f'      音の終わりとの誤差       消す {np.median(ds):6.0f} ms  つなぐ {np.median(ms):6.0f} ms'
                  f'(つなぐほうが近い {np.mean(ms < ds):.0%})')
            print(f'      発音の絶対誤差の中央値   消す {np.median(do):6.1f} ms  つなぐ {np.median(mo):6.1f} ms'
                  f'(50ms を超える {np.mean(mo > 50):.0%})')
        R2 = [m for m in G if not m['error']]
        print(f'    余分な音が本物(つなぐと本物の音が1つ減る): {len(R2):,} 件')
        if side == 'next':
            gap = np.array([m['del_on'] - m['mrg_on'] for m in G])
            print(f'    余分な音から後ろの音の発音までの間隔: 中央値 {np.median(gap) * 1000:.0f} ms'
                  f'(10〜90% 点 {np.percentile(gap, 10) * 1000:.0f}〜{np.percentile(gap, 90) * 1000:.0f} ms)')
            for lo, hi in [(0, .15), (.15, .5), (.5, 99)]:
                s = (gap >= lo) & (gap < hi)
                if s.any():
                    print(f'      {lo * 1000:.0f}〜{"" if hi > 9 else f"{hi * 1000:.0f}"} ms: {s.sum():,} 件、'
                          f'余分な音が採譜の誤り {err[s].mean():.1%}')


if __name__ == '__main__':
    main()
