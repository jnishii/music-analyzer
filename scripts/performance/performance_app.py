#!/usr/bin/env python3
"""演奏の分析アプリを起動する(楽譜の情報が演奏表現にどう反映されているかを見る。演奏のデータは直さない)

  横に伸びるタイムラインに、1段の楽譜・和声と句の帯・MIDI ロール(楽譜に従って予測した発音と実際の発音のずれ)・
  グラフ(局所テンポ・ずれと強さの点・音の間の伸び縮み・IDyOM の IC)を並べる。演奏の合成音と録音を再生できる
  「重ね描き」タブ: 同じ曲の演奏を楽譜の拍を横軸に重ねる。「分析」タブ: 位置の区分ごとの箱ひげと IDyOM との関係(T43。音符ごとの表 --tables を読む)

使い方: python3 scripts/performance/performance_app.py [--port 8768] [--data PEDBのフォルダ] [--projects output/annotator]
                [--analysis output/score_analysis] [--idyom <analysis>/idyom]
                [--tables output/note_tables/notes] [--perf-idyom output/performance_analysis/idyom] [--host 127.0.0.1] [--no-open] [--browser 名前]
        起動するとブラウザで http://127.0.0.1:8768/ を開く(--no-open で開かない)
演奏: PEDB の演奏(人手の対応付け match か、同時記録 MIDI)、採譜 GUI のプロジェクトで保存した MIDI、MIDI と楽譜のパス
楽曲分析: --analysis の <楽譜のファイル名>.harmony.tsv(scripts/score/analyze_harmony.py などで作る)。なければ帯を出さない
IDyOM: --idyom の <組>/<楽譜のファイル名>.<流れ>.tsv(scripts/score/idyom_analyze.py)。あれば IDyOM の IC の帯を出せる。なければ出さない
依存: verovio(1段の楽譜)
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'src'))
from performance_analysis.app import server  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument('--port', type=int, default=8768)
ap.add_argument('--host', default='127.0.0.1')
ap.add_argument('--data', help='PEDB のフォルダ(既定: 環境変数 PEDB_DIR か リポジトリ直下の data)')
ap.add_argument('--projects', default='output/annotator', help='採譜 GUI のプロジェクトの場所')
ap.add_argument('--analysis', help='楽曲分析の TSV の置き場所(既定: output/score_analysis)')
ap.add_argument('--idyom', help='IDyOM の結果の置き場所(既定: <analysis>/idyom)')
ap.add_argument('--tables', default='output/note_tables/notes', help='音符ごとの表の CSV の置き場所(重ね描き・分析の画面。make_note_tables.py の出力)')
ap.add_argument('--perf-idyom', default='output/performance_analysis/idyom',
                help='T52 の演奏の IDyOM の結果の置き場所(演奏のリズムの IC・回帰の結果 regress.json)')
ap.add_argument('--no-open', action='store_true', help='ブラウザを自動で開かない')
ap.add_argument('--browser', help='開くブラウザの名前(webbrowser が知っているもの。例: safari, chrome)')
a = ap.parse_args()
server.serve(a.port, a.data, a.projects, a.analysis, a.host, not a.no_open, a.browser, a.idyom, a.tables, a.perf_idyom)
