#!/usr/bin/env python3
"""元の楽譜と、演奏から書き起こした楽譜を並べて表示し、違う所を示す GUI を起動する

使い方: python3 scripts/performance/score_viewer.py [--port 8766] [--data PEDBのフォルダ] [--annotator output/annotator]
                [--host 127.0.0.1] [--no-open] [--browser 名前]
        起動するとブラウザで http://127.0.0.1:8766/ を開く(--no-open で開かない)
        採譜の GUI(scripts/transcribe/annotator.py)で保存した MIDI も「演奏」として選べる
依存: music21, verovio
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'src'))
from performance_analysis.viewer import server  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument('--port', type=int, default=8766)
ap.add_argument('--data')
ap.add_argument('--annotator', default='output/annotator', help='採譜の GUI のプロジェクトの場所')
ap.add_argument('--trans', default='output/transcription')
ap.add_argument('--host', default='127.0.0.1')
ap.add_argument('--no-open', action='store_true', help='ブラウザを自動で開かない')
ap.add_argument('--browser', help='開くブラウザの名前(webbrowser が知っているもの。例: safari, chrome)')
a = ap.parse_args()
server.serve(a.port, a.data, a.annotator, a.trans, a.host, not a.no_open, a.browser)
