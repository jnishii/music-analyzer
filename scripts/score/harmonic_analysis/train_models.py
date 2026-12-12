"""数字付き低音なしで和音名を出す 2 つの学習の道を、今の Python と scikit-learn で作り直して交差検証する(T53)

**専用の環境で動かす**(/Users/jun/git/8-Claude/music-analysis/harmonic_analysis-env-ml: Python 3.12 + numpy + scikit-learn)。
harmonic_analysis のコードは使わない。論文(Ju et al. ISMIR 2019・2020)とコードの読み取りから、考え方だけを同じにして書いた。

(b') 直接の和音名(ISMIR 2019 の Model 3「direct harmonic analysis」と同じ考え方)
    入力: 切り口ごとに 音高クラス(12)・新しく鳴った音高クラス(12)・低音の音高クラス(12)・拍(強拍・拍頭・拍の裏の 3)を、
          前後 1 つずつの切り口と並べる(W1。3 × 39 = 117 次元)
    出力: 和音名(根音 × 種類)の多クラス。正解は BCMCL の Algorithm D の和音名(2 つあれば 1 つ目)
    学習: 12 の調に移して増やす。多層パーセプトロン(隠れ層 300 × 3、Adam、検証の 10% で早めに止める)
(c') 数字付き低音の推定(ISMIR 2020 と同じ考え方)-> Algorithm A〜D の規則
    入力: 低音からの半音数で表した 鳴っている音(12)・新しく鳴った音(12)・拍(3)を、前後 1 つずつと並べる(81 次元)
    出力: 数字が示す音の低音からの半音数(12 の多ラベル)。正解は BCFB のバッハの数字(slices.py の fb_rel)
    予測した数字は write_fb.py で歌詞の楽譜に書き戻し、run_rules.py で Algorithm D を通す

評価: コラール単位の 10 分割の交差検証。同じ旋律(ソプラノの音程の列が似ている曲)と a/b の版は同じ組にまとめる。

使い方:
    <環境>/bin/python scripts/score/harmonic_analysis/train_models.py --slices <slices.py の出力> --ref <BCMCL>/Algorithm_D --out <出力>
出力: <出力>/b_direct/<曲名>.json({"labels": [[和音名], ...]})、<出力>/c_fb/<曲名>.json({"fb_rel": ...})、
      <出力>/groups.json(組)、<出力>/summary.json(数字付き低音の一致率など)
"""

import argparse
import difflib
import json
import os
import sys
import time

import numpy as np
from sklearn.model_selection import GroupKFold
from sklearn.neural_network import MLPClassifier

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from compare import carried, parse_label, piece_name, xml_dir, xml_slices  # noqa: E402

PC_NAME = ['C', 'C#', 'D', 'E-', 'E', 'F', 'F#', 'G', 'A-', 'A', 'B-', 'B']


def meter3(s):
    """拍の 3 次元: 小節の頭 / 拍の頭 / 拍の裏"""
    down = 1.0 if s['bs'] >= 1.0 else 0.0
    on = 1.0 if (not down and float(s['beat']).is_integer()) else 0.0
    return [down, on, 1.0 - down - on]


def windowed(rows, w=1):
    """前後 w の切り口の特徴を並べる(端は 0)"""
    rows = np.asarray(rows, dtype=np.float32)
    n, d = rows.shape
    pad = np.zeros((w, d), dtype=np.float32)
    big = np.vstack([pad, rows, pad])
    return np.hstack([big[k:k + n] for k in range(2 * w + 1)])


def roll(v, k):
    return list(np.roll(v, k))


def feat_direct(sl, k=0):
    """(b') の 1 つの切り口の特徴(k 半音移した形)"""
    bass = [0] * 12
    bass[(sl['bass'] + k) % 12] = 1
    return roll(sl['abs'], k) + roll(sl['on'], k) + bass + meter3(sl)


def feat_fb(sl):
    """(c') の 1 つの切り口の特徴(低音からの半音数なので移調しても同じ)"""
    return sl['rel'] + sl['rel_on'] + meter3(sl)


def soprano_intervals(sop):
    seq = []
    for a, b in zip(sop, sop[1:]):
        if a != b:
            seq.append(b - a)
    return seq


def make_groups(pieces, threshold):
    """同じ旋律・a/b の版を 1 つの組にする(union-find)"""
    names = sorted(pieces)
    parent = {n: n for n in names}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        parent[find(a)] = find(b)

    seqs = {n: soprano_intervals(pieces[n]['soprano']) for n in names}
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            if a.rstrip('ab') == b.rstrip('ab'):
                union(a, b)
                continue
            r = difflib.SequenceMatcher(None, seqs[a], seqs[b], autojunk=False).ratio()
            if r >= threshold:
                union(a, b)
    groups = {}
    for n in names:
        groups.setdefault(find(n), []).append(n)
    return list(groups.values())


def mlp(seed):
    return MLPClassifier(hidden_layer_sizes=(300, 300, 300), early_stopping=True, validation_fraction=0.1,
                         max_iter=200, n_iter_no_change=10, random_state=seed)


