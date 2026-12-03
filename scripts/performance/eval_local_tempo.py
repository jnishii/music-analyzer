#!/usr/bin/env python3
"""局所テンポの推定法を比べる(note_table の局所テンポ・タイミングのずれの元になる曲線)

人手の match から note_table と同じ「拍位置ごとの出来事の時刻」を作り、方法ごとに曲線を当てて比べる。
局所テンポには正解がないので、次の基準を合わせて見る(詳しくは docs/performance/local_tempo_evaluation.md)。

  1つ抜きの予測誤差  出来事を1つずつ抜き、その時刻を残りから予測した誤差(ms)。全体・曲末・最後の出来事・
                     フェルマータの前後で分ける。小さいほど曲線が「周りから予想できる部分」を取れている
  曲末の偏り         最後の2小節(最後の出来事を除く)の出来事のずれの平均(演奏ごと)。曲線が曲末の遅れに追従できないと、
                     その前の音がそろって「早い」(負)になる
  本体の保たれ方     曲末・フェルマータの近くを除いた音の timing_dev の、今の方法(fixed, half 4)との相関と、
                     今の方法から 10ms 未満しか変わらない音の割合(演奏ごとの中央値と最小)。
                     細かく追いすぎるとずれが曲線に吸われ、相関と |ずれ| の中央値が下がる
  滑らかさ           局所テンポの対数の、1拍あたりの変化の中央値(大きいほど細かく揺れる)

調整は DEV_PIECES(eval_alignment.py と同じ)の曲だけで行い、TEST で報告する。
使い方: python3 scripts/performance/eval_local_tempo.py [--split dev|test|all] [--sweep] [演奏名 ...]
  --sweep  adaptive の BIAS_REL を振る(DEV で決めるため)
出力: <out>/summary_<split>.csv(方法ごとの要約), <out>/perf_<split>.csv(演奏ごと)
"""
import argparse
import csv
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'src'))
from music_io import pedb  # noqa: E402
from performance_analysis import note_table as nt  # noqa: E402
from performance_analysis import tempo  # noqa: E402

# 調整に使う曲(scripts/performance/eval_alignment.py の DEV_PIECES と同じ)
DEV_PIECES = ['bac-inv001', 'chp-etd003', 'moz-snt331-1', 'chp-nct002', 'deb-pld108', 'bet-snt014-1', 'sch-knd007']
END_BARS = 2      # 曲末 = 最後の何小節
FER_BEATS = 2.0   # フェルマータの前 = フェルマータの拍位置までの何拍
SAME_MS = 10      # 本体の音の timing_dev が今の方法から これ未満しか変わらなければ「同じ」とみなす


# ---- 比べるだけの方法(note_table には入れない)。行列でまとめて計算する ----

def _dense_poly(x, y, half, deg, leave_out=False, by_time=None):
    """全点の局所多項式(半幅は配列も可)。by_time を渡すと、距離を拍ではなくその値(秒)で測る"""
    n = len(x)
    z = x if by_time is None else by_time
    d = np.abs(z[:, None] - z[None, :])
    h = np.full(n, float(half)) if np.isscalar(half) else np.asarray(half, float).copy()
    keep = ~np.eye(n, dtype=bool) if leave_out else np.ones((n, n), bool)
    for _ in range(60):
        bad = ((d < h[:, None]) & keep).sum(1) < deg + 2
        if not bad.any():
            break
        h[bad] *= 1.5
    W = np.clip(1 - (d / h[:, None]) ** 3, 0, None) ** 3 * keep
    D = x[None, :] - x[:, None]
    P = np.stack([D ** k for k in range(deg + 1)], -1)
    A = np.einsum('ij,ijk,ijl->ikl', W, P, P) + np.eye(deg + 1)[None] * 1e-12
    b = np.einsum('ij,ijk,j->ik', W, P, y)
    c = np.linalg.solve(A, b[..., None])[..., 0]
    return c[:, 0], c[:, 1]


