#!/usr/bin/env python3
"""採譜の確認・修正用の GUI を起動する

  録音(WAV)を読み込む -> 採譜モデルで MIDI を作る -> 録音と MIDI を再生して確かめる ->
  ピアノロールで間違いを直す -> 直した音を録音に合わせて再調整する -> MIDI に保存

使い方: python3 scripts/transcribe/annotator.py [--port 8765] [--projects output/annotator] [--host 127.0.0.1]
                [--dir ファイル選択の起点] [--viewer-url URL] [--no-open] [--browser 名前]
        起動するとブラウザで http://127.0.0.1:8765/ を開く(--no-open で開かない)。
        プロジェクトは --projects の下に保存される
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'src'))
from piano_transcribe.annotator import server  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument('--port', type=int, default=8765)
ap.add_argument('--host', default='127.0.0.1')
ap.add_argument('--projects', default='output/annotator')
ap.add_argument('--dir', default=os.getcwd(), help='ファイル選択の起点(既定は起動したフォルダ)')
ap.add_argument('--viewer-url', default='http://127.0.0.1:8766/', help='「楽譜と比べる」で開く score_viewer の URL')
ap.add_argument('--no-open', action='store_true', help='ブラウザを自動で開かない')
ap.add_argument('--browser', help='開くブラウザの名前(webbrowser が知っているもの。例: safari, chrome)')
a = ap.parse_args()
if not os.path.isdir(a.dir):
    ap.error(f'--dir のフォルダがありません: {a.dir}')
server.serve(a.port, a.projects, a.host, a.dir, not a.no_open, a.browser, a.viewer_url)
