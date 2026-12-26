#!/usr/bin/env python3
"""annotator の「見落としの候補」(楽譜を使わない。画面の点線)がどれだけ正しいかを、PEDB で測る(T69)

候補: Kong のフレームごとの出力から低いしきい値で取り出した音のうち、基本の音符(--base)にないもの。
  annotator と同じ手順・同じ関数で作る(combine.py で時刻とベロシティを換算し、server._new_candidates で重なりを除く)。
正解: 同時記録 MIDI の音のうち、基本の音符と対応しないもの(= 実際の見落とし。同じ音高・発音 ±50ms、1対1)。
  候補が正しい = 見落としのどれかと対応する
  適合率 = 正しい候補 / 候補、再現率 = 正しい候補 / 見落とし
候補の形(上から順に当てはめる。正解は見ない)
  鳴っている途中 = 同じ音高の基本の音の、鍵を押している間に始まる(打ち直しか、再検出の誤り)
  ペダルの響き   = 同じ音高の基本の音が、鍵を離した後もペダル(基本のモデルの推定)で響いている間に始まる
  倍音           = 1〜2 オクターブ・12 度下の基本の音が ±50ms 以内に始まっている
  その他
信頼区間は曲を単位にした再標本化(2000 回、95%)。条件を選ぶときは --split dev だけを見て、test は 1 度だけ動かす。

前提: output/transcription/kong_frames/<演奏名>.npz(save_kong_frames.py)、transkun/<演奏名>.npz(run_transkun.py)
使い方: uv run python scripts/transcribe/eval_candidates.py [--base transkun|kong] [--split dev|test] [--jobs 5]
"""
import argparse
import concurrent.futures
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'src'))
from music_io import midi, pedb  # noqa: E402
from piano_transcribe import combine, evaluate as ev, kong, refine  # noqa: E402
from piano_transcribe.annotator.server import CAND_THRESHOLD, _new_candidates  # noqa: E402

DEV_PIECES = ['bac-inv001', 'chp-etd003', 'moz-snt331-1', 'chp-nct002', 'deb-pld108', 'bet-snt014-1', 'sch-knd007']
THRESHOLDS = [0.05, 0.1, 0.2, 0.3]
PEAKS = [(0, 0.2), (0.2, 0.3), (0.3, 0.5), (0.5, 0.7), (0.7, 9)]
FORMS = ['鳴っている途中', 'ペダルの響き', '倍音', 'その他']


def ring_ends(notes, pedal):
    """各音が響き終わる時刻: 鍵を離した時にペダルを踏んでいれば、そのペダルを離す時刻"""
    end = notes[:, 1].copy()
    for a, b in pedal:
        s = (notes[:, 1] >= a) & (notes[:, 1] < b)
        end[s] = np.maximum(end[s], b)
    return end


def forms(cand, notes, pedal):
    """候補ごとの形(FORMS の番号)"""
    res = np.full(len(cand), 3)
    ring = ring_ends(notes, pedal)
    for i, (on, _, p, _) in enumerate(cand):
        same = (notes[:, 2] == p) & (notes[:, 0] < on)
        if np.any(same & (notes[:, 1] > on)):
            res[i] = 0
        elif np.any(same & (ring > on)):
            res[i] = 1
        elif np.any(np.isin(p - notes[:, 2], [12, 19, 24]) & (np.abs(notes[:, 0] - on) <= 0.05)):
            res[i] = 2
    return res


def analyze(root, trans, base, p):
    """戻り値: dict(piece, missed(見落としのベロシティ), cands {しきい値: 行 [正しいか, 形, 山, 発音の差, ベロシティの差, 正解のベロシティ]})"""
    z = np.load(os.path.join(trans, 'kong_frames', p + '.npz'))
    out = {k: z[k].astype(np.float32) for k in kong.OUTPUT_KEYS if k in z.files}
    # save_kong_frames.py は離鍵の出力を残していない。発音・音高・ベロシティは離鍵の出力によらず決まるので 0 で埋める(離鍵は使わない)
    out.setdefault('reg_offset_output', np.zeros_like(out['reg_onset_output']))
    notes, pedal = np.asarray(z['notes'], float), z['pedal']
    conv = None
    if base == 'transkun':
        t = np.load(os.path.join(trans, 'transkun', p + '.npz'))
        kong_notes, notes, pedal = notes, np.asarray(t['notes'], float), t['pedal']
        conv = combine.fit(notes, kong_notes)
    ref = midi.read_midi_notes(pedb.perf_files(root, p)['mid'])
    o = ev.constant_offset(notes, ref)
    found = {r for _, r in ev.match_notes(notes - [o, o, 0, 0], ref)}
    missed = ref[[i for i in range(len(ref)) if i not in found]]
    # 最も低いしきい値で 1 度だけ取り出し、山の高さで絞る(しきい値ごとに取り出すのと同じ音になる)。
    # 発音時刻は山のフレーム ±0.5 なので、前後のフレームの大きい方が山の高さ
    low, _ = kong.events_from_output(out, onset_threshold=min(THRESHOLDS))
    x, k, fr = out['reg_onset_output'], low[:, 2].astype(int) - refine.BEGIN_NOTE, low[:, 0] * kong.FPS
    n0 = np.floor(fr + 1e-3).astype(int)
    height = np.maximum(x[n0, k], x[np.minimum(n0 + 1, len(x) - 1), k])
    res, src = {}, dict(out, **(conv or {}))
    for th in THRESHOLDS:
        cand = low[height > th]
        if conv:
            cand = combine.to_base(cand, conv)
        cand = _new_candidates(cand, notes)
        hit = dict(ev.match_notes(cand - [o, o, 0, 0], missed))
        form = forms(cand, notes, pedal)
        rows = []
        for i, c in enumerate(cand):
            peak = refine.find_onset(src, int(c[2]), float(c[0]), 0.03)[1]
            r = missed[hit[i]] if i in hit else None
            rows.append([r is not None, form[i], peak] +
                        ([np.nan] * 3 if r is None else [c[0] - o - r[0], c[3] - r[3], r[3]]))
        res[th] = np.array(rows, float).reshape(-1, 6)
    return dict(perf=p, piece=pedb.piece_of(p), n_ref=len(ref), missed=missed[:, 3], cands=res)


