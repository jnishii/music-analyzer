#!/usr/bin/env python3
"""楽譜を手がかりにした、抜けた弱い音の拾い直しの評価(PEDB)

採譜モデル(Kong)の出力を楽譜と対応付け(alignment.align)、楽譜にあって対応しない音(抜けの候補)ごとに、
楽譜から予測した時刻の付近の手がかりを求め、「足すか」「どこに置くか」「ベロシティ」の決め方を比べる。

手がかり(予測時刻 ±100ms)
  kong     モデルの発音の出力(reg_onset_output)の山の高さと位置(refine.find_onset。今の規則)
  frame    モデルのフレームの出力(frame_output)の最大値と、山の前後の差
  partial  その音高の倍音の帯域の振幅の増え方(onset_check.partial_flux)の位置と前後の比
  broad    全帯域のパワーの増え方(onset_check.broadband_flux)の前後の比
  harm     その音高の倍音の構造との一致: 倍音の位置(±1/4 半音)と倍音の間((h+1/2)f0)の帯域の振幅を、
           候補の時刻の前後で比べる(倍音の位置だけが増えたか、倍音の位置が間より強いか)
  文脈     同じ音高の音がすでに鳴っているか、近くのモデルの音の数、楽譜の和音の大きさ・和音の中の位置
正解: 同時記録MIDI と matchファイル。
  弾かれていた = その楽譜の音(同じ音の重複を含む)が match で演奏音と対応している
  足すのが正しい = 弾かれていて、置いた時刻が正しい発音(録音の時刻に直したもの)から 50ms 以内
判定: 今の規則(発音の山の高さ ≥ τ)、しきい値の組み合わせ、ロジスティック回帰(numpy、L2)。
  しきい値・正則化・判定器の学習は DEV の曲だけ(正則化は DEV の中の1曲抜き)で決め、TEST で報告する。
ベロシティ: 足すのが正しい音で、A(モデルのベロシティ出力をその位置で読む)、B(倍音エネルギー、velocity.py)、
  近くの音の中央値、それらと手がかりからの線形回帰(DEV で学習)を、演奏内で標準化した値(z)で比べる。

演奏ごとの特徴は --cache に保存する(録音の読み込みと信号処理が重いため。作り直すときは消す)。
前提: output/transcription/kong_frames/<演奏名>.npz(save_kong_frames.py)
使い方: python3 scripts/transcribe/eval_missing_recovery.py [--cache DIR] [--data ...] [--frames ...]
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
from piano_transcribe import evaluate as ev, onset_check, refine, velocity  # noqa: E402

DEV_PIECES = ['bac-inv001', 'chp-etd003', 'moz-snt331-1', 'chp-nct002', 'deb-pld108', 'bet-snt014-1', 'sch-knd007']
SEARCH = 0.1        # 予測時刻からの探す範囲(今の規則と同じ)
TOL = 0.05          # 置いた時刻が正しいとみなす差
WEAK = 0.02         # これ未満は発音の出力の手がかりなし(refine.py と同じ)
CACHE_VERSION = 2
KEYS = ('reg_onset_output', 'velocity_output', 'frame_output')


# ---------------------------------------------------------------- 特徴

def harmonic_features(x, sr, pitch, t, others):
    """倍音の構造との一致。t の前と後の窓で、倍音の位置と倍音の間の帯域の振幅を比べる(dB)。
    ほかの音の倍音と重なる倍音は除く(onset_check と同じ規則。すべて除かれたら除かずに使う)。
    窓の長さは基本周期の 8 倍(30〜150ms)"""
    f0 = onset_check.midi_hz(pitch)
    bands = onset_check._harmonic_bands(pitch, sr, [q for q in others if int(q) != int(pitch)])
    use = [f for _, f, ex in bands if not ex] or [f for _, f, _ in bands]
    res = dict(h_gain=np.nan, i_gain=np.nan, h_contrast=np.nan, h_contrast_change=np.nan, h_level=np.nan,
               h_bands=len(use))
    if not use:
        return res
    L = float(np.clip(8 / f0, 0.03, 0.15))
    n = int(round(L * sr))
    times = np.array([t - L / 2 - 0.005, t + L / 2 + 0.01])   # 前の窓 / 後の窓の中心
    hb, ib = [], []
    for f in use:
        hb.append(onset_check._band_amplitude(x, sr, times, n, f * 2 ** (-1 / 48), f * 2 ** (1 / 48)))
        g = f + f0 / 2
        if g < sr / 2:
            ib.append(onset_check._band_amplitude(x, sr, times, n, g * 2 ** (-1 / 48), g * 2 ** (1 / 48)))
    db = lambda v: 20 * np.log10(np.asarray(v) + 1e-9)
    H, I = db(hb), db(ib) if ib else None   # 形 (帯域, 前後)
    res['h_gain'] = float(np.mean(H[:, 1] - H[:, 0]))
    res['h_level'] = float(db(np.sqrt(np.sum(np.asarray(hb)[:, 1] ** 2))))
    if I is not None:
        res['i_gain'] = float(np.mean(I[:, 1] - I[:, 0]))
        res['h_contrast'] = float(np.mean(H[:, 1]) - np.mean(I[:, 1]))
        res['h_contrast_change'] = res['h_contrast'] - float(np.mean(H[:, 0]) - np.mean(I[:, 0]))
    return res


def perf_features(root, frames, p):
    """演奏 p の抜けの候補ごとの特徴(dict のリスト)と、演奏ごとの値"""
    f = pedb.perf_files(root, p)
    z = np.load(os.path.join(frames, p + '.npz'))
    out = {k: z[k].astype(np.float32) for k in KEYS}
    kn = np.asarray(z['notes'], float)
    ref = midi.read_midi_notes(f['mid'])
    o = ev.constant_offset(kn, ref)
    xml = sorted(glob.glob(os.path.join(f['dir'], '*.xml')))[0]
    tpqn, score, dups = musicxml.load_musicxml(xml)
    match, _ = pedb.load_match(f['match'])
    played = {}   # 楽譜の音 -> (弾かれた発音時刻(録音の時刻), ベロシティ)
    for m in match:
        if m['note_id'] != '*' and m['status'] == 0:
            played.setdefault(m['note_id'], (m['on'] + o, m['vel']))
    groups = {i: g for g in dups for i in g}
    rows, miss = align.align(tpqn, score, dups, kn)
    ev_t = {}
    for r in rows:
        if r['status'] == 0 and r['err'] == 0 and r['note_id'] in score:
            ev_t.setdefault(score[r['note_id']]['stime'] / tpqn, []).append(r['on'])
    tm = notation.TimeMap(list(ev_t), [float(np.median(v)) for v in ev_t.values()])
    chords = {}
    for i, n in score.items():
        if n['kind'] == 'chord':
            chords.setdefault(n['stime'], []).append(n['pitch'])
    x, sr = audio.load_wav(f['wav'])
    av = velocity.AcousticVelocity(x, sr).fit(kn[:, 2], kn[:, 0], kn[:, 3]) if sr == velocity.SR else None
    res = []
    for i in miss:
        n = score.get(i)
        if n is None or n['kind'] != 'chord':
            continue
        pch = int(n['pitch'])
        pred = float(np.interp(n['stime'] / tpqn, tm.b, tm.t))
        truth = next((played[g] for g in groups.get(i, [i]) if g in played), None)
        t_k, e = refine.find_onset(out, pch, pred, SEARCH)
        k = pch - refine.BEGIN_NOTE
        fr = out['frame_output'][:, k] if 0 <= k < 88 else np.zeros(len(out['frame_output']))
        seg = lambda a, b: fr[max(0, int(a * 100)):max(int(a * 100) + 1, int(b * 100))]
        tc = t_k if e >= WEAK else pred
        f_max = float(seg(pred - SEARCH, pred + SEARCH + 0.05).max())
        f_pre = float(seg(tc - 0.1, tc - 0.03).mean()) if tc > 0.1 else 0.0
        f_post = float(seg(tc, tc + 0.1).mean())
        near = (kn[:, 0] <= pred + 0.15) & (kn[:, 1] >= pred - 0.15)
        others = sorted({int(q) for q in kn[near, 2] if int(q) != pch})
        # 倍音の帯域から除くほかの音: 鳴っている音すべて(onset_check と画面の今の使い方)では、和音や多声の中で
        # ほとんどの倍音が除かれてしまう。立ち上がりを作るのは付近で発音した音だけなので、それだけを除く版も求める
        on_near = np.abs(kn[:, 0] - pred) <= SEARCH + 0.05
        others_on = sorted({int(q) for q in kn[on_near, 2] if int(q) != pch})
        tp_s, pinfo_s = onset_check.partial_flux(x, sr, pch, pred, SEARCH, others)
        tp, pinfo = onset_check.partial_flux(x, sr, pch, pred, SEARCH, others_on)
        tb, binfo = onset_check.broadband_flux(x, sr, pred, SEARCH, pch)
        th = tp if tp is not None else tc   # 倍音の構造を見る時刻
        hf = harmonic_features(x, sr, pch, th, others_on)
        same = kn[kn[:, 2] == pch]
        ch = sorted(chords.get(n['stime'], [pch]))
        w = np.abs(kn[:, 0] - pred) <= 0.5
        res.append(dict(
            perf=p, note_id=i, pitch=pch, pred=pred, played=truth is not None,
            t_true=truth[0] if truth else None, v_true=truth[1] if truth else None,
            e=e, t_kong=t_k, vel_kong=refine.velocity_at(out, pch, t_k), vel_pred=refine.velocity_at(out, pch, pred),
            f_max=f_max, f_pre=f_pre, f_post=f_post,
            t_partial=tp, partial_rise=pinfo['rise'], partial_bands=pinfo['bands'], partial_excluded=pinfo['excluded'],
            t_partial_s=tp_s, partial_rise_s=pinfo_s['rise'], partial_bands_s=pinfo_s['bands'],
            t_broad=tb, broad_rise=binfo['rise'],
            vel_B=float(av.predict([pch], [th])[0]) if av is not None else None,
            **hf,
            same_near=bool(np.any(np.abs(same[:, 0] - pred) <= SEARCH)),
            sounding=bool(np.any((same[:, 0] < pred - 0.03) & (same[:, 1] > pred))),
            n_others=len(others), n_others_on=len(others_on), n_onsets=int(np.sum(np.abs(kn[:, 0] - pred) <= 0.05)),
            chord_size=len(ch), chord_top=pch == ch[-1], chord_bottom=pch == ch[0],
            vel_near=float(np.median(kn[w, 3])) if w.any() else float(np.median(kn[:, 3]))))
    stats = dict(n_score=sum(1 for s in score.values() if s['kind'] == 'chord'), n_kong=len(kn),
                 kong_mean=float(kn[:, 3].mean()), kong_std=float(kn[:, 3].std() or 1),
                 ref_mean=float(ref[:, 3].mean()), ref_std=float(ref[:, 3].std() or 1))
    return res, stats


def load_all(root, frames, cache, perfs):
    os.makedirs(cache, exist_ok=True)
    rows, stats = [], {}
    for j, p in enumerate(perfs):
        path = os.path.join(cache, p + '.json')
        d = None
        if os.path.exists(path):
            d = json.load(open(path))
            if d.get('version') != CACHE_VERSION:
                d = None
        if d is None:
            r, s = perf_features(root, frames, p)
            d = dict(version=CACHE_VERSION, rows=r, stats=s)
            json.dump(d, open(path, 'w'), default=float)
            print(f'  [{j + 1}/{len(perfs)}] {p}: 候補 {len(r)}', flush=True)
        rows += d['rows']
        stats[p] = d['stats']
    return rows, stats


# ---------------------------------------------------------------- 判定器

def nz(v, fill):
    return fill if v is None or (isinstance(v, float) and np.isnan(v)) else float(v)


FEATURES = {   # 名前 -> 候補の行から値を作る関数(欠けは中立の値で埋める)
    'log_e': lambda r: np.log10(r['e'] + 1e-3),
    'log_f_max': lambda r: np.log10(r['f_max'] + 1e-3),
    'f_rise': lambda r: r['f_post'] - r['f_pre'],
    'has_partial': lambda r: float(r['t_partial'] is not None),
    'log_partial_rise': lambda r: np.log10(max(nz(r['partial_rise'], 1.0), 1e-3)),
    'partial_dist': lambda r: abs(r['t_partial'] - r['pred']) if r['t_partial'] is not None else SEARCH,
    'log_broad_rise': lambda r: np.log10(max(nz(r['broad_rise'], 1.0), 1e-3)),
    'has_partial_s': lambda r: float(r['t_partial_s'] is not None),
    'log_partial_rise_s': lambda r: np.log10(max(nz(r['partial_rise_s'], 1.0), 1e-3)),
    'h_gain': lambda r: nz(r['h_gain'], 0.0),
    'i_gain': lambda r: nz(r['i_gain'], 0.0),
    'h_contrast': lambda r: nz(r['h_contrast'], 0.0),
    'h_contrast_change': lambda r: nz(r['h_contrast_change'], 0.0),
    'kong_dist': lambda r: abs(r['t_kong'] - r['pred']),
    'same_near': lambda r: float(r['same_near']),
    'sounding': lambda r: float(r['sounding']),
    'n_others': lambda r: r['n_others'],
    'chord_size': lambda r: r['chord_size'],
    'chord_inner': lambda r: float(not r['chord_top'] and not r['chord_bottom']),
    'pitch': lambda r: (r['pitch'] - 60) / 12,
}
FEATURE_LABELS = {
    'log_e': '発音の出力の山の高さ(log)', 'log_f_max': 'フレームの出力の最大(log)', 'f_rise': 'フレームの出力の前後の差',
    'has_partial': '倍音の帯域の立ち上がりがある', 'log_partial_rise': '倍音の帯域の前後の比(log)',
    'partial_dist': '倍音の帯域の立ち上がりと予測時刻の差', 'log_broad_rise': '全帯域の前後の比(log)',
    'has_partial_s': '倍音の帯域の立ち上がりがある(鳴っている音をすべて除く版)',
    'log_partial_rise_s': '倍音の帯域の前後の比(log、鳴っている音をすべて除く版)',
    'h_gain': '倍音の位置の増え方(dB)', 'i_gain': '倍音の間の増え方(dB)', 'h_contrast': '倍音の位置と間の差(後, dB)',
    'h_contrast_change': '倍音の位置と間の差の増え方(dB)', 'kong_dist': '発音の山と予測時刻の差',
    'same_near': '同じ音高のモデルの音が ±100ms にある', 'sounding': '同じ音高の音が鳴っている途中',
    'n_others': '付近で鳴っているほかの音の数', 'chord_size': '楽譜の和音の音の数', 'chord_inner': '和音の内声',
    'pitch': '音高',
}
CUES = {   # 手がかりの組(判定器に入れる特徴)
    '今の手がかり(発音の山)': ['log_e', 'kong_dist'],
    '+ フレームの出力': ['log_e', 'kong_dist', 'log_f_max', 'f_rise'],
    '+ 倍音の帯域の立ち上がり': ['log_e', 'kong_dist', 'has_partial', 'log_partial_rise', 'partial_dist', 'log_broad_rise'],
    '+ 倍音の構造': ['log_e', 'kong_dist', 'h_gain', 'i_gain', 'h_contrast', 'h_contrast_change'],
    '+ 文脈': ['log_e', 'kong_dist', 'same_near', 'sounding', 'n_others', 'chord_size', 'chord_inner', 'pitch'],
    '+ 倍音の帯域(鳴っている音をすべて除く版)': ['log_e', 'kong_dist', 'has_partial_s', 'log_partial_rise_s'],
    'すべて': list(FEATURES),
    '録音の手がかりだけ(モデルの出力なし)': ['has_partial', 'log_partial_rise', 'partial_dist', 'log_broad_rise',
                                       'h_gain', 'i_gain', 'h_contrast', 'h_contrast_change'],
}


def matrix(rows, names):
    return np.array([[FEATURES[k](r) for k in names] for r in rows], float)


def fit_logistic(X, y, lam):
    """L2 つきのロジスティック回帰(ニュートン法)。X は標準化済み。戻り値: 係数(先頭が切片)"""
    A = np.hstack([np.ones((len(X), 1)), X])
    w = np.zeros(A.shape[1])
    R = lam * np.eye(A.shape[1])
    R[0, 0] = 1e-4   # 切片はほぼ正則化しない(片方の組しかないときに解けるように少しだけ)
    for _ in range(50):
        p = 1 / (1 + np.exp(-A @ w))
        g = A.T @ (p - y) + R @ w
        H = (A * (p * (1 - p))[:, None]).T @ A + R
        step = np.linalg.solve(H, g)
        w -= step
        if np.max(np.abs(step)) < 1e-8:
            break
    return w


class Logistic:
    def __init__(self, names, lam):
        self.names, self.lam = names, lam

    def fit(self, rows, y):
        X = matrix(rows, self.names)
        self.mu, self.sd = X.mean(0), X.std(0) + 1e-9
        self.w = fit_logistic((X - self.mu) / self.sd, np.asarray(y, float), self.lam)
        return self

    def predict(self, rows):
        X = (matrix(rows, self.names) - self.mu) / self.sd
        return 1 / (1 + np.exp(-(self.w[0] + X @ self.w[1:])))


def auc(s, y):
    s, y = np.asarray(s, float), np.asarray(y, bool)
    if y.all() or (~y).all():
        return float('nan')
    r = np.argsort(np.argsort(s, kind='stable'), kind='stable') + 1.0
    for v in np.unique(s):   # 同じ値は平均の順位
        k = s == v
        r[k] = r[k].mean()
    return float((r[y].sum() - y.sum() * (y.sum() + 1) / 2) / (y.sum() * (~y).sum()))


def lopo(rows, y, names, lam):
    """曲単位の1曲抜きの確率(DEV の中で正則化を選ぶため)"""
    pieces = np.array([pedb.piece_of(r['perf']) for r in rows])
    s = np.zeros(len(rows))
    for pc in np.unique(pieces):
        tr, te = pieces != pc, pieces == pc
        if len(np.unique(np.asarray(y)[tr])) < 2:
            s[te] = np.mean(np.asarray(y)[tr])
            continue
        m = Logistic(names, lam).fit([r for r, k in zip(rows, tr) if k], np.asarray(y)[tr])
        s[te] = m.predict([r for r, k in zip(rows, te) if k])
    return s


# ---------------------------------------------------------------- 置く時刻

def place(r, how):
    """候補を置く時刻。kong: 発音の山(今の規則)、kong>pred: 山があれば山・なければ予測時刻(今の画面の提案)、partial: 倍音の帯域の立ち上がり、
    kong>partial: 山があれば山・なければ倍音の帯域・どちらもなければ予測時刻、partial>kong: その逆"""
    has_k = r['e'] >= WEAK
    if how == 'kong':
        return r['t_kong']
    if how == 'pred':
        return r['pred']
    if how == 'kong>pred':
        return r['t_kong'] if has_k else r['pred']
    if how == 'partial':
        return r['t_partial'] if r['t_partial'] is not None else r['pred']
    if how == 'kong>partial':
        return r['t_kong'] if has_k else (r['t_partial'] if r['t_partial'] is not None else r['pred'])
    if how == 'partial>kong':
        return r['t_partial'] if r['t_partial'] is not None else (r['t_kong'] if has_k else r['pred'])
    raise ValueError(how)


def correct(rows, how):
    return np.array([r['played'] and abs(place(r, how) - r['t_true']) <= TOL for r in rows])


def pr(sel, ok, n_played):
    """足す音の数、適合率(足すのが正しい割合)、再現率(弾かれていた抜けのうち正しく足せた割合)"""
    n = int(sel.sum())
    return n, (ok[sel].mean() if n else float('nan')), (ok & sel).sum() / max(n_played, 1)


def threshold_for(score, ok, target):
    """DEV で、適合率が target 以上になる最も低いしきい値(なければ最大)"""
    best = None
    for th in np.unique(score)[::-1]:
        s = score >= th
        if ok[s].mean() >= target:
            best = th
    return best if best is not None else float(np.max(score)) + 1e-9


# ---------------------------------------------------------------- 本体

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--data')
    ap.add_argument('--frames', default='output/transcription/kong_frames')
    ap.add_argument('--cache', default='output/transcription/missing_recovery')
    a = ap.parse_args()
    root = pedb.data_dir(a.data)
    perfs = [p for p in pedb.list_performances(root) if os.path.exists(os.path.join(a.frames, p + '.npz'))]
    rows, stats = load_all(root, a.frames, a.cache, perfs)
    is_dev = np.array([pedb.piece_of(r['perf']) in DEV_PIECES for r in rows])
    D = [r for r, k in zip(rows, is_dev) if k]
    T = [r for r, k in zip(rows, is_dev) if not k]
    dev_perfs = [p for p in perfs if pedb.piece_of(p) in DEV_PIECES]
    test_perfs = [p for p in perfs if pedb.piece_of(p) not in DEV_PIECES]
    print(f'== 演奏 {len(perfs)}(DEV {len(dev_perfs)}・TEST {len(test_perfs)})、'
          f'曲 DEV {len({pedb.piece_of(p) for p in dev_perfs})}・TEST {len({pedb.piece_of(p) for p in test_perfs})} ==')
    for name, R, ps in (('DEV', D, dev_perfs), ('TEST', T, test_perfs)):
        pl = np.array([r['played'] for r in R], bool)
        d = np.array([abs(r['t_true'] - r['pred']) for r in R if r['played']])
        print(f'{name}: 楽譜の音 {sum(stats[p]["n_score"] for p in ps):,}、抜けの候補 {len(R):,}'
              f'(弾かれていた {pl.sum():,}、弾かれていなかった {(~pl).sum():,})。弾かれていた音の正しい発音と予測時刻の差: '
              f'中央値 {np.median(d) * 1000:.1f}ms、{SEARCH * 1000:.0f}ms を超える(探す範囲の外) {np.mean(d > SEARCH):.1%}')

    yD = np.array([r['played'] for r in D], bool)
    yT = np.array([r['played'] for r in T], bool)
    nD, nT = yD.sum(), yT.sum()

    # 1. 手がかりごとの分かれ方(TEST、弾かれていたか)
    print('\n-- 1. 手がかりごとの AUC(弾かれていた抜けと、弾かれていなかった楽譜の音を分ける力。0.5 は無関係)')
    print('   手がかり                                   DEV     TEST   弾かれていた音の中央値 / いなかった音の中央値(TEST)')
    for k in FEATURES:
        vd, vt = matrix(D, [k])[:, 0], matrix(T, [k])[:, 0]
        print(f'   {FEATURE_LABELS[k]:36s}  {auc(vd, yD):.3f}   {auc(vt, yT):.3f}   '
              f'{np.median(vt[yT]):+.3f} / {np.median(vt[~yT]):+.3f}')
    eT = np.array([r['e'] for r in T])
    bins = [(0, WEAK, f'{WEAK} 未満(発音の出力の手がかりなし)'), (WEAK, 0.1, f'{WEAK}〜0.1'), (0.1, 0.3, '0.1〜0.3'),
            (0.3, 9, '0.3 以上')]
    print('\n   発音の山の高さ別(TEST): 候補  弾かれていた  そのうち倍音の帯域の立ち上がりあり  の立ち上がりが50ms以内')
    for lo, hi, lab in bins:
        k = (eT >= lo) & (eT < hi)
        R = [r for r, s in zip(T, k) if s]
        pp = [r for r in R if r['played']]
        hp = [r for r in pp if r['t_partial'] is not None]
        okp = [r for r in hp if abs(r['t_partial'] - r['t_true']) <= TOL]
        print(f'   {lab:28s} {len(R):5,}  {len(pp):5,}  {len(hp):5,}({len(hp) / max(len(pp), 1):.0%})  '
              f'{len(okp):5,}({len(okp) / max(len(pp), 1):.0%})')

    # 2. 置く時刻
    print('\n-- 2. 置いた時刻の誤差(TEST、弾かれていた抜け。正しい発音との差)')
    print('   置き方                                      中央値   90%点   50ms以内  20ms以内')
    labels = {'pred': '楽譜から予測した時刻', 'kong': '発音の山(今の規則)', 'kong>pred': '発音の山 > 予測(今の画面)',
              'partial': '倍音の帯域の立ち上がり(なければ予測)',
              'kong>partial': '発音の山 > 倍音の帯域 > 予測', 'partial>kong': '倍音の帯域 > 発音の山 > 予測'}
    for sub, lab in (('all', 'すべて'), ('weak', f'発音の山 {WEAK} 未満'), ('strong', f'発音の山 {WEAK} 以上')):
        R = [r for r in T if r['played'] and (sub == 'all' or (r['e'] < WEAK) == (sub == 'weak'))]
        print(f'   [{lab}: {len(R):,} 音]')
        for how, hl in labels.items():
            d = np.array([abs(place(r, how) - r['t_true']) for r in R]) * 1000
            if len(d):
                print(f'   {hl:36s}  {np.median(d):6.1f}ms {np.percentile(d, 90):6.1f}ms  {np.mean(d <= 50):6.1%}  '
                      f'{np.mean(d <= 20):6.1%}')

    # 3. 判定
    print('\n-- 3. 足すかの判定(適合率 = 足した音のうち、弾かれていて置いた時刻が 50ms 以内の割合。'
          '再現率 = 弾かれていた抜けのうち、正しく足せた割合)')
    print(f'   DEV: 弾かれていた抜け {nD:,} / TEST: {nT:,}')
    print('   [今の規則: 発音の山の高さ ≥ τ、発音の山に置く]')
    okT_k = correct(T, 'kong')
    for tau in [0.02, 0.05, 0.1, 0.2, 0.3]:
        n, p_, r_ = pr(eT >= tau, okT_k, nT)
        print(f'   τ={tau:<5} 足す {n:5,}  適合率 {p_:6.1%}  再現率 {r_:6.1%}')
    print('   [すべて足す(楽譜を信じる)]')
    for how in ('pred', 'kong>pred', 'kong>partial', 'partial>kong'):
        n, p_, r_ = pr(np.ones(len(T), bool), correct(T, how), nT)
        print(f'   置き方 {labels[how]:30s} 足す {n:5,}  適合率 {p_:6.1%}  再現率 {r_:6.1%}')

    # 組み合わせのしきい値の規則: 発音の山 ≥ τ、または(倍音の帯域の立ち上がりがあり、その比 ≥ ρ)
    print('   [しきい値の組み合わせ: 発音の山 ≥ τ なら山に、そうでなくても倍音の帯域の前後の比 ≥ ρ なら立ち上がりに置く]')
    pr_rise = lambda R: np.array([r['t_partial'] is not None and nz(r['partial_rise'], 0) for r in R], float)
    eD = np.array([r['e'] for r in D])
    okD = correct(D, 'kong>partial')
    okT = correct(T, 'kong>partial')
    best = None
    for tau in [0.02, 0.05, 0.1, 0.2]:
        for rho in [2, 3, 4, 6, 8, 12, 1e9]:
            s = (eD >= tau) | ((eD < WEAK) & (pr_rise(D) >= rho))
            n, p_, r_ = pr(s, okD, nD)
            # DEV で適合率 85% 以上のうち再現率が最大のもの
            if p_ >= 0.85 and (best is None or r_ > best[0]):
                best = (r_, tau, rho)
    _, tau, rho = best
    s = (eT >= tau) | ((eT < WEAK) & (pr_rise(T) >= rho))
    n, p_, r_ = pr(s, okT, nT)
    print(f'   DEV で選んだ τ={tau}・ρ={rho:g}(DEV の適合率 85% 以上で再現率が最大): TEST 足す {n:,}  適合率 {p_:.1%}  再現率 {r_:.1%}')

    # ロジスティック回帰
    print('   [ロジスティック回帰(弾かれていたかを予測。置き方は 発音の山 > 倍音の帯域 > 予測。DEV で学習、正則化は DEV の1曲抜き)]')
    print('   手がかりの組                         AUC(TEST)  DEV で適合率 90% になるしきい値 / 80% / 70% のときの TEST の(足す, 適合率, 再現率)')
    models = {}
    for cname, names in CUES.items():
        lam = min([0.1, 1, 10, 100], key=lambda l: -auc(lopo(D, yD, names, l), yD))
        m = Logistic(names, lam).fit(D, yD)
        sD = lopo(D, yD, names, lam)   # しきい値は DEV の1曲抜きの確率で決める(学習に使った音で決めない)
        sT = m.predict(T)
        models[cname] = (m, sT)
        cells = []
        for target in (0.9, 0.8, 0.7):
            th = threshold_for(sD, okD, target)
            n, p_, r_ = pr(sT >= th, okT, nT)
            cells.append(f'({n:,}, {p_:.1%}, {r_:.1%})')
        print(f'   {cname:34s} {auc(sT, yT):.3f}    ' + '  '.join(cells))
    # しきい値の選び方によらない比較: TEST の再現率をそろえたときの適合率(並べ替えの良さ。しきい値は TEST で動かすので参考)
    print('   TEST の再現率をそろえたときの適合率(参考: 並べ替えの良さだけを比べる)')
    print('   再現率   ' + '  '.join(f'{c[:14]:14s}' for c in ['発音の山の高さ', 'すべて', '+ 文脈', '+ 倍音の構造']))
    scores = [eT, models['すべて'][1], models['+ 文脈'][1], models['+ 倍音の構造'][1]]
    for target in (0.1, 0.2, 0.3, 0.4, 0.5, 0.6):
        cells = []
        for s in scores:
            o = np.argsort(-s, kind='stable')
            hit = np.cumsum(okT[o])
            k = np.searchsorted(hit, target * nT)
            cells.append(f'{hit[k] / (k + 1):14.1%}' if k < len(o) else f'{"-":>14s}')
        print(f'   {target:5.0%}   ' + '  '.join(cells))
    m_all = models['すべて'][0]
    print('   「すべて」の係数(標準化した特徴に対して。正は弾かれていた側)')
    for k, w in sorted(zip(m_all.names, m_all.w[1:]), key=lambda t: -abs(t[1])):
        print(f'     {FEATURE_LABELS[k]:36s} {w:+.2f}')

    # 確率の較正(信頼度として使えるか)
    sT = models['すべて'][1]
    print('   「すべて」の確率の区間ごとの、実際に足すのが正しかった割合(TEST、信頼度として使えるか)')
    for lo, hi in [(0, 0.2), (0.2, 0.4), (0.4, 0.6), (0.6, 0.8), (0.8, 0.9), (0.9, 1.01)]:
        k = (sT >= lo) & (sT < hi)
        print(f'     {lo:.1f}〜{min(hi, 1):.1f}: {k.sum():5,} 音  正しい {okT[k].mean() if k.any() else float("nan"):6.1%}'
              f'  弾かれていた {yT[k].mean() if k.any() else float("nan"):6.1%}')
    # 発音の手がかりがない(e < WEAK)音だけで
    w = eT < WEAK
    print(f'   発音の山 {WEAK} 未満の候補(TEST {w.sum():,}、うち弾かれていた {yT[w].sum():,})での AUC: '
          + ', '.join(f'{c} {auc(models[c][1][w], yT[w]):.3f}' for c in ('今の手がかり(発音の山)', 'すべて',
                                                                         '録音の手がかりだけ(モデルの出力なし)')))

    # 4. ベロシティ
    print('\n-- 4. ベロシティ(TEST、弾かれていた抜け。演奏内で標準化した値 z で比べる。推定はモデルの音、正解は正解の音で標準化)')

    def vz(R, key):
        v = []
        for r in R:
            s = stats[r['perf']]
            x_ = r[key]
            v.append(np.nan if x_ is None else (x_ - s['kong_mean']) / s['kong_std'])
        return np.array(v, float)

    def tz(R):
        return np.array([(r['v_true'] - stats[r['perf']]['ref_mean']) / stats[r['perf']]['ref_std'] for r in R])

    def vel_A(r):   # 方法 A: 発音の山があれば山、なければ予測時刻で読む(今の画面と同じ位置)
        return r['vel_kong'] if r['e'] >= WEAK else r['vel_pred']

    for r in rows:
        r['vel_A'] = vel_A(r)
    PD = [r for r in D if r['played']]
    PT = [r for r in T if r['played']]
    vfeat = lambda R: np.column_stack([np.nan_to_num(vz(R, 'vel_A'), nan=0), np.nan_to_num(vz(R, 'vel_B'), nan=0),
                                       vz(R, 'vel_near'), [np.log10(r['e'] + 1e-3) for r in R],
                                       [nz(r['h_level'], -60) for r in R], [nz(r['h_gain'], 0) for r in R],
                                       [(r['pitch'] - 60) / 12 for r in R]])
    XD, XT = vfeat(PD), vfeat(PT)
    beta = np.linalg.lstsq(np.hstack([np.ones((len(XD), 1)), XD]), tz(PD), rcond=None)[0]
    est = {'A モデルのベロシティ出力': vz(PT, 'vel_A'), 'B 倍音エネルギー': vz(PT, 'vel_B'),
           '近く(±0.5秒)のモデルの音の中央値': vz(PT, 'vel_near'),
           '手がかりからの線形回帰(DEV で学習)': np.hstack([np.ones((len(XT), 1)), XT]) @ beta}
    eP = np.array([r['e'] for r in PT])
    for sub, k in (('すべて', np.ones(len(PT), bool)), (f'発音の山 {WEAK} 未満', eP < WEAK), (f'発音の山 {WEAK} 以上', eP >= WEAK)):
        print(f'   [{sub}: {k.sum():,} 音]  相関(z)  平均絶対誤差(z)  偏り(z)')
        t_ = tz(PT)[k]
        for name, v in est.items():
            v = v[k]
            ok = ~np.isnan(v)
            if ok.sum() > 2:
                print(f'   {name:34s} {np.corrcoef(v[ok], t_[ok])[0, 1]:6.3f}  {np.mean(np.abs(v[ok] - t_[ok])):8.3f}'
                      f'      {np.mean(v[ok] - t_[ok]):+6.3f}')


if __name__ == '__main__':
    main()
