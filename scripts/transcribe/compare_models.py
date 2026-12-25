#!/usr/bin/env python3
"""採譜モデル Kong と Transkun V2 を、同時記録MIDI(正解)に対して同じ条件で比べる。両モデルの一致・不一致も調べる

前提: eval_transcription.py(<trans>/kong/)と run_transkun.py(<trans>/transkun/)を実行してあること
使い方: uv run python scripts/transcribe/compare_models.py [--data ...] [--trans output/transcription] [--jobs 8]
出力: <trans>/model_comparison/ に report.md, per_performance.csv

指標は report_kong.py と同じ(同じ音高で発音 ±50ms、1対1、演奏ごと・モデルごとの一定のずれを差し引く)。
どちらのモデルも PEDB では調整していない。ベロシティの補正は1曲抜き。差の信頼区間は曲を単位にした再標本化で求める。
両モデルの一致は、正解を使わずに決める(推定どうしの一定のずれを差し引き、±50ms で1対1に対応させる)。
"""
import argparse
import concurrent.futures
import csv
import os
import sys
from collections import Counter

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'src'))
from music_io import midi, pedb  # noqa: E402
from piano_transcribe import evaluate as ev  # noqa: E402

MODELS = {'kong': 'Kong', 'transkun': 'Transkun V2'}
VEL_BINS = [0, 30, 45, 60, 75, 90, 128]
CLASSES = {'both': '両方が検出', 'kong_only': 'Kong だけ', 'transkun_only': 'Transkun だけ'}


def within(err, dur):
    """離鍵の許容(mir_eval の基準)"""
    return np.abs(err) <= np.maximum(0.05, 0.2 * dur)


def analyze(root, trans, p):
    f = pedb.perf_files(root, p)
    ref = midi.read_midi_notes(f['mid'])
    rped = midi.read_midi_pedal(f['mid'])
    sound = ev.extend_by_pedal(ref, rped)
    end = ref[:, 1].max()
    r = dict(perf=p, piece=pedb.piece_of(p), n_ref=len(ref), vel_ref=ref[:, 3])
    at_release = np.array([bool(((rped[:, 0] <= t) & (t < rped[:, 1])).any()) for t in ref[:, 1]])
    est, ok = {}, {}
    for m in MODELS:
        z = np.load(os.path.join(trans, m, p + '.npz'))
        e, ped = z['notes'].copy(), z['pedal']
        o = ev.constant_offset(e, ref)
        e[:, :2] -= o
        i, j = np.array(ev.match_notes(e, ref)).T
        est[m], ok[m] = e, np.isin(np.arange(len(e)), i)
        order = np.argsort(ref[j, 0], kind='stable')
        i, j = i[order], j[order]
        chord = []  # 和音内(正解の発音が 40ms 以内)の時間差とベロシティの差
        for a in range(len(j)):
            for b in range(a + 1, len(j)):
                dt = ref[j[b], 0] - ref[j[a], 0]
                if dt > 0.04:
                    break
                chord.append((dt, e[i[b], 0] - e[i[a], 0], ref[j[b], 3] - ref[j[a], 3], e[i[b], 3] - e[i[a], 3]))
        r[m] = dict(n_est=len(e), n_match=len(i), hit=np.isin(np.arange(len(ref)), j),
                    n_off=len(ev.match_notes(e, ref, offset=True)), n_snd=len(ev.match_notes(e, sound, offset=True)),
                    on_err=(e[i, 0] - ref[j, 0]) * 1000, rel_err=e[i, 1] - ref[j, 1], dur=ref[j, 1] - ref[j, 0],
                    ped=at_release[j], pitch=ref[j, 2], vt=ref[j, 3], ve=e[i, 3], chord=np.array(chord).reshape(-1, 4),
                    extra=Counter(ev.extra_note_kind(e[k], ref, sound) for k in np.where(~ok[m])[0]),
                    pedal_f1=ev.pedal_scores(ped - o, rped, end)['f1'] if len(rped) else np.nan)
    # 両モデルの一致
    k, t = est['kong'], est['transkun'].copy()
    d = ev.constant_offset(t, k)
    t[:, :2] -= d
    pk, pt = np.array(ev.match_notes(t, k)).T[::-1]
    only_k, only_t = np.setdiff1d(np.arange(len(k)), pk), np.setdiff1d(np.arange(len(t)), pt)
    # 統合: 両方の音は Kong の値を使い、片方だけの音を加える
    union = np.vstack([k, est['transkun'][only_t]])
    r['agree'] = dict(both=(len(pk), int(ok['kong'][pk].sum())), kong_only=(len(only_k), int(ok['kong'][only_k].sum())),
                      transkun_only=(len(only_t), int(ok['transkun'][only_t].sum())),
                      vel={'kong_only': (k[only_k, 3], ok['kong'][only_k]),
                           'transkun_only': (t[only_t, 3], ok['transkun'][only_t])})
    r['combo'] = {name: (len(x), len(ev.match_notes(x, ref)))
                  for name, x in [('一致した音だけ', k[pk]), ('どちらかが検出した音すべて', union)]}
    return r


