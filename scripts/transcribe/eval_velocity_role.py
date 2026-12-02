#!/usr/bin/env python3
"""ベロシティの、楽譜上の役割ごとの偏りと補正の評価(PEDB)

採譜モデル(Kong)の音を同時記録MIDI と対応付け(発音 50ms 以内・同じ音高、演奏ごとの一定のずれを引いてから。
report_kong.py と同じ)、matchファイルで楽譜の音符と結ぶ。楽譜上の役割は MusicXML(music_io.musicxml)だけから決める。

役割(楽譜で同じ時刻に始まる音(装飾音を除く。同じ音高の重複は1つ)の中での位置)
  単音      同じ時刻に始まる音がほかにない
  最高音 / 最低音 / 内声   同じ時刻の音が 2 つ以上のときの位置(2 つなら最高音と最低音だけ)
  譜表      1 = 上段(右手)、2 = 下段(左手)
  同時の数  同じ時刻に始まる楽譜の音の数(1, 2, 3, 4 以上)
  段内の役割  同じ譜表の中だけで見た位置(参考)
補正(正解 ≈ 推定の関数。kong_evaluation.md・report_kong.py と同じ最小二乗)
  なし / 線形 [1, v] / 線形+音高 [1, v, z, z², vz](z = (音高 − 64) / 20。今の補正)
  +役割      線形+音高 に役割(最高音・最低音・内声)・下段・同時の数(2, 3, 4 以上)のダミーを足す
  +役割×推定  +役割 に、それぞれのダミーと v の積も足す
  和音内の拡大  線形+音高 のあと、楽譜で同時に始まる音(弾かれ、採譜された音)の平均からの差を k 倍にする
              (k は誤差最小。「傾き 1」は推定の差を正解の差に当てはめた傾きの逆数)
  +役割+拡大  +役割 のあとに拡大
  z: ...      velocity_z だけを直す。演奏内で標準化した推定から正解の z を当てる(音高、+役割、拡大)
  係数は DEV_PIECES の曲で決めて TEST で報告する。1曲抜き(同じ曲の別演奏も学習から除く)も全曲で求める。
指標
  平均絶対誤差、演奏内の相関の中央値、velocity_z の誤差(演奏内で標準化した値の差の平均絶対値)
  和音内の差: 楽譜で同時に始まる音の組。正解の差 10 以上の組で、相関・どちらが強いかの一致・推定の差 / 正解の差 の中央値、
    正解の差に対する推定の差の傾き(最小二乗)。kong_evaluation.md の定義(正解の発音が 40ms 以内)も参考に出す
  旋律と伴奏の差: 同時の数 2 以上の和音で、最高音 − ほかの音の平均(ベロシティと z)。平均の比と和音ごとの相関、
    演奏ごとの平均(z)の再現
前提: output/transcription/kong_frames/<演奏名>.npz(save_kong_frames.py。その 'notes' を Kong の音として使う)
使い方: python3 scripts/transcribe/eval_velocity_role.py [--data ...] [--frames ...] [--out DIR]
"""
import argparse
import csv
import glob
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'src'))
from music_io import midi, musicxml, pedb  # noqa: E402
from piano_transcribe import evaluate as ev  # noqa: E402

DEV_PIECES = ['bac-inv001', 'chp-etd003', 'moz-snt331-1', 'chp-nct002', 'deb-pld108', 'bet-snt014-1', 'sch-knd007']
ROLES = ['単音', '最高音', '内声', '最低音']
BIG = 10   # 和音内の差を見る組の、正解の差の下限


# ---------------------------------------------------------------- 音ごとの表

def score_roles(score):
    """楽譜の音符ID -> 役割の dict。装飾音を除き、同じ時刻・同じ音高の重複は1つと数える"""
    at, at_staff = {}, {}
    for n in score.values():
        if n['kind'] == 'chord':
            at.setdefault(n['stime'], set()).add(n['pitch'])
            at_staff.setdefault((n['stime'], n['staff']), set()).add(n['pitch'])

    def pos(ps, p):
        if len(ps) == 1:
            return '単音'
        return '最高音' if p == max(ps) else '最低音' if p == min(ps) else '内声'

    res = {}
    for i, n in score.items():
        if n['kind'] != 'chord':
            continue
        ps = at[n['stime']]
        res[i] = dict(role=pos(ps, n['pitch']), staff=int(n['staff']), nsim=len(ps),
                      srole=pos(at_staff[(n['stime'], n['staff'])], n['pitch']), stime=n['stime'])
    return res


