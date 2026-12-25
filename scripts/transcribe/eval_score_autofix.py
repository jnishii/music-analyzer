#!/usr/bin/env python3
"""楽譜を手がかりにした採譜の自動補正の規則を、PEDB で検証する

採譜モデルの出力(--base。transkun なら Kong の手がかりを combine.py で換算して併用)を楽譜と対応付け(alignment.align)、違いごとに次の規則を試す。
  追加: 楽譜にあって出力にない音 -> 楽譜から予測した時刻の近く(±100ms)で、その音高の発音の出力の山が τ 以上なら足す
        (山の位置に発音時刻を置く。refine.find_onset)
  削除: 楽譜になく出力にある音 -> 次のどちらかに当たれば消す
        再検出: 同じ音高の直前の音が、この音の始まる直前(30ms 以内)に終わっている(モデルは同じ音高の
                新しい発音で前の音を打ち切るので、1つの音が割れるとこの形になる)
        倍音:   1〜2 オクターブ・12度下の音が ±50ms 以内に始まっている
        どちらについても、Kong も検出した音かどうかと、その位置の Kong の発音の出力の山(peak、±30ms)で分けて数える
正解: 同時記録MIDI と matchファイル。
  追加が正しい = その楽譜の音が実際に弾かれていて、置いた時刻が正しい発音から 50ms 以内
  削除が正しい = その音が同時記録MIDI のどの音とも対応しない(採譜の誤り)
調整は DEV の曲だけで見て決め、TEST(それ以外の曲)で精度を報告する。

前提: output/transcription/kong_frames/<演奏名>.npz(save_kong_frames.py)、transkun/<演奏名>.npz(run_transkun.py)
使い方: python3 scripts/transcribe/eval_score_autofix.py [--base transkun|kong] [--split dev|test|all] [--jobs 8]
"""
import argparse
import concurrent.futures
import glob
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'src'))
from alignment import align, notation  # noqa: E402
from music_io import midi, musicxml, pedb  # noqa: E402
from piano_transcribe import combine, evaluate as ev, refine  # noqa: E402

DEV_PIECES = ['bac-inv001', 'chp-etd003', 'moz-snt331-1', 'chp-nct002', 'deb-pld108', 'bet-snt014-1', 'sch-knd007']
TAUS = [0.02, 0.05, 0.1, 0.2, 0.3]

BINS = [(0, 0.02), (0.02, 0.05), (0.05, 0.1), (0.1, 0.3), (0.3, 9)]       # 追加: 予測時刻の近くの手がかり
PEAK_BINS = [(0, 0.1), (0.1, 0.3), (0.3, 0.7), (0.7, 0.9), (0.9, 9)]          # 削除: その音の位置の発音の出力の山