def calibrate(rs, m):
    """線形+音高の補正(1曲抜き)。補正後の (推定, 正解) を演奏ごとに返す"""
    def feat(x):
        z = (x['pitch'] - 64) / 20
        return np.column_stack([np.ones_like(z), x['ve'], z, z * z, x['ve'] * z])
    out = []
    for r in rs:
        tr = [q[m] for q in rs if q['piece'] != r['piece']]
        beta = np.linalg.lstsq(np.vstack([feat(x) for x in tr]), np.concatenate([x['vt'] for x in tr]), rcond=None)[0]
        out.append((np.clip(feat(r[m]) @ beta, 1, 127), r[m]['vt']))
    return out


def micro(rs, m):
    return ev.prf(*(sum(x) for x in zip(*[(r[m]['n_match'], r[m]['n_est'], r['n_ref']) for r in rs])))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--data')
    ap.add_argument('--trans', default='output/transcription')
    ap.add_argument('--jobs', type=int, default=8)
    a = ap.parse_args()
    root = pedb.data_dir(a.data)
    allp = pedb.list_performances(root)
    perfs = [p for p in allp if all(os.path.exists(os.path.join(a.trans, m, p + '.npz')) for m in MODELS)]
    out = os.path.join(a.trans, 'model_comparison')
    os.makedirs(out, exist_ok=True)
    if a.jobs == 1:
        rs = [analyze(root, a.trans, p) for p in perfs]
    else:
        with concurrent.futures.ProcessPoolExecutor(a.jobs) as ex:
            rs = list(ex.map(analyze, [root] * len(perfs), [a.trans] * len(perfs), perfs))
    pieces = sorted({r['piece'] for r in rs})
    n_ref = sum(r['n_ref'] for r in rs)
    cat = lambda m, k: np.concatenate([r[m][k] for r in rs])
    md = ['# 採譜モデルの比較: Kong と Transkun V2', '',
          f'PEDB {len(perfs)} / {len(allp)} 演奏({len(pieces)} 曲)、正解 {n_ref:,} 音。', '']
    row = {}

    def add(label, m, text):
        row.setdefault(label, {})[m] = text
    for m in MODELS:
        s = micro(rs, m)
        add('再現率 / 適合率 / F1', m, f"{s['recall']:.1%} / {s['precision']:.1%} / {s['f1']:.4f}")
        f1 = np.array([ev.prf(r[m]['n_match'], r[m]['n_est'], r['n_ref'])['f1'] for r in rs])
        add('演奏ごとの F1: 中央値 / 最小', m, f'{np.median(f1):.3f} / {f1.min():.3f}')
        x = np.abs(cat(m, 'on_err'))
        add('発音の誤差: 中央値 / 90%点 / 10ms以内', m, f'{np.median(x):.2f} / {np.percentile(x, 90):.1f} ms / {(x <= 10).mean():.1%}')
        c = cat(m, 'chord')
        b = c[:, 0] >= 0.01
        add('和音内の時間差の相関: 全部 / 正解10ms以上', m, f'{np.corrcoef(c[:, 0], c[:, 1])[0, 1]:.2f} / {np.corrcoef(c[b, 0], c[b, 1])[0, 1]:.2f}')
        ne = sum(r[m]['n_est'] for r in rs)
        for lab, k in [('鍵を離した時刻', 'n_off'), ('ペダルで伸ばした音の終わり', 'n_snd')]:
            add(f'発音+離鍵 F1(正解 = {lab})', m, f"{ev.prf(sum(r[m][k] for r in rs), ne, n_ref)['f1']:.3f}")
        rel, dur, ped = cat(m, 'rel_err'), cat(m, 'dur'), cat(m, 'ped')
        for lab, q in [('踏んでいない', ~ped), ('踏んでいた', ped)]:
            add(f'離鍵の誤差(離鍵時にペダルを{lab}): 中央値 / 許容内', m, f'{np.median(np.abs(rel[q])) * 1000:.0f} ms / {within(rel, dur)[q].mean():.0%}')
        vr = np.median([np.corrcoef(r[m]['ve'], r[m]['vt'])[0, 1] for r in rs])
        add('ベロシティ 演奏内の相関の中央値(補正なし)', m, f'{vr:.3f}')
        cal = calibrate(rs, m)
        ce, ct = (np.concatenate(x) for x in zip(*cal))
        add('ベロシティ 平均絶対誤差: 補正なし / 線形+音高', m, f"{np.abs(cat(m, 've') - cat(m, 'vt')).mean():.1f} / {np.abs(ce - ct).mean():.2f}")
        add('ベロシティ 演奏内の相関の中央値(補正後)', m, f'{np.median([np.corrcoef(*x)[0, 1] for x in cal]):.3f}')
        add('和音内のベロシティの差の相関', m, f'{np.corrcoef(c[:, 2], c[:, 3])[0, 1]:.2f}')
        pf = np.array([r[m]['pedal_f1'] for r in rs])
        add('ペダル(10msごと)F1: 中央値 / 平均', m, f'{np.nanmedian(pf):.3f} / {np.nanmean(pf):.3f}')
    md += ['## 全体', '', '| 指標 | ' + ' | '.join(MODELS.values()) + ' |', '|---|---|---|']
    md += [f"| {k} | {v['kong']} | {v['transkun']} |" for k, v in row.items()]

    # 差の信頼区間(曲を単位にした再標本化)
    cnt = {m: np.array([[sum(r[m]['n_match'] for r in rs if r['piece'] == q), sum(r[m]['n_est'] for r in rs if r['piece'] == q),
                         sum(r['n_ref'] for r in rs if r['piece'] == q)] for q in pieces]) for m in MODELS}
    idx = np.random.default_rng(0).integers(0, len(pieces), (5000, len(pieces)))
    def boot(fn):
        d = fn(cnt['transkun'][idx].sum(1)) - fn(cnt['kong'][idx].sum(1))
        return np.percentile(d, [2.5, 97.5]) * 100, (fn(cnt['transkun'].sum(0)) - fn(cnt['kong'].sum(0))) * 100
    md += ['', '差(Transkun − Kong、ポイント。括弧は95%信頼区間):', '']
    for lab, fn in [('再現率', lambda c: c[..., 0] / c[..., 2]), ('適合率', lambda c: c[..., 0] / c[..., 1]),
                    ('F1', lambda c: 2 * c[..., 0] / (c[..., 1] + c[..., 2]))]:
        (lo, hi), d = boot(fn)
        md.append(f'- {lab}: {d:+.2f}({lo:+.2f} 〜 {hi:+.2f})')
    pf1 = {m: 2 * cnt[m][:, 0] / (cnt[m][:, 1] + cnt[m][:, 2]) for m in MODELS}
    md.append(f"- F1 が Transkun のほうが高い曲: {(pf1['transkun'] > pf1['kong']).sum()} / {len(pieces)}")

    vref = np.concatenate([r['vel_ref'] for r in rs])
    hit = {m: cat(m, 'hit') for m in MODELS}
    md += ['', '## 強さ別の再現率', '', '| 正解のベロシティ | 音の数 | Kong | Transkun V2 | どちらかが検出 |', '|---|---|---|---|---|']
    for lo, hi in zip(VEL_BINS[:-1], VEL_BINS[1:]):
        q = (vref >= lo) & (vref < hi)
        md.append(f"| {lo}–{hi - 1} | {q.sum():,} | {hit['kong'][q].mean():.1%} | {hit['transkun'][q].mean():.1%} | {(hit['kong'] | hit['transkun'])[q].mean():.1%} |")
    ex_ = {m: sum((r[m]['extra'] for r in rs), Counter()) for m in MODELS}
    md += ['', '## 余分な音の内訳', '', '| 種類 | Kong | Transkun V2 |', '|---|---|---|']
    md += [f"| {k} | {ex_['kong'][k]:,} | {ex_['transkun'][k]:,} |" for k, _ in (ex_['kong'] + ex_['transkun']).most_common()]

    md += ['', '## 両モデルの一致と正しさ', '', '| | 音の数 | 正解にある割合 | 演奏ごとの最小 |', '|---|---|---|---|']
    for c, lab in CLASSES.items():
        n, h = (sum(r['agree'][c][i] for r in rs) for i in (0, 1))
        low = min(r['agree'][c][1] / r['agree'][c][0] for r in rs if r['agree'][c][0] >= 20) if c == 'both' else None
        md.append(f"| {lab} | {n:,} | {h / n:.1%} | {f'{low:.1%}' if low is not None else '-'} |")
    md += ['', '片方だけが検出した音の、推定ベロシティ別の正しさ(どちらも補正なしの値):', '',
           '| 推定のベロシティ | Kong だけ | Transkun だけ |', '|---|---|---|']
    cv = {c: [np.concatenate([r['agree']['vel'][c][i] for r in rs]) for i in (0, 1)] for c in ('kong_only', 'transkun_only')}
    for lo, hi in zip(VEL_BINS[:-1], VEL_BINS[1:]):
        cell = []
        for v, o in cv.values():
            q = (v >= lo) & (v < hi)
            cell.append(f'{o[q].mean():.0%}({q.sum():,}音)' if q.any() else '-')
        md.append(f'| {lo}–{hi - 1} | ' + ' | '.join(cell) + ' |')
    md += ['', '| 組み合わせ | 再現率 | 適合率 | F1 |', '|---|---|---|---|']
    for name in rs[0]['combo']:
        s = ev.prf(sum(r['combo'][name][1] for r in rs), sum(r['combo'][name][0] for r in rs), n_ref)
        md.append(f"| {name} | {s['recall']:.1%} | {s['precision']:.1%} | {s['f1']:.4f} |")

    with open(os.path.join(out, 'per_performance.csv'), 'w', newline='') as fo:
        w = csv.writer(fo)
        w.writerow(['performance', 'n_ref'] + [f'{m}_{k}' for m in MODELS for k in ('recall', 'precision', 'f1', 'onset_median_ms', 'vel_r', 'pedal_f1')])
        for r in rs:
            line = [r['perf'], r['n_ref']]
            for m in MODELS:
                x = r[m]
                s = ev.prf(x['n_match'], x['n_est'], r['n_ref'])
                line += [f'{v:.4f}' for v in (s['recall'], s['precision'], s['f1'], np.median(np.abs(x['on_err'])),
                                              np.corrcoef(x['ve'], x['vt'])[0, 1], x['pedal_f1'])]
            w.writerow(line)
    text = '\n'.join(md) + '\n'
    open(os.path.join(out, 'report.md'), 'w', encoding='utf-8').write(text)
    print(text + f'-> {out}')


if __name__ == '__main__':
    main()