def perf_rows(root, frames, p):
    """演奏 p の、楽譜の音・同時記録MIDI・Kong の音がそろって対応した音の表(dict のリスト)"""
    f = pedb.perf_files(root, p)
    est = np.asarray(np.load(os.path.join(frames, p + '.npz'))['notes'], float).copy()
    ref = midi.read_midi_notes(f['mid'])
    est[:, :2] -= ev.constant_offset(est, ref)
    pairs = ev.match_notes(est, ref)
    k_of = {r: e for e, r in pairs}
    tpqn, score, _ = musicxml.load_musicxml(sorted(glob.glob(os.path.join(f['dir'], '*.xml')))[0])
    roles = score_roles(score)
    match, _ = pedb.load_match(f['match'])
    used = set()
    rows = []
    for m in match:
        if m['status'] != 0 or m['err'] != 0 or m['note_id'] not in roles:
            continue
        pch = pedb.midi_pitch(m['pitch_name'])
        cand = np.where((ref[:, 2] == pch) & (np.abs(ref[:, 0] - m['on']) <= 0.01))[0]
        cand = [r for r in cand if r not in used]
        if not cand:
            continue
        r = min(cand, key=lambda r: abs(ref[r, 0] - m['on']))
        used.add(r)
        if r not in k_of:
            continue   # Kong が抜かした音
        rows.append(dict(perf=p, piece=pedb.piece_of(p), note_id=m['note_id'], pitch=int(pch), on=float(ref[r, 0]),
                         vt=float(ref[r, 3]), ve=float(est[k_of[r], 3]), **roles[m['note_id']]))
    return rows


# ---------------------------------------------------------------- 補正

def role_dummies(D):
    return [(D['role'] == '最高音').astype(float), (D['role'] == '最低音').astype(float),
            (D['role'] == '内声').astype(float), (D['staff'] == 2).astype(float),
            (D['nsim'] == 2).astype(float), (D['nsim'] == 3).astype(float), (D['nsim'] >= 4).astype(float)]


def design(kind, D):
    """補正の説明変数。z: で始まるものは、演奏内で標準化した推定(ze)から正解の z を当てる"""
    pz = (D['pitch'] - 64) / 20
    if kind.startswith('z:'):
        v = D['ze']
        cols = [np.ones_like(v), v, pz, pz * pz, v * pz]
        if '役割' in kind:
            cols += role_dummies(D)
        return np.column_stack(cols)
    v = D['ve']
    cols = [np.ones_like(v), v]
    if kind == '線形':
        return np.column_stack(cols)
    cols += [pz, pz * pz, v * pz]
    if kind == '線形+音高':
        return np.column_stack(cols)
    dums = role_dummies(D)
    cols += dums
    if kind == '+役割×推定':
        cols += [d * v for d in dums]
    return np.column_stack(cols)


def chord_groups(D):
    """楽譜で同時に始まる音のまとまり(演奏・楽譜時刻ごと。繰り返しで同じ楽譜時刻が2度弾かれたら発音で分ける)。
    戻り値: 音の番号 -> まとまりの番号(1音だけのまとまりは -1)"""
    g = np.full(len(D['ve']), -1)
    key = {}
    for i in np.lexsort((D['on'], D['stime'], D['perf'])):
        key.setdefault((D['perf'][i], D['stime'][i]), []).append(i)
    n = 0
    for idx in key.values():
        parts, cur = [], [idx[0]]
        for i in idx[1:]:
            if D['on'][i] - D['on'][cur[-1]] > 0.2:
                parts.append(cur)
                cur = []
            cur.append(i)
        parts.append(cur)
        for part in parts:
            if len(part) >= 2:
                g[part] = n
                n += 1
    return g


def deviation(x, g):
    """まとまりの平均からの差(まとまりのない音は 0)と、まとまりの平均"""
    m = np.zeros_like(x)
    s = g >= 0
    cnt = np.bincount(g[s])
    with np.errstate(invalid='ignore'):   # 番号の抜けたまとまり(0/0)は使わない
        m[s] = (np.bincount(g[s], x[s]) / cnt)[g[s]]
    return np.where(s, x - m, 0.0), m


def expand(c, g, k):
    d, m = deviation(c, g)
    return np.where(g >= 0, m + k * d, c)


