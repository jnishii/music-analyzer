"""(b') の判定の単位(切り口・拍・半小節・小節)とまとめ方を BCMCL で比べる(T53 の手順 3)

**学習の環境で動かす**(/Users/jun/git/8-Claude/music-analysis/harmonic_analysis-env-ml)。交差検証の分け方と DNN の設定は train_models.py と同じ
(旋律でまとめた組の 10 分割。各曲はその曲を学習に使っていないモデルで判定する)。

まとめ方(単位ごと。正解は単位に重なる切り口の D の和音名の長さの多数。bcmcl_units.py):
  vote   (i)   切り口ごとに判定し、単位の中で重なる長さの重みで多数決(score_analysis.chord_dnn.vote)
  prob   (i')  同じく、確率 × 重なる長さの和で決める
  pool   (ii)  単位の中で鳴った音高クラスをまとめた入力で、切り口で学習したモデルが 1 回判定(chord_dnn.pool)
  train  (iii) 同じまとめ方の入力と単位の正解で学習し直したモデルで判定(単位ごとに別のモデル)

使い方:
    <環境>/bin/python scripts/score/harmonic_analysis/eval_units.py --slices <slices.py の出力> --ref <BCMCL>/Algorithm_D --out <出力>
出力: 表(標準出力)と <出力>/units_summary.json
"""

import argparse
import json
import os
import sys
import time

import numpy as np
from sklearn.model_selection import GroupKFold

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bcmcl_units as bu  # noqa: E402
from bcmcl_units import chord_dnn  # noqa: E402
from compare import match_level  # noqa: E402
from train_models import make_groups, mlp  # noqa: E402

UNITS = ['slice', 'beat', 'half', 'measure']


def train_xy(pieces, names, unit):
    """学習の入力と正解(12 の調に移す)。unit が slice なら切り口、ほかはまとめた入力(iii)"""
    X, y = [], []
    for p in names:
        pc = pieces[p]
        if unit == 'slice':
            rows, labs = pc['slices'], pc['cls']
        else:
            units = bu.units_of(pc, unit)
            rows = chord_dnn.pool(pc['slices'], units)
            labs = [c or 'none' for c in bu.unit_truth(pc, units)]
        for k in range(12):
            X.append(chord_dnn.windowed([chord_dnn.feature(r, k) if r else [0.0] * 39 for r in rows]))
            y += [bu.shift_class(c, k) for c in labs]
    return np.vstack(X), y


def level(a, b):
    if not a or not b:
        return 0
    return match_level(chord_dnn.label_name(a), chord_dnn.label_name(b))


def main():
    ap = argparse.ArgumentParser(description="(b') の判定の単位とまとめ方を BCMCL で比べる")
    ap.add_argument('--slices', required=True)
    ap.add_argument('--ref', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--folds', type=int, default=10)
    ap.add_argument('--group-threshold', type=float, default=0.7)
    ap.add_argument('--seed', type=int, default=0)
    args = ap.parse_args()

    pieces = bu.load(args.slices, args.ref)
    names = sorted(pieces)
    groups = make_groups(pieces, args.group_threshold)
    gid = {n: gi for gi, g in enumerate(groups) for n in g}
    print(f'曲 {len(names)}、組 {len(groups)}', flush=True)
    # 単位ごとに、曲ごとの予測を集める: pred[unit][how][曲] = クラスの列
    pred = {u: {h: {} for h in ('vote', 'prob', 'pool', 'train')} for u in UNITS}
    t0 = time.time()
    for fold, (tr, te) in enumerate(GroupKFold(n_splits=args.folds).split(np.arange(len(names)), groups=[gid[n] for n in names])):
        trn = [names[i] for i in tr]
        X, y = train_xy(pieces, trn, 'slice')
        clf = mlp(args.seed).fit(X, y)
        classes = list(clf.classes_)
        unit_clf = {}
        for u in UNITS[1:]:
            Xu, yu = train_xy(pieces, trn, u)
            unit_clf[u] = mlp(args.seed).fit(Xu, yu)
        for i in te:
            p = names[i]
            pc = pieces[p]
            Xt = chord_dnn.windowed([chord_dnn.feature(sl) for sl in pc['slices']])
            P = clf.predict_proba(Xt)
            lab = [classes[j] for j in P.argmax(1)]
            probs = [dict(zip(classes, row)) for row in P]
            pred['slice']['vote'][p] = lab
            for u in UNITS[1:]:
                units = bu.units_of(pc, u)
                pred[u]['vote'][p] = chord_dnn.vote(pc['slices'], lab, units)
                pred[u]['prob'][p] = chord_dnn.vote(pc['slices'], lab, units, probs=probs)
                pooled = chord_dnn.pool(pc['slices'], units)
                rows = chord_dnn.windowed([chord_dnn.feature(r) if r else [0.0] * 39 for r in pooled])
                pred[u]['pool'][p] = [c if r else None for c, r in zip(clf.predict(rows), pooled)]
                pred[u]['train'][p] = [c if r else None for c, r in zip(unit_clf[u].predict(rows), pooled)]
        print(f'分割 {fold + 1}/{args.folds}({time.time() - t0:.0f} 秒)', flush=True)

    summary = {}
    print('| 単位 | まとめ方 | 単位の数(和音のある) | 正解の変わり目 | 予測の変わり目 | 根音 | 三和音 | 完全 |')
    print('|---|---|---|---|---|---|---|---|')
    for u in UNITS:
        truth = {}
        for p in names:
            pc = pieces[p]
            # 正解はクラスのリスト(切り口は D の和音名すべて、単位は重みが最大のものすべて。どれかに合えば一致)
            truth[p] = pc['cls_all'] if u == 'slice' else bu.unit_truth(pc, bu.units_of(pc, u), ties=True)
        for h, by in pred[u].items():
            if not by:
                continue
            n = lv1 = lv2 = lv3 = 0
            ch_t = ch_p = 0
            for p in names:
                t, q = truth[p], by[p]
                ch_t += bu.changes([b[0] if b else None for b in t])
                ch_p += bu.changes([c if c != 'none' else None for c in q])
                for a, b in zip(q, t):
                    if not b:
                        continue
                    n += 1
                    a = a if a != 'none' else None
                    lv = max(level(a, x) for x in b)
                    lv1 += lv >= 1
                    lv2 += lv >= 2
                    lv3 += lv >= 3
            row = dict(units=n, truth_changes=ch_t, pred_changes=ch_p, root=lv1 / n, triad=lv2 / n, exact=lv3 / n)
            summary[f'{u}/{h}'] = row
            print(f'| {u} | {h} | {n} | {ch_t} | {ch_p} | {100 * lv1 / n:.1f}% | {100 * lv2 / n:.1f}% | {100 * lv3 / n:.1f}% |')
    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, 'units_summary.json'), 'w') as f:
        json.dump(summary, f, indent=1)


if __name__ == '__main__':
    main()
