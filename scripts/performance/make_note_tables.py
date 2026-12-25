#!/usr/bin/env python3
"""全演奏について「音符1つを1行とする表」を作る

使い方: python3 scripts/performance/make_note_tables.py [--source match|midi|transkun|kong] [--data PEDBのフォルダ] [--out 出力フォルダ] [--half 4] [--tempo adaptive|fixed] [--jobs N]
  --source match  人手で修正済みの matchファイルの対応付けを使う(既定)
  --source midi   同時記録MIDIを楽譜と自動で対応付ける(performance_analysis/align.py)
  --source transkun|kong  採譜モデルの出力(<trans>/<モデル>/<演奏名>.npz)を楽譜と自動で対応付ける。録音 -> 表 の全自動
  --tempo         局所テンポの推定法。adaptive(既定)は曲末・フェルマータで区切り、テンポが急に変わる所だけ窓を狭める。
                  fixed は 2026-12 までの方法(前後 --half 拍の固定の窓)。比較は docs/performance/local_tempo_evaluation.md
  --jobs          演奏ごとの処理を並べるプロセスの数(既定: CPU の数。1 なら並べない)。出力は並べ方によらず同じ
楽譜分析の列(key, roman, function, cadence, beats_to_cadence, next_cadence)は、output/score_analysis/<楽譜の名前>.harmony.tsv
(scripts/score/analyze_harmony.py が書き、人が直せる)があればそれを、なければ自動分析を使う
出力: <out>/notes/<演奏名>.csv, <out>/all_notes.csv, <out>/summary.csv
      自動の対応付けでは <out>/match/<演奏名>.match.txt も書く(matchファイルと同じ形式。人が確認・修正できる)
"""
import argparse
import concurrent.futures
import csv
import functools
import os
import shutil
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'src'))
from music_io import midi, pedb  # noqa: E402
from performance_analysis import note_table as nt  # noqa: E402


def one(perf, a, root, out):
    """1 演奏の表を <out>/notes/<演奏名>.csv に書き(自動の対応付けなら match も)、要約を返す(並べたプロセスの中で動く)"""
    f = pedb.perf_files(root, perf)
    if a.source == 'match':
        rows, summ = nt.analyze(root, perf, a.half, a.tempo)
    else:
        notes = midi.read_midi_notes(f['mid']) if a.source == 'midi' else np.load(os.path.join(a.trans, a.source, perf + '.npz'))['notes']
        rows, summ, (m, miss) = nt.analyze_midi(perf, f['fmt3x'], notes, a.half, tempo_method=a.tempo, xml_path=f['xml'])
        _, score, _ = pedb.load_fmt3x(f['fmt3x'], grace=True)
        pedb.write_match(os.path.join(out, 'match', perf + '.match.txt'), m, miss, score)
    nt.write_rows(os.path.join(out, 'notes', perf + '.csv'), rows)
    return summ


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--data', help='PEDBのフォルダ(既定: 環境変数 PEDB_DIR か リポジトリ直下の data)')
    ap.add_argument('--source', choices=['match', 'midi', 'transkun', 'kong'], default='match')
    ap.add_argument('--trans', default='output/transcription', help='--source transkun / kong のときの採譜結果の場所')
    ap.add_argument('--out', help='既定: output/note_tables(match 以外は output/note_tables_<source>)')
    ap.add_argument('--half', type=float, default=4.0, help='テンポを平滑化する窓の半幅(四分音符。adaptive では上限)')
    ap.add_argument('--tempo', choices=nt.tempo.METHODS, default='adaptive', help='局所テンポの推定法')
    ap.add_argument('--jobs', type=int, default=os.cpu_count() or 1, help='並べるプロセスの数(既定: CPU の数)')
    a = ap.parse_args()
    out = a.out or ('output/note_tables' if a.source == 'match' else f'output/note_tables_{a.source}')

    root = pedb.data_dir(a.data)
    os.makedirs(os.path.join(out, 'notes'), exist_ok=True)
    if a.source != 'match':
        os.makedirs(os.path.join(out, 'match'), exist_ok=True)
    perfs = pedb.list_performances(root)
    if a.source in ('transkun', 'kong'):
        perfs = [p for p in perfs if os.path.exists(os.path.join(a.trans, a.source, p + '.npz'))]
    job = functools.partial(one, a=a, root=root, out=out)
    if a.jobs <= 1 or len(perfs) <= 1:
        summaries = [job(p) for p in perfs]
    else:
        # 和声の自動分析のキャッシュ(楽譜の中身で引く)はプロセスごと。同じ曲の演奏はなるべく同じプロセスに行くよう、順に塊で渡す
        with concurrent.futures.ProcessPoolExecutor(max_workers=min(a.jobs, len(perfs))) as ex:
            summaries = list(ex.map(job, perfs, chunksize=max(1, len(perfs) // (4 * a.jobs))))   # 結果は演奏の順
    # all_notes.csv は演奏ごとの表を演奏の順につなぐ(見出しは最初の 1 行だけ。並べないときと同じバイト列)
    with open(os.path.join(out, 'all_notes.csv'), 'wb') as fo:
        for i, perf in enumerate(perfs):
            with open(os.path.join(out, 'notes', perf + '.csv'), 'rb') as fi:
                if i:
                    fi.readline()
                shutil.copyfileobj(fi, fo)
    with open(os.path.join(out, 'summary.csv'), 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(summaries[0]))
        w.writeheader()
        for s in summaries:
            w.writerow({k: nt.fmt(v) for k, v in s.items()})
    print(len(summaries), 'performances ->', out)


if __name__ == '__main__':
    main()