def fit_k(c, vt, g, unbiased=False):
    """拡大の係数(原点を通る最小二乗)。ふつうは正解のまとまり内の差を推定の差で当てる(誤差が最小)。
    unbiased なら、推定の差を正解の差で当てた傾きの逆数(拡大したあとの推定の差が、正解の差に対して傾き 1 になる)"""
    de, _ = deviation(c, g)
    dt, _ = deviation(vt, g)
    s = g >= 0
    if unbiased:
        return float(np.sum(dt[s] ** 2) / np.sum(de[s] * dt[s]))
    return float(np.sum(de[s] * dt[s]) / np.sum(de[s] ** 2))


METHODS = ['なし', '線形', '線形+音高', '+役割', '+役割×推定', '和音内の拡大', '和音内の拡大(傾き 1)', '+役割+拡大']
# velocity_z だけを直す(演奏内で標準化した推定から正解の z を当てる。絶対値は出ない)
Z_METHODS = ['z: 音高', 'z: 音高+役割', 'z: 音高+役割+拡大', 'z: 音高+拡大(傾き 1)']
BASE = {'和音内の拡大': '線形+音高', '和音内の拡大(傾き 1)': '線形+音高', '+役割+拡大': '+役割',
        'z: 音高+役割+拡大': 'z: 音高+役割', 'z: 音高+拡大(傾き 1)': 'z: 音高'}


def calibrate(D, tr, te, g):
    """tr の音で係数を決め、te の音の補正した値を返す(方法 -> 配列)。拡大の係数も返す"""
    out, ks = {}, {}
    for m in METHODS + Z_METHODS:
        if m == 'なし':
            out[m] = D['ve'][te]
            continue
        base = BASE.get(m, m)
        y = D['zt'] if m.startswith('z:') else D['vt']
        X = design(base, D)
        beta = np.linalg.lstsq(X[tr], y[tr], rcond=None)[0]
        c = X @ beta
        if base != m:
            k = fit_k(c[tr], y[tr], g[tr], unbiased='傾き 1' in m)
            c = expand(c, g, k)
            ks[m] = k
        out[m] = c[te] if m.startswith('z:') else np.clip(c[te], 1, 127)
    return out, ks


# ---------------------------------------------------------------- 指標

def zscore(x, perf):
    z = np.empty_like(x)
    for p in np.unique(perf):
        s = perf == p
        z[s] = (x[s] - x[s].mean()) / x[s].std()
    return z


def pair_index(D, g):
    """楽譜で同時に始まる音の組(同じまとまりの2音)"""
    a, b = [], []
    for gi in np.unique(g[g >= 0]):
        idx = np.where(g == gi)[0]
        for i in range(len(idx)):
            for j in range(i + 1, len(idx)):
                a.append(idx[i])
                b.append(idx[j])
    return np.array(a, int), np.array(b, int)


def pair_index_40ms(D):
    """kong_evaluation.md の定義: 正解の発音が 40ms 以内に並ぶ組(演奏ごと)"""
    a, b = [], []
    for p in np.unique(D['perf']):
        idx = np.where(D['perf'] == p)[0]
        idx = idx[np.argsort(D['on'][idx], kind='stable')]
        on = D['on'][idx]
        for i in range(len(idx)):
            for j in range(i + 1, len(idx)):
                if on[j] - on[i] > 0.04:
                    break
                a.append(idx[i])
                b.append(idx[j])
    return np.array(a, int), np.array(b, int)


def pair_metrics(c, vt, a, b, v=None):
    """組の差の指標。v を渡すと、正解の差の大きい組を v(ベロシティ)の差で選ぶ(z で比べるとき)"""
    dt, de = vt[b] - vt[a], c[b] - c[a]
    big = np.abs((v[b] - v[a]) if v is not None else dt) >= BIG
    return dict(r_pair=np.corrcoef(dt, de)[0, 1], r_big=np.corrcoef(dt[big], de[big])[0, 1],
                sign=float(np.mean(np.sign(de[big]) == np.sign(dt[big]))),
                ratio=float(np.median(de[big] / dt[big])),
                slope=float(np.sum(dt[big] * de[big]) / np.sum(dt[big] ** 2)), n_big=int(big.sum()))