def main():
    ap = argparse.ArgumentParser(description='(b\')(c\') を学習して交差検証する')
    ap.add_argument('--slices', required=True)
    ap.add_argument('--ref', required=True, help='BCMCL の Algorithm_D のフォルダ(正解の和音名)')
    ap.add_argument('--out', required=True)
    ap.add_argument('--folds', type=int, default=10)
    ap.add_argument('--group-threshold', type=float, default=0.7, help='ソプラノの音程の列の似ている度合いがこれ以上なら同じ組')
    ap.add_argument('--seed', type=int, default=0)
    ap.add_argument('--only', default='b,c', help='する道(b,c)')
    args = ap.parse_args()

    refs = {p: carried(xml_slices(path)) for p, path in xml_dir(args.ref).items()}
    pieces = {}
    for fn in sorted(os.listdir(args.slices)):
        if fn.endswith('.json'):
            p = piece_name(fn)
            if p not in refs:
                continue  # BCMCL に入っていない曲(間奏つきなど)は使わない
            with open(os.path.join(args.slices, fn)) as f:
                d = json.load(f)
            if len(d['slices']) != len(refs[p]):
                print(f'{p}: 切り口の数が D と合わない({len(d["slices"])} と {len(refs[p])})。使わない', file=sys.stderr)
                continue
            pieces[p] = d
    names = sorted(pieces)
    groups = make_groups(pieces, args.group_threshold)
    gid = {n: gi for gi, g in enumerate(groups) for n in g}
    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, 'groups.json'), 'w') as f:
        json.dump(sorted([sorted(g) for g in groups if len(g) > 1]), f, indent=1)
    print(f'曲 {len(names)}、組 {len(groups)}(2 曲以上の組 {sum(len(g) > 1 for g in groups)})')

    gkf = GroupKFold(n_splits=args.folds)
    idx = np.arange(len(names))
    summary = {'pieces': len(names), 'groups': len(groups), 'folds': args.folds}
    ways = set(args.only.split(','))

    if 'b' in ways:
        t0 = time.time()
        os.makedirs(os.path.join(args.out, 'b_direct'), exist_ok=True)
        for fold, (tr, te) in enumerate(gkf.split(idx, groups=[gid[n] for n in names])):
            X, y = [], []
            for i in tr:
                p = names[i]
                for k in range(12):
                    rows = [feat_direct(sl, k) for sl in pieces[p]['slices']]
                    X.append(windowed(rows))
                    for lab in refs[p]:
                        pl = parse_label(lab[0]) if lab else None
                        y.append(f'{(pl[0] + k) % 12}:{pl[1]}' if pl else 'none')
            X = np.vstack(X)
            clf = mlp(args.seed).fit(X, y)
            for i in te:
                p = names[i]
                Xt = windowed([feat_direct(sl) for sl in pieces[p]['slices']])
                labels = []
                for c in clf.predict(Xt):
                    if c == 'none':
                        labels.append([])
                    else:
                        r, q = c.split(':', 1)
                        labels.append([PC_NAME[int(r)] + q])
                with open(os.path.join(args.out, 'b_direct', p + '.json'), 'w') as f:
                    json.dump({'labels': labels, 'fold': fold}, f)
            print(f"(b') 分割 {fold + 1}/{args.folds} 学習 {len(tr)} 曲・{len(y)} 例", flush=True)
        summary['b_seconds'] = round(time.time() - t0)

    if 'c' in ways:
        t0 = time.time()
        os.makedirs(os.path.join(args.out, 'c_fb'), exist_ok=True)
        exact = total = tp = fp = fn_ = 0
        exact_fig = total_fig = 0
        for fold, (tr, te) in enumerate(gkf.split(idx, groups=[gid[n] for n in names])):
            X = np.vstack([windowed([feat_fb(sl) for sl in pieces[names[i]]['slices']]) for i in tr])
            Y = np.vstack([np.asarray([sl['fb_rel'] for sl in pieces[names[i]]['slices']]) for i in tr])
            # 一度も立たない列があると多ラベルの学習が困るので、その列は 0 と予測する
            used = Y.sum(axis=0) > 0
            clf = mlp(args.seed).fit(X, Y[:, used])
            for i in te:
                p = names[i]
                sls = pieces[p]['slices']
                Xt = windowed([feat_fb(sl) for sl in sls])
                P = np.zeros((len(sls), 12), dtype=int)
                P[:, used] = clf.predict(Xt)
                # 鳴っていない音は数字にしない
                P = P * (np.asarray([sl['rel'] for sl in sls]) > 0)
                G = np.asarray([sl['fb_rel'] for sl in sls])
                exact += int((P == G).all(axis=1).sum())
                total += len(sls)
                figured = G.sum(axis=1) > 0
                exact_fig += int((P[figured] == G[figured]).all(axis=1).sum())
                total_fig += int(figured.sum())
                tp += int(((P == 1) & (G == 1)).sum())
                fp += int(((P == 1) & (G == 0)).sum())
                fn_ += int(((P == 0) & (G == 1)).sum())
                with open(os.path.join(args.out, 'c_fb', p + '.json'), 'w') as f:
                    json.dump({'fb_rel': P.tolist(), 'fold': fold}, f)
            print(f"(c') 分割 {fold + 1}/{args.folds} 学習 {len(tr)} 曲・{len(X)} 切り口", flush=True)
        prec = tp / max(tp + fp, 1)
        rec = tp / max(tp + fn_, 1)
        summary.update({
            'c_seconds': round(time.time() - t0),
            'fb_slice_exact': exact / max(total, 1), 'fb_slices': total,
            'fb_figured_slice_exact': exact_fig / max(total_fig, 1), 'fb_figured_slices': total_fig,
            'fb_precision': prec, 'fb_recall': rec, 'fb_f1': 2 * prec * rec / max(prec + rec, 1e-9),
        })
    with open(os.path.join(args.out, 'summary.json'), 'w') as f:
        json.dump(summary, f, indent=1, ensure_ascii=False)
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