def m_poly(half, deg=1, time_window=False):
    def f(x, y, fer):
        bt = None
        if time_window:  # 窓を演奏の秒で測る。半幅 = half 拍 x 曲の1拍の秒の中央値
            spb = np.median(np.diff(y) / np.diff(x))
            bt, half_ = y, half * spb
        else:
            half_ = half
        p, s = _dense_poly(x, y, half_, deg, by_time=bt)
        lp, _ = _dense_poly(x, y, half_, deg, leave_out=True, by_time=bt)
        return p, s, lp
    return f


def m_spline(x, y, fer, lams=(0.03, 0.1, 0.3, 1, 3, 10, 30, 100)):
    """2階差分の罰則つき最小二乗(平滑化スプラインの離散版)。罰則の強さは演奏ごとに1つ抜きの誤差で選ぶ"""
    n = len(x)
    D = np.zeros((n - 2, n))
    for i in range(n - 2):
        h1, h2 = x[i + 1] - x[i], x[i + 2] - x[i + 1]
        D[i, i:i + 3] = np.array([1 / h1, -1 / h1 - 1 / h2, 1 / h2]) * 2 / (h1 + h2) * np.sqrt((h1 + h2) / 2)
    best = None
    for lam in lams:
        H = np.linalg.inv(np.eye(n) + lam * D.T @ D)
        f = H @ y
        lp = y - (y - f) / (1 - np.diag(H))
        e = np.mean((y - lp) ** 2)
        if best is None or e < best[0]:
            best = (e, f, lp)
    _, f, lp = best
    return f, np.gradient(f, x), lp


def m_varwin(x, y, fer, grid=(1, 1.5, 2, 3, 4, 6, 8), span=4.0):
    """場所ごとの窓: 各幅の1つ抜きの誤差を ±span 拍で平均し、最小の幅を選ぶ(交差検証で決める可変窓)"""
    fits = [(_dense_poly(x, y, h, 1), _dense_poly(x, y, h, 1, leave_out=True)[0]) for h in grid]
    R = np.array([(y - lp) ** 2 for _, lp in fits])
    d = np.abs(x[:, None] - x[None, :])
    K = np.clip(1 - (d / span) ** 3, 0, None) ** 3
    score = R @ K.T
    k = score.argmin(0)
    kl = (score - R * np.diag(K)[None, :]).argmin(0)  # 1つ抜きの評価では自分の誤差を除いて選ぶ
    idx = np.arange(len(x))
    P = np.array([f[0][0] for f in fits])
    S = np.array([f[0][1] for f in fits])
    L = np.array([f[1] for f in fits])
    return P[k, idx], S[k, idx], L[kl, idx]


def m_tempo(**kw):
    def f(x, y, fer):
        p, s, _, lp = tempo.fit_tempo(x, y, 4.0, fermatas=fer, loo=True, **kw)
        return p, s, lp
    return f


def methods(sweep):
    """比べる方法。先頭(今の方法)が「本体の保たれ方」の基準になる"""
    if sweep:
        out = {'fixed h4(今)': m_tempo(method='fixed')}
        for r in [0.5, 0.75, 1.0, 1.5, 2.0, 3.0]:
            out[f'adaptive r={r}'] = m_tempo(bias_rel=r)
        out['区切りだけ'] = m_tempo(bias_rel=None)
        return out
    return {
        'fixed h4(今)': m_tempo(method='fixed'),
        'fixed h2': m_poly(2),
        'fixed h8': m_poly(8),
        '局所2次 h6': m_poly(6, 2),
        'スプライン(1つ抜き)': m_spline,
        '可変窓(1つ抜き)': m_varwin,
        '窓を秒で(h4相当)': m_poly(4, time_window=True),
        '区切りだけ': m_tempo(bias_rel=None),
        '狭めるだけ': _narrow_only,
        f'adaptive(r={tempo.BIAS_REL})': m_tempo(),
    }


def _narrow_only(x, y, fer):
    p, s, _, lp = tempo.fit_tempo(x, y, 4.0, fermatas=(), cut_end=False, loo=True)
    return p, s, lp


# ---- 評価 ----