def melody_metrics(c, vt, zc, zt, D, g):
    """旋律(最高音)− 伴奏(同じまとまりのほかの音の平均)の差。和音ごとと演奏ごと"""
    top = (g >= 0) & (D['role'] == '最高音')
    res = {}
    for nm, e, t in [('v', c, vt), ('z', zc, zt)]:
        i = np.where(top)[0]
        cnt = np.bincount(g[g >= 0])
        others = lambda x: (np.bincount(g[g >= 0], x[g >= 0])[g[i]] - x[i]) / (cnt[g[i]] - 1)
        de, dt = e[i] - others(e), t[i] - others(t)
        res[nm] = dict(true=dt.mean(), est=de.mean(), r=np.corrcoef(de, dt)[0, 1],
                       slope=float(np.polyfit(dt, de, 1)[0]))   # 和音ごとの推定の差を正解の差に当てはめた傾き
        if nm == 'z':
            # 演奏ごとの平均(分析で「この演奏は旋律をどれだけ強調したか」に相当)
            pt = D['perf'][top]
            pe = np.array([de[pt == p].mean() for p in np.unique(pt)])
            pt_ = np.array([dt[pt == p].mean() for p in np.unique(pt)])
            res['perf'] = dict(r=np.corrcoef(pe, pt_)[0, 1], ratio=float(np.median(pe / pt_)),
                               mae=float(np.mean(np.abs(pe - pt_))))
    return res


def metrics(c, D, sel, g, pairs, pairs40):
    """c は全部の音の補正した値。sel の音で指標を求める"""
    c, vt, perf = c[sel], D['vt'][sel], D['perf'][sel]
    zc, zt = zscore(c, perf), zscore(vt, perf)
    wr = np.median([np.corrcoef(c[perf == p], vt[perf == p])[0, 1] for p in np.unique(perf)])
    gs = g[sel]
    # sel の中の番号に直す
    pos = -np.ones(len(sel), int)
    pos[np.where(sel)[0]] = np.arange(sel.sum())
    a, b = pairs
    keep = sel[a] & sel[b]
    a40, b40 = pairs40
    k40 = sel[a40] & sel[b40]
    sub = {k: v[sel] for k, v in D.items()}
    return dict(mae=float(np.mean(np.abs(c - vt))), wr=float(wr), zerr=float(np.mean(np.abs(zc - zt))),
                pair=pair_metrics(c, vt, pos[a[keep]], pos[b[keep]]),
                pair40=pair_metrics(c, vt, pos[a40[k40]], pos[b40[k40]]),
                zpair=pair_metrics(zc, zt, pos[a[keep]], pos[b[keep]], vt),
                mel=melody_metrics(c, vt, zc, zt, sub, gs))


# ---------------------------------------------------------------- 本体

