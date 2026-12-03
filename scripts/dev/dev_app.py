#!/usr/bin/env python3
"""開発管理アプリを起動する(docs/ の文書と CLAUDE.md を読んで、全体・次の作業の候補・タスク・手法と評価・
食い違いの検査・文書を並べる。書くのは次の作業の候補への印と質問(docs/development/triage.json)だけ)

使い方: python3 scripts/dev/dev_app.py [--port 8769] [--host 127.0.0.1] [--root リポジトリ] [--no-open] [--browser 名前]
        起動するとブラウザで http://127.0.0.1:8769/ を開く(--no-open で開かない)
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'src'))
from dev_dashboard import server  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument('--port', type=int, default=8769)
ap.add_argument('--host', default='127.0.0.1')
ap.add_argument('--root', help='文書を読むリポジトリ(既定: このスクリプトのあるリポジトリ)')
ap.add_argument('--no-open', action='store_true', help='ブラウザを自動で開かない')
ap.add_argument('--browser', help='開くブラウザの名前(webbrowser が知っているもの。例: safari, chrome)')
a = ap.parse_args()
if a.root and not os.path.isfile(os.path.join(a.root, 'docs', 'development', 'plan.md')):
    ap.error(f'--root に docs/development/plan.md がありません: {a.root}')
server.serve(a.port, a.host, not a.no_open, a.browser, root=a.root)
