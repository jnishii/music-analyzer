#!/usr/bin/env python3
"""楽譜(MusicXML)の調・和声・終止・句を、人が直せる TSV に書き出す。専門家の注釈があればそれから、なければ自動分析で

使い方: python3 scripts/score/analyze_harmony.py [楽譜.xml ...] [--data PEDBのフォルダ] [--out output/score_analysis] [--overwrite]
       [--expert 専門家の注釈の置き場所] [--auto-only]
  楽譜を指定しなければ、PEDB のすべての楽譜(演奏フォルダの *.xml)を分析する
出力: <out>/<楽譜のファイル名(拡張子なし)>.harmony.tsv(形式はファイルの頭の説明を参照)
  すでにあるファイルは、自動の出力のまま(auto-sha1 の印が合う)なら書き直す。人が直したファイルは書き直さない
  (--overwrite を付けると書き直し、元を .bak に残す)
  専門家の注釈(score_analysis/expert.py の CATALOG の曲。既定の置き場所は環境変数 HARMONY_EXPERT_DIR か <リポジトリ>/expert)
  がある楽譜は、注釈から作る(TSV の頭に「# expert: 注釈のファイル」)。注釈から作ったファイルは、--auto-only でも
  --overwrite を付けなければ自動分析で上書きしない
  note_table(scripts/performance/make_note_tables.py)は、このファイルがあれば自動分析より優先して使う
"""
import argparse
import glob
import hashlib
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'src'))
from music_io import files, pedb  # noqa: E402
from score_analysis import expert, harmony  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument('xml', nargs='*', help='楽譜(MusicXML / .mxl)。省略すると PEDB のすべての楽譜')
ap.add_argument('--data', help='PEDBのフォルダ(既定: 環境変数 PEDB_DIR か リポジトリ直下の data)')
ap.add_argument('--out', default=harmony.DEFAULT_DIR, help='出力フォルダ(既定: output/score_analysis)')
ap.add_argument('--overwrite', action='store_true', help='人が直したファイルも書き直す(元は .bak に残す)')
ap.add_argument('--expert', help='専門家の注釈の置き場所(既定: 環境変数 HARMONY_EXPERT_DIR か <リポジトリ>/expert)')
ap.add_argument('--auto-only', action='store_true', help='専門家の注釈を使わず、自動分析だけを書く')
a = ap.parse_args()

paths = a.xml or sorted(glob.glob(os.path.join(pedb.data_dir(a.data), '*-p[0-9]', '*.xml')))
done = {}   # 出力のパス -> (楽譜, 内容のハッシュ)
counts = dict(written=0, same=0, edited=0, expert=0)


def best(x):
    """専門家の注釈があればそれから、なければ自動分析"""
    return (None if a.auto_only else expert.harmony_for(x, a.expert)) or harmony.analyze(x)


for x in paths:
    out = harmony.default_path(x, a.out)
    digest = hashlib.sha1(open(x, 'rb').read()).hexdigest()
    if out in done:
        if done[out][1] != digest and harmony.to_text(best(x)) != harmony.to_text(best(done[out][0])):
            print(f'注意: 同じ名前で内容の違う楽譜があります。{os.path.basename(out)} は {done[out][0]} の分析です({x} は使っていません)')
        continue
    done[out] = (x, digest)
    h = best(x)
    counts['expert'] += h.source == 'expert'
    if os.path.exists(out) and not harmony.is_edited(out) and open(out, encoding='utf-8').read() == harmony.to_text(h):
        counts['same'] += 1
        continue
    try:
        harmony.write(h, out, overwrite=a.overwrite)
        counts['written'] += 1
    except files.FileExists as e:
        print(e.message)
        counts['edited'] += 1
print(f"{len(done)} 曲(うち専門家の注釈から {counts['expert']}): 書いた {counts['written']}、変わらない {counts['same']}、"
      f"人が直した・注釈から作ったので書かなかった {counts['edited']} -> {a.out}")