def analyze(root, trans, base, p):
    """戻り値: (追加 [(手がかり, 弾かれていたか, 置いた時刻が正しいか)], 削除 [(種類, Kong も検出したか, 採譜の誤りか, peak)])"""
    adds, dels = [], []
    f = pedb.perf_files(root, p)
    z = np.load(os.path.join(trans, 'kong_frames', p + '.npz'))
    out = {k: z[k].astype(np.float32) for k in ('reg_onset_output', 'velocity_output', 'frame_output')}
    n = z['notes']
    both = np.ones(len(n), bool)
    if base == 'transkun':
        kn, n = n, np.load(os.path.join(trans, 'transkun', p + '.npz'))['notes']
        conv = combine.fit(n, kn)
        out.update(conv)
        both = combine.supported(n, combine.to_base(kn, conv))
    ref = midi.read_midi_notes(f['mid'])
    o = ev.constant_offset(n, ref)
    xml = sorted(glob.glob(os.path.join(f['dir'], '*.xml')))[0]
    tpqn, score, dups = musicxml.load_musicxml(xml)
    match, _ = pedb.load_match(f['match'])
    # 正解: 楽譜の音 -> 弾かれた発音時刻(録音の時刻に直す)
    played = {}
    for m in match:
        if m['note_id'] != '*' and m['status'] == 0:
            played.setdefault(m['note_id'], m['on'] + o)
    groups = {i: g for g in dups for i in g}
    # 採譜の出力の各音が本物か(同時記録MIDI と対応するか)
    real = {e for e, _ in ev.match_notes(n - [o, o, 0, 0], ref)}
    order = np.lexsort((n[:, 2], n[:, 0]))
    rows, miss = align.align(tpqn, score, dups, n)
    ev_t = {}
    for r in rows:
        if r['status'] == 0 and r['err'] == 0 and r['note_id'] in score:
            ev_t.setdefault(score[r['note_id']]['stime'] / tpqn, []).append(r['on'])
    tm = notation.TimeMap(list(ev_t), [float(np.median(v)) for v in ev_t.values()])
    for i in miss:
        s = score.get(i)
        if s is None or s['kind'] != 'chord':
            continue
        pred = float(np.interp(s['stime'] / tpqn, tm.b, tm.t))
        t, e = refine.find_onset(out, s['pitch'], pred, 0.1)
        truth = next((played[g] for g in groups.get(i, [i]) if g in played), None)
        adds.append((e, truth is not None, truth is not None and abs(t - truth) <= 0.05))
    sk = n[order]
    for r in rows:
        if r['note_id'] != '*':
            continue
        j = r['id']
        on, pch = sk[j, 0], sk[j, 2]
        # 再検出: 同じ音高の直前の音が、この音の始まる直前(30ms 以内)に終わっている(1つの音が割れた)
        redet = np.any((sk[:, 2] == pch) & (sk[:, 0] < on - 0.03) & (sk[:, 1] >= on - 0.03))
        harm = np.any(np.isin(pch - sk[:, 2], [12, 19, 24]) & (np.abs(sk[:, 0] - on) <= 0.05))
        dels.append(('再検出' if redet else ('倍音' if harm else 'その他'), bool(both[order[j]]), int(order[j]) not in real,
                     refine.find_onset(out, int(pch), float(on), 0.03)[1]))
    return adds, dels


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--data')
    ap.add_argument('--trans', default='output/transcription')
    ap.add_argument('--base', choices=['transkun', 'kong'], default='transkun')
    ap.add_argument('--split', choices=['dev', 'test', 'all'], default='dev')
    ap.add_argument('--jobs', type=int, default=8)
    a = ap.parse_args()
    root = pedb.data_dir(a.data)
    need = ['kong_frames'] + (['transkun'] if a.base == 'transkun' else [])
    perfs = [p for p in pedb.list_performances(root)
             if all(os.path.exists(os.path.join(a.trans, d, p + '.npz')) for d in need)]
    if a.split != 'all':
        perfs = [p for p in perfs if (pedb.piece_of(p) in DEV_PIECES) == (a.split == 'dev')]
    args = [root] * len(perfs), [a.trans] * len(perfs), [a.base] * len(perfs), perfs
    if a.jobs == 1:
        rs = list(map(analyze, *args))
    else:
        with concurrent.futures.ProcessPoolExecutor(a.jobs) as ex:
            rs = list(ex.map(analyze, *args))
    A = np.array([x for r in rs for x in r[0]], float)
    dels = [x for r in rs for x in r[1]]
    e, pl, ok = A[:, 0], A[:, 1].astype(bool), A[:, 2].astype(bool)
    print(f'== {a.base}, {a.split}: {len(perfs)} 演奏 ==')
    print(f'楽譜にあって出力にない音 {len(A):,}(うち実際に弾かれていた {pl.sum():,}、弾かれていなかった {(~pl).sum():,})')
    print('  手がかり τ 以上を足す規則')
    print('  τ     足す音   正しい(弾かれていて50ms以内)  弾かれていない音を足した  弾かれていた音のうち足せた割合')
    for tau in TAUS:
        s = e >= tau
        print(f'  {tau:<5} {s.sum():6,}   {ok[s].mean() if s.any() else float("nan"):6.1%}                  '
              f'{(~pl[s]).sum():5,}                    {(s & ok).sum() / max(pl.sum(), 1):6.1%}')
    print('  手がかりの範囲ごとの正しさ(GUI の表示に使う)')
    for lo, hi in BINS:
        s = (e >= lo) & (e < hi)
        print(f'  {lo}〜{hi if hi < 9 else ""}: {s.sum():,} 音、足すと正しい {ok[s].mean() if s.any() else float("nan"):.1%}')
    print(f'\n楽譜になく出力にある音 {len(dels):,}(うち採譜の誤り {sum(x[2] for x in dels):,})')
    show = lambda label, k: k and print(f'  {label}: {len(k):,} 音、うち採譜の誤り {np.mean([x[2] for x in k]):.1%}')
    for kind in ['再検出', '倍音', 'その他']:
        k = [x for x in dels if x[0] == kind]
        show(kind, k)
        if a.base == 'transkun':
            show('  Kong も検出', [x for x in k if x[1]])
            show('  Kong は検出せず', [x for x in k if not x[1]])
    print('  発音の出力の山(peak)ごと:')
    for lo, hi in PEAK_BINS:
        k = [x for x in dels if lo <= x[3] < hi]
        show(f'  {lo}〜{hi if hi < 9 else ""}', k)
        for kind in ['再検出', '倍音', 'その他']:
            show(f'      {kind}', [x for x in k if x[0] == kind])
    if a.base == 'transkun':
        rule = lambda x: x[0] == '再検出' or not x[1]
        show('削除を提案する音(再検出か、Kong が検出せず)', [x for x in dels if rule(x)])
        show('削除を提案しない音', [x for x in dels if not rule(x)])


if __name__ == '__main__':
    main()
