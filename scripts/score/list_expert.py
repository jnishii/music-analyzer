#!/usr/bin/env python3
"""PEDB の楽譜のうち、専門家の和声の注釈(score_analysis/expert.py の CATALOG)がある曲の一覧と、対応付けの確かめ

使い方: python3 scripts/score/list_expert.py [--data PEDBのフォルダ] [--expert 注釈の置き場所]
  注釈の置き場所の既定は、環境変数 HARMONY_EXPERT_DIR か <リポジトリ>/expert(<置き場所>/dcml/<リポジトリ>/harmonies/*.tsv)
出力(楽譜ごと): 曲名、注釈のファイル(ないときは「注釈のファイルがない」)、楽譜の小節数、注釈の和音・句の頭・終止の数、
  和音の音の割合(楽譜の音の長さのうち、その位置の注釈の和音の音の割合。小節の対応がずれると大きく下がる。
  比べるために、同じ楽譜の自動分析での割合も出す)
注釈を TSV にするのは scripts/score/analyze_harmony.py(注釈のある楽譜は注釈から作る)
"""
import argparse
import glob
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'src'))
from music_io import musicxml, pedb  # noqa: E402
from score_analysis import expert, harmony  # noqa: E402

# 和音の型 -> 根音からの音程(harmony.CHORD_TYPES に、注釈にだけある型を足したもの)
TONES = dict(harmony.CHORD_TYPES, **{'+': (0, 4, 8), 'Ger': (0, 4, 7, 10), 'It': (0, 4, 10), 'Fr': (0, 4, 6, 10)})


def chord_tone_ratio(h, tpqn, notes):
    """楽譜の音の長さのうち、その音の始まりの位置の和音の音である割合(和音のない区間の音は数えない)"""
    tot = hit = 0
    for n in notes:
        if n['kind'] != 'chord' or n['pitch'] is None:
            continue
        s = h.at(n['stime'] / tpqn)
        if not s or not s.get('chord'):
            continue
        r, q = s['chord']
        d = max(n['dur_ticks'], 1)
        tot += d
        # 増六の和音の根音は DCML の決め方(低音の上の増六度の音)なので、根音からの音程ではなく音の集合で見る
        pcs = {(r + i) % 12 for i in TONES.get(q, ())} if q not in ('Ger', 'It', 'Fr') else None
        hit += d * (pcs is None or n['pitch'] % 12 in pcs)
    return hit / tot if tot else float('nan')


ap = argparse.ArgumentParser()
ap.add_argument('--data', help='PEDBのフォルダ(既定: 環境変数 PEDB_DIR か リポジトリ直下の data)')
ap.add_argument('--expert', help='専門家の注釈の置き場所(既定: 環境変数 HARMONY_EXPERT_DIR か <リポジトリ>/expert)')
a = ap.parse_args()
root = pedb.data_dir(a.data)
print(f'注釈の置き場所: {expert.expert_dir(a.expert)}')
seen = set()
pieces = set()
for x in sorted(glob.glob(os.path.join(root, '*-p[0-9]', '*.xml'))):
    piece = expert.piece_of(x)
    if piece is None:
        continue
    pieces.add(piece)
    info = expert.find(x, a.expert)
    rel = os.path.relpath(x, root)
    if info is None:
        print(f'{piece:13s} {rel}: 注釈のファイルがない({expert.CATALOG[piece]["repo"]}/{expert.CATALOG[piece]["file"]})')
        continue
    digest = (os.path.basename(x), os.path.getsize(x))
    if digest in seen:
        continue
    seen.add(digest)
    tpqn, notes, _, measures = musicxml.read(x)
    h = expert.harmony_for(x, a.expert)
    bm = expert.barmap_for(info, measures) or int
    dcml_bars = {bm(int(m['number'])) for m in measures}
    auto = harmony.analyze(x)
    print(f"{piece:13s} {rel}: {info['rel']}  {len(measures)} 小節(注釈の小節 {min(dcml_bars)}〜{max(dcml_bars)})  "
          f"和音 {len(h.segs)}  句の頭 {len(h.phrases or [])}  終止 {len(h.cadences())}  "
          f"和音の音の割合 {chord_tone_ratio(h, tpqn, notes.values()):.1%}(自動分析 {chord_tone_ratio(auto, tpqn, notes.values()):.1%})")
print(f'注釈のある曲: {len(pieces)}(CATALOG {len(expert.CATALOG)})')