def rates(rs, select, th):
    """曲ごとの (候補, 正しい候補, 見落とし) の数"""
    pieces = sorted({r['piece'] for r in rs})
    N = np.zeros((len(pieces), 3))
    for r in rs:
        c = r['cands'][th]
        s = select(c)
        N[pieces.index(r['piece'])] += [s.sum(), c[s, 0].sum(), len(r['missed'])]
    return N


def line(label, N, perfs, rng):
    n, ok, m = N.sum(0)
    if not n:
        print(f'  {label}: 候補なし')
        return
    b = N[rng.integers(0, len(N), (2000, len(N)))].sum(1)
    with np.errstate(invalid='ignore', divide='ignore'):
        P, R = (np.nanpercentile(v, [2.5, 97.5]) for v in (b[:, 1] / b[:, 0], b[:, 1] / b[:, 2]))
    print(f'  {label}: 候補 {n:6,.0f}(1演奏 {n / perfs:5.1f})  適合率 {ok / n:6.1%} [{P[0]:.1%}, {P[1]:.1%}]  '
          f'再現率 {ok / m:6.1%} [{R[0]:.1%}, {R[1]:.1%}]')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--data')
    ap.add_argument('--trans', default='output/transcription')
    ap.add_argument('--base', choices=['transkun', 'kong'], default='transkun')
    ap.add_argument('--split', choices=['dev', 'test'], default='dev')
    ap.add_argument('--jobs', type=int, default=5)
    a = ap.parse_args()
    root = pedb.data_dir(a.data)
    perfs = [p for p in pedb.list_performances(root) if (pedb.piece_of(p) in DEV_PIECES) == (a.split == 'dev')]
    args = [root] * len(perfs), [a.trans] * len(perfs), [a.base] * len(perfs), perfs
    if a.jobs == 1:
        rs = list(map(analyze, *args))
    else:
        with concurrent.futures.ProcessPoolExecutor(a.jobs) as ex:
            rs = list(ex.map(analyze, *args))
    rng = np.random.default_rng(0)
    n_ref, n_miss = sum(r['n_ref'] for r in rs), sum(len(r['missed']) for r in rs)
    print(f'== {a.base}, {a.split}: {len(rs)} 演奏・{len({r["piece"] for r in rs})} 曲、正解 {n_ref:,} 音、見落とし {n_miss:,} 音 ==')
    every = lambda c: np.ones(len(c), bool)
    print('しきい値ごと')
    for th in THRESHOLDS:
        line(f'{th:<4}', rates(rs, every, th), len(rs), rng)
    th = CAND_THRESHOLD
    print(f'形ごと(しきい値 {th})')
    for k, name in enumerate(FORMS):
        line(name, rates(rs, lambda c: c[:, 1] == k, th), len(rs), rng)
    print(f'発音の出力の山ごと(しきい値 {th})')
    for lo, hi in PEAKS:
        line(f'山 {lo}〜{hi if hi < 9 else ""}', rates(rs, lambda c: (c[:, 2] >= lo) & (c[:, 2] < hi), th), len(rs), rng)
    print(f'形と発音の出力の山(しきい値 {th})')
    for k, name in enumerate(FORMS):
        for lo, hi in PEAKS:
            line(f'{name} 山 {lo}〜{hi if hi < 9 else ""}', rates(rs, lambda c: (c[:, 1] == k) & (c[:, 2] >= lo) & (c[:, 2] < hi), th),
                 len(rs), rng)
    print('「その他」だけを、しきい値ごとに')
    for t in THRESHOLDS:
        line(f'{t:<4}', rates(rs, lambda c: c[:, 1] == 3, t), len(rs), rng)
    C = np.vstack([r['cands'][th] for r in rs])
    C = C[C[:, 0] == 1]
    print(f'正しい候補 {len(C):,} 音の値(しきい値 {th}): 発音の差の絶対値 中央値 {np.median(np.abs(C[:, 3])) * 1000:.1f}ms・'
          f'90% 点 {np.percentile(np.abs(C[:, 3]), 90) * 1000:.1f}ms、ベロシティの差 平均 {C[:, 4].mean():+.1f}・平均絶対誤差 {np.abs(C[:, 4]).mean():.1f}')
    per = np.array([[len(r['cands'][th]), r['cands'][th][:, 0].sum()] for r in rs])
    print(f'演奏ごとの候補の数: 中央値 {np.median(per[:, 0]):.0f}・最大 {per[:, 0].max():.0f}、正しい候補が 1 つもない演奏 {(per[:, 1] == 0).sum()} / {len(rs)}')


if __name__ == '__main__':
    main()
