"""(b') を BCMCL の全曲で学習し、重みを numpy の .npz に書き出す(T53 の手順 3)

**学習の環境で動かす**(/Users/jun/git/8-Claude/music-analysis/harmonic_analysis-env-ml)。設定は train_models.py と同じ
(入力 117 次元、12 の調に移して増やす、隠れ層 300 × 3・Adam・検証 10% で早めに止める、乱数の種 0)。交差検証はしない(全曲)。
score_analysis/chord_dnn.py が scikit-learn なしで読む。確かめのため、入力の見本と scikit-learn の predict・predict_proba も入れる
(tests/test_chord_dnn.py が同じ結果になるかを見る)。

--unit で、切り口(既定)ではなく拍・半小節・小節にまとめた入力と単位の正解で学習したモデル(eval_units.py の (iii))も書ける。

出力(既定はリポジトリ直下の models/ha_direct_bcmcl.npz。git の管理外):
    n_layers, W0.., b0..(MLPClassifier の coefs_ と intercepts_)、classes、meta(JSON の文字列: 出典・ライセンス・設定・版)、
    check_X・check_pred・check_proba(見本)

使い方:
    <環境>/bin/python scripts/score/harmonic_analysis/export_model.py --slices <slices.py の出力> --ref <BCMCL>/Algorithm_D [--out models/ha_direct_bcmcl.npz]
"""

import argparse
import datetime
import json
import os
import sys
import time

import numpy as np
import sklearn

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bcmcl_units as bu  # noqa: E402
from bcmcl_units import chord_dnn  # noqa: E402
from eval_units import train_xy  # noqa: E402
from train_models import mlp  # noqa: E402

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))


def main():
    ap = argparse.ArgumentParser(description="(b') を BCMCL の全曲で学習して .npz に書く")
    ap.add_argument('--slices', required=True)
    ap.add_argument('--ref', required=True, help='BCMCL の Algorithm_D のフォルダ')
    ap.add_argument('--out', default=None, help='既定: models/ha_direct_bcmcl.npz(--unit が slice 以外なら ha_direct_bcmcl_<単位>.npz)')
    ap.add_argument('--unit', default='slice', choices=['slice', 'beat', 'half', 'measure'])
    ap.add_argument('--seed', type=int, default=0)
    args = ap.parse_args()
    out = args.out or os.path.join(REPO, 'models', 'ha_direct_bcmcl.npz' if args.unit == 'slice'
                                   else f'ha_direct_bcmcl_{args.unit}.npz')

    pieces = bu.load(args.slices, args.ref)
    names = sorted(pieces)
    t0 = time.time()
    X, y = train_xy(pieces, names, args.unit)
    clf = mlp(args.seed).fit(X, y)
    secs = round(time.time() - t0)
    # 見本: 各曲の最初の 20 切り口(移さない形)と、ばらばらの 0/1 の入力 200
    rng = np.random.default_rng(0)
    samp = [chord_dnn.windowed([chord_dnn.feature(sl) for sl in pieces[p]['slices']])[:20] for p in names]
    samp.append(rng.integers(0, 2, size=(200, X.shape[1])).astype(np.float32))
    cx = np.vstack(samp).astype(np.float32)
    meta = dict(
        method="(b') ISMIR 2019 の Model 3(direct harmonic analysis)の作り直し。入力 PC12 + 新しい音 12 + 低音 12 + 拍 3、前後 1 つ(117 次元)",
        unit=args.unit,
        data='BCMCL v1.0 の Algorithm D の和音名(123 曲、2 つあれば 1 つ目)を正解に、BCFB の楽譜の切り口(slices.py)を入力に、全曲で学習',
        source='Ju, Margot, McKay, Fujinaga (2020) DLfM; BCMCL https://github.com/juyaolongpaul/BCMCL (fe99000)、'
               'Bach_chorale_FB (BCFB) https://github.com/juyaolongpaul/Bach_chorale_FB (2b0684a)',
        license='学習データ(BCMCL・BCFB)は CC BY 4.0。重みはリポジトリに入れない(models/ は git の管理外)',
        settings=dict(hidden=[300, 300, 300], activation='relu', solver='adam', early_stopping=True, validation_fraction=0.1,
                      max_iter=200, n_iter_no_change=10, random_state=args.seed, transpose=12),
        examples=len(y), n_iter=int(clf.n_iter_), seconds=secs, sklearn=sklearn.__version__, numpy=np.__version__,
        created=datetime.date.today().isoformat(), script='scripts/score/harmonic_analysis/export_model.py',
    )
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    arrs = {f'W{i}': w for i, w in enumerate(clf.coefs_)}
    arrs.update({f'b{i}': b for i, b in enumerate(clf.intercepts_)})
    np.savez_compressed(out, n_layers=np.int64(len(clf.coefs_)), classes=np.array([str(c) for c in clf.classes_]),
                        meta=np.array(json.dumps(meta, ensure_ascii=False)), check_X=cx,
                        check_pred=np.array([str(c) for c in clf.predict(cx)]), check_proba=clf.predict_proba(cx), **arrs)
    print(f'{out}: 学習 {len(y)} 例・{clf.n_iter_} 回・{secs} 秒、クラス {len(clf.classes_)}')


if __name__ == '__main__':
    main()