def load(root, perf):
    f = pedb.perf_files(root, perf)
    tpqn, score, dups = pedb.load_fmt3x(f['fmt3x'])
    match, _ = pedb.load_match(f['match'])
    by_id, _ = nt.group_by_note(match, dups)
    st, et = nt.event_times(by_id)
    x = st / tpqn
    fer = sorted({n['stime'] / tpqn for n in score.values() if 'Fer' in (n['ornament'] or '')})
    bars = sorted({n['bar'] for n in score.values()})
    end_start = min(n['stime'] for n in score.values() if n['bar'] >= bars[-END_BARS]) / tpqn if len(bars) > END_BARS else 0
    # 音ごと: (拍位置の番号, 発音時刻)。note_table の timing_dev と同じ(装飾音は最初の音)
    pos = {s: i for i, s in enumerate(st)}
    notes = [(pos[score[i]['stime']], min(p['on'] for p in ps)) for i, ps in by_id.items()
             if i in score and score[i]['stime'] in pos]
    ni, non = np.array([a for a, _ in notes]), np.array([b for _, b in notes])
    return dict(x=x, y=et, fer=fer, end_start=end_start, ni=ni, non=non)


def regions(d):
    x, n = d['x'], len(d['x'])
    end = (x >= d['end_start']) & (np.arange(n) < n - 1)
    final = np.arange(n) == n - 1
    inner = [f for f in d['fer'] if f < x[-1]]  # 曲の最後の音以外のフェルマータ
    fb = np.zeros(n, bool)
    fa = np.zeros(n, bool)
    for f in inner:
        fb |= (x >= f - FER_BEATS) & (x <= f)
        k = np.searchsorted(x, f, 'right')
        if k < n:
            fa[k] = True
    body = ~(end | final | fb | fa)
    return dict(body=body, end=end, final=final, fer_before=fb, fer_after=fa)


def evaluate(root, perfs, meths):
    per = []
    pool = {m: {k: [] for k in ['loo_all', 'loo_body', 'loo_end', 'loo_final', 'loo_fb', 'loo_fa', 'dev_body']}
            for m in meths}
    for perf in perfs:
        d = load(root, perf)
        if len(d['x']) < 8:
            continue
        x, y = d['x'], d['y']
        R = regions(d)
        nbody = R['body'][d['ni']]
        base = None
        for m, f in meths.items():
            p, s, lp = f(x, y, d['fer'])
            dev = (y - p) * 1000
            loo = np.abs(y - lp) * 1000
            tdev = (d['non'] - p[d['ni']]) * 1000
            if base is None:
                base = tdev
            q = pool[m]
            q['loo_all'].append(loo)
            q['loo_body'].append(loo[R['body']])
            q['loo_end'].append(loo[R['end']])
            q['loo_final'].append(loo[R['final']])
            q['loo_fb'].append(loo[R['fer_before']])
            q['loo_fa'].append(loo[R['fer_after']])
            q['dev_body'].append(np.abs(dev[R['body']]))
            lt = np.log(np.clip(s, 1e-3, None))
            per.append(dict(method=m, performance=perf, piece=pedb.piece_of(perf),
                            end_bias=dev[R['end']].mean() if R['end'].any() else np.nan,
                            end_absdev=np.abs(dev[R['end']]).mean() if R['end'].any() else np.nan,
                            final_dev=dev[-1],
                            fb_bias=dev[R['fer_before']].mean() if R['fer_before'].any() else np.nan,
                            body_corr=np.corrcoef(base[nbody], tdev[nbody])[0, 1],
                            body_same=np.mean(np.abs(base[nbody] - tdev[nbody]) < SAME_MS),
                            rough=np.median(np.abs(np.diff(lt)) / np.diff(x)),
                            end_tempo_ratio=(s[-2] / np.median(s))))
    return pool, per