def load_rows(path):
    """notes.csv を読み直す(--reuse)"""
    num = {'pitch': int, 'on': float, 'vt': float, 've': float, 'staff': int, 'nsim': int, 'stime': int}
    with open(path) as fi:
        return [{k: num.get(k, str)(v) for k, v in r.items()} for r in csv.DictReader(fi)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--data')
    ap.add_argument('--frames', default='output/transcription/kong_frames')
    ap.add_argument('--out', default='output/transcription/velocity_role')
    ap.add_argument('--reuse', action='store_true', help='<out>/notes.csv があれば対応付けをやり直さずに使う')
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    cache = os.path.join(a.out, 'notes.csv')
    if a.reuse and os.path.exists(cache):
        rows = load_rows(cache)
    else:
        root = pedb.data_dir(a.data)
        perfs = [p for p in pedb.list_performances(root) if os.path.exists(os.path.join(a.frames, p + '.npz'))]
        rows = []
        for p in perfs:
            r = perf_rows(root, a.frames, p)
            rows += r
            print(p, len(r), flush=True)
        with open(cache, 'w', newline='') as fo:
            w = csv.DictWriter(fo, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    D = {k: np.array([r[k] for r in rows]) for k in rows[0]}
    D['zt'], D['ze'] = zscore(D['vt'], D['perf']), zscore(D['ve'], D['perf'])
    g = chord_groups(D)
    pairs, pairs40 = pair_index(D, g), pair_index_40ms(D)
    dev = np.isin(D['piece'], DEV_PIECES)
    n_perf = len(set(D['perf']))
    md = ['# ベロシティの楽譜上の役割ごとの偏り(eval_velocity_role.py)', '',
          f'{n_perf} 演奏、{len(rows):,} 音(楽譜・同時記録MIDI・Kong がそろって対応した音)。'
          f'DEV {dev.sum():,} 音({len(set(D["perf"][dev]))} 演奏)、TEST {(~dev).sum():,} 音({len(set(D["perf"][~dev]))} 演奏)。', '']

    # 1曲抜き
    ALL = METHODS + Z_METHODS
    lopo = {m: np.empty(len(rows)) for m in ALL}
    k_lopo = {m: [] for m in ALL}
    for pc in sorted(set(D['piece'])):
        te = D['piece'] == pc
        c, ks = calibrate(D, ~te, te, g)
        for m in ALL:
            lopo[m][te] = c[m]
        for m, k in ks.items():
            k_lopo[m].append(k)

    # --- 1. 偏り(全演奏。補正は1曲抜き)
    zt = D['zt']
    md += ['## 1. 役割ごとの偏り(全演奏)', '',
           '誤差 = 推定 − 正解。補正はどれも1曲抜き。z は演奏内で標準化した値(velocity_z に相当)。', '',
           '| 区分 | 音の数 | 正解の平均 | 誤差の平均: なし | 線形+音高 | z の誤差の平均: なし | 線形+音高 | z: 音高 | z: 音高+役割 |',
           '|---|---|---|---|---|---|---|---|---|']
    zs = [D['ze'], zscore(lopo['線形+音高'], D['perf']), zscore(lopo['z: 音高'], D['perf']),
          zscore(lopo['z: 音高+役割'], D['perf'])]
    e0, e1 = D['ve'] - D['vt'], lopo['線形+音高'] - D['vt']

    def line(name, s):
        return (f'| {name} | {s.sum():,} | {D["vt"][s].mean():.1f} | {e0[s].mean():+.1f} | {e1[s].mean():+.2f} | '
                + ' | '.join(f'{(z - zt)[s].mean():+.3f}' for z in zs) + ' |')

    for r in ROLES:
        md.append(line(f'役割 {r}', D['role'] == r))
    for st in (1, 2):
        md.append(line(f'譜表 {st}', D['staff'] == st))
    for st in (1, 2):
        for r in ROLES:
            s = (D['staff'] == st) & (D['srole'] == r)
            if s.sum() > 100:
                md.append(line(f'譜表 {st} の段内 {r}', s))
    for n in (1, 2, 3, 4):
        s = D['nsim'] == n if n < 4 else D['nsim'] >= 4
        md.append(line(f'同時の数 {n}{"以上" if n == 4 else ""}', s))
    for lo, hi in [(21, 36), (36, 48), (48, 60), (60, 72), (72, 84), (84, 109)]:
        md.append(line(f'音高 {lo}–{hi - 1}', (D['pitch'] >= lo) & (D['pitch'] < hi)))
    md.append('')
    # 和音の中の位置ごとの、和音の平均からの差(正解と推定)。差が縮むのはどの位置か
    md += ['和音(楽譜で同時に始まり、弾かれ採譜された 2 音以上)の平均からの差(位置ごとの平均。括弧は 推定 / 正解):', '',
           '| 位置 | 音の数 | 正解 | なし | 線形+音高 | 正解(z) | なし(z) | 線形+音高(z) | z: 音高 |',
           '|---|---|---|---|---|---|---|---|---|']
    dev_of = lambda x: deviation(x, g)[0]
    dvt, dzt = dev_of(D['vt']), dev_of(zt)
    for r in ROLES[1:]:
        s = (g >= 0) & (D['role'] == r)
        cells = [f'{dvt[s].mean():+.2f}']
        for x in (D['ve'], lopo['線形+音高']):
            d = dev_of(x)[s].mean()
            cells.append(f'{d:+.2f}({d / dvt[s].mean():.2f})')
        cells.append(f'{dzt[s].mean():+.3f}')
        for x in zs[:3]:
            d = dev_of(x)[s].mean()
            cells.append(f'{d:+.3f}({d / dzt[s].mean():.2f})')
        md.append(f'| {r} | {s.sum():,} | ' + ' | '.join(cells) + ' |')
    md.append('')

    # --- 2. 補正の比較
    def table(title, pred, sel, ks):
        out = [title, '',
               '絶対値(ベロシティ):', '',
               '| 補正 | 平均絶対誤差 | 演奏内の相関 | 和音内の差: 相関 / 一致 / 比 / 傾き | (40ms の定義) 相関 / 一致 / 比 | '
               '旋律−伴奏: 正解 / 推定 / 相関 / 傾き |', '|---|---|---|---|---|---|']
        res = {m: metrics(pred[m], D, sel, g, pairs, pairs40) for m in METHODS + Z_METHODS}
        name = lambda m: m + (f'(k={ks[m]:.2f})' if m in ks else '')
        for m in METHODS:
            R = res[m]
            P, P4, M = R['pair'], R['pair40'], R['mel']
            out.append(f'| {name(m)} | {R["mae"]:.2f} | {R["wr"]:.3f} | '
                       f'{P["r_pair"]:.3f} / {P["sign"]:.1%} / {P["ratio"]:.2f} / {P["slope"]:.2f} | '
                       f'{P4["r_pair"]:.3f} / {P4["sign"]:.1%} / {P4["ratio"]:.2f} | '
                       f'{M["v"]["true"]:+.2f} / {M["v"]["est"]:+.2f} / {M["v"]["r"]:.3f} / {M["v"]["slope"]:.2f} |')
        out += ['', 'velocity_z(補正した値を演奏ごとに標準化し直して、正解の z と比べる):', '',
                '| 補正 | 演奏内の相関 | z の誤差 | 和音内の差(z): 相関 / 一致 / 比 / 傾き | 旋律−伴奏(z): 正解 / 推定 / 相関 / 傾き | '
                '演奏ごとの旋律−伴奏(z): 相関 / 比の中央値 / 誤差 |', '|---|---|---|---|---|---|']
        for m in METHODS + Z_METHODS:
            R = res[m]
            P, M = R['zpair'], R['mel']
            out.append(f'| {name(m)} | {R["wr"]:.3f} | {R["zerr"]:.3f} | '
                       f'{P["r_pair"]:.3f} / {P["sign"]:.1%} / {P["ratio"]:.2f} / {P["slope"]:.2f} | '
                       f'{M["z"]["true"]:+.3f} / {M["z"]["est"]:+.3f} / {M["z"]["r"]:.3f} / {M["z"]["slope"]:.2f} | '
                       f'{M["perf"]["r"]:.3f} / {M["perf"]["ratio"]:.2f} / {M["perf"]["mae"]:.3f} |')
        return out + ['']

    c_test, ks_dev = calibrate(D, dev, ~dev, g)
    pred_test = {m: np.empty(len(rows)) for m in ALL}
    for m in ALL:
        pred_test[m][~dev] = c_test[m]
    R0 = metrics(D['ve'], D, ~dev, g, pairs, pairs40)
    md += ['## 2. 補正の比較', '',
           f'和音内の差は楽譜で同時に始まる音の組(TEST で正解の差 {BIG} 以上は {R0["pair"]["n_big"]:,} 組)。'
           '相関は全部の組、一致・比(推定の差 / 正解の差 の中央値)・傾き(推定の差を正解の差に当てはめた傾き)は'
           f'正解の差が {BIG} 以上の組(z の表では、ベロシティで正解の差が {BIG} 以上の同じ組を使う)。',
           '「40ms の定義」は kong_evaluation.md と同じ(正解の発音が 40ms 以内に並ぶ組)。'
           '旋律−伴奏は、同時の数 2 以上の和音の最高音 − ほかの音の平均。', '']
    md += table('### DEV で決めて TEST で報告', pred_test, ~dev, ks_dev)
    kmean = {m: float(np.mean(v)) for m, v in k_lopo.items() if v}
    md += table('### 1曲抜き(全演奏。k は曲ごとの値の平均)', lopo, np.ones(len(rows), bool), kmean)
    # 補正の係数(DEV)
    names = ['定数', 'v', 'p', 'p²', 'vp', '最高音', '最低音', '内声', '下段', '同時2', '同時3', '同時4以上']
    md += ['補正の係数(DEV で当てはめ。p = (音高 − 64) / 20。単音・上段・同時1 が基準。'
           '+役割 は正解のベロシティの単位、z: は正解の z の単位で v は推定の z):', '',
           '| 補正 | ' + ' | '.join(names) + ' |', '|---|' + '---|' * len(names)]
    for m, y in [('+役割', D['vt']), ('z: 音高+役割', zt)]:
        beta = np.linalg.lstsq(design(m, D)[dev], y[dev], rcond=None)[0]
        md.append(f'| {m} | ' + ' | '.join(f'{b:+.3f}' for b in beta) + ' |')
    md.append('')
    open(os.path.join(a.out, 'report.md'), 'w').write('\n'.join(md) + '\n')
    print('\n'.join(md))
    print('->', a.out)


if __name__ == '__main__':
    main()