def summarize(pool, per, meths):
    out = []
    for m in meths:
        q = {k: np.concatenate(v) if v else np.array([]) for k, v in pool[m].items()}
        rs = [r for r in per if r['method'] == m]
        g = lambda k: np.array([r[k] for r in rs], float)  # noqa: E731
        eb = g('end_bias')
        out.append({'方法': m,
                    '1つ抜き 全体 中央': np.median(q['loo_all']),
                    '1つ抜き 本体 平均': q['loo_body'].mean(),
                    '1つ抜き 曲末 平均': q['loo_end'].mean(),
                    '1つ抜き 最後の音': np.median(q['loo_final']),
                    '1つ抜き フェルマータ前': q['loo_fb'].mean() if len(q['loo_fb']) else np.nan,
                    '1つ抜き フェルマータ後': q['loo_fa'].mean() if len(q['loo_fa']) else np.nan,
                    '曲末の偏り 平均': np.nanmean(eb),
                    '曲末の偏り<-50ms の割合': np.nanmean(eb < -50),
                    '曲末 |ずれ| 平均': np.nanmean(g('end_absdev')),
                    '最後の音のずれ 中央': np.median(g('final_dev')),
                    'フェルマータ前の偏り': np.nanmean(g('fb_bias')) if np.isfinite(g('fb_bias')).any() else np.nan,
                    '本体 |ずれ| 中央': np.median(q['dev_body']),
                    '本体 相関(今と)': np.median(g('body_corr')),
                    '本体 相関 最小': np.min(g('body_corr')),
                    f'本体 変化<{SAME_MS}ms': np.median(g('body_same')),
                    f'本体 変化<{SAME_MS}ms 最小': np.min(g('body_same')),
                    '粗さ': np.median(g('rough'))})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('perfs', nargs='*')
    ap.add_argument('--data', help='PEDBのフォルダ(既定: 環境変数 PEDB_DIR か リポジトリ直下の data)')
    ap.add_argument('--split', choices=['dev', 'test', 'all'], default='dev')
    ap.add_argument('--sweep', action='store_true', help='adaptive の BIAS_REL を振る(DEV で決めるため)')
    ap.add_argument('--out', default='output/local_tempo')
    a = ap.parse_args()
    root = pedb.data_dir(a.data)
    perfs = a.perfs or pedb.list_performances(root)
    if a.split != 'all':
        perfs = [p for p in perfs if (pedb.piece_of(p) in DEV_PIECES) == (a.split == 'dev')]
    meths = methods(a.sweep)
    pool, per = evaluate(root, perfs, meths)
    summ = summarize(pool, per, meths)
    tag = a.split + ('_sweep' if a.sweep else '')
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, f'summary_{tag}.csv'), 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(summ[0]))
        w.writeheader()
        w.writerows({k: nt.fmt(v) for k, v in r.items()} for r in summ)
    with open(os.path.join(a.out, f'perf_{tag}.csv'), 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(per[0]))
        w.writeheader()
        w.writerows({k: nt.fmt(v) for k, v in r.items()} for r in per)
    nperf = len({r['performance'] for r in per})
    npiece = len({r['piece'] for r in per})
    print(f'{a.split}: {nperf} 演奏・{npiece} 曲(ms。1つ抜き=予測誤差、偏り=曲末の出来事のずれの平均、相関=本体の timing_dev の今の方法との相関)')
    keys = list(summ[0])[1:]
    short = ['LOO全体中', 'LOO本体', 'LOO曲末', 'LOO最後', 'LOOフ前', 'LOOフ後', '末偏り', '末<-50', '末|ずれ|',
             '最後ずれ', 'フ前偏り', '本体|ずれ|', '相関', '相関最小', '同じ', '同じ最小', '粗さ']
    print(f"{'方法':22s}" + ''.join(f'{s:>9s}' for s in short))
    for r in summ:
        cells = []
        for k in keys:
            v = r[k]
            cells.append(f'{v:9.3f}' if k.startswith('本体 相関') or k.startswith('本体 変化') or k in ('粗さ', '曲末の偏り<-50ms の割合')
                         else f'{v:9.1f}')
        print(f"{r['方法']:22s}" + ''.join(cells))
    print('->', a.out)


if __name__ == '__main__':
    main()
