"""harmonic_analysis(T53)を動かすための作業用のコピーを作る

harmonic_analysis(https://github.com/juyaolongpaul/harmonic_analysis、GPL-3)のスクリプトは作業のフォルダからの相対パスに
書き(suspension.txt、Bach_chorale_FB/FB_source/translated_midi/、musicXML_master/BCMCL/ など)、入力のフォルダにも
中間のファイル(*_lyric.xml など)を書く。元の clone を書き換えないように、必要な物だけを作業のフォルダに写す。
GPL のコードはこのリポジトリには入れない(写す先はリポジトリの外。既定は使う人が --work で指す)。

--fetch では clone を使わず、確かめた版(PINNED)の tar.gz を GitHub から落とす。落とすのは初回だけで、
キャッシュ(既定 ~/.cache/harmonic_analysis、環境変数 HARMONIC_ANALYSIS_CACHE)に展開して次からはそれを使う。

標準ライブラリだけで動く(リポジトリの .venv でも、専用の環境でもよい)。

使い方:
    python scripts/score/harmonic_analysis/prepare_work.py --work <作業のフォルダ> [--src <clone> | --fetch] [--force]
"""

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / 'src'))
from music_io.github_fetch import FETCHED, cache_root, fetch_pinned  # noqa: E402  (標準ライブラリだけ)
# 写さないもの(大きい・使わない)。genos-corpus は学習用の別の曲集
IGNORE = shutil.ignore_patterns('.git', 'genos-corpus', 'Github_Page', '_includes', '_layouts',
                                '__pycache__', '*.pyc', '*.mscx', 'translated_kern', 'translated_mei',
                                'FB_encoding_and_translation_experiment', '.fetched')


def default_src():
    env = os.environ.get('HARMONIC_ANALYSIS_DIR')
    if env:
        return Path(env)
    return REPO / 'harmonic_analysis'


# 確かめた版(docs/score_analysis/harmonic_analysis.md)。clone なら違えば警告だけ出して続ける。--fetch はこの版を落とす
PINNED = {'.': ('juyaolongpaul/harmonic_analysis', '372ee8a1f32078fab0ffa9ff2cd27800e9b6b0d8'),
          'Bach_chorale_FB': ('juyaolongpaul/Bach_chorale_FB', '2b0684a4ffe78009bd2676aeaa8bcfdd52e68f68')}
def fetch():
    """確かめた版をキャッシュ(HARMONIC_ANALYSIS_CACHE、既定 ~/.cache/harmonic_analysis)に用意して、その場所を返す"""
    return fetch_pinned(cache_root('HARMONIC_ANALYSIS_CACHE', 'harmonic_analysis') / f"harmonic_analysis-{PINNED['.'][1][:7]}", PINNED)


def check_commit(src):
    if (src / FETCHED).exists():
        return  # --fetch で落とした確かめた版
    for sub, want in PINNED.items():
        try:
            head = subprocess.run(['git', '-C', str(src / sub), 'rev-parse', 'HEAD'], capture_output=True,
                                  text=True, check=True).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            print(f'注意: {src / sub} の版を確かめられない(git の clone でない)', file=sys.stderr)
            continue
        if head != want[1]:
            print(f'注意: {src / sub} は {head[:7]}。確かめた版は {want[1][:7]}', file=sys.stderr)


def main():
    ap = argparse.ArgumentParser(description='harmonic_analysis の作業用のコピーを作る')
    ap.add_argument('--src', type=Path, default=None, help='harmonic_analysis の clone(既定: 環境変数 HARMONIC_ANALYSIS_DIR か リポジトリ直下の harmonic_analysis)')
    ap.add_argument('--fetch', action='store_true', help='clone の代わりに確かめた版を GitHub から落とす(初回だけ。キャッシュは HARMONIC_ANALYSIS_CACHE、既定 ~/.cache/harmonic_analysis)')
    ap.add_argument('--work', type=Path, required=True, help='作業のフォルダ(リポジトリの外)')
    ap.add_argument('--force', action='store_true', help='作業のフォルダがあれば消して作り直す')
    args = ap.parse_args()

    if args.fetch and args.src:
        sys.exit('--src と --fetch は一緒に使えない')
    src = fetch().resolve() if args.fetch else (args.src or default_src()).resolve()
    work = args.work.resolve()
    if not (src / 'FB2lyrics.py').exists():
        sys.exit(f'harmonic_analysis が見つからない: {src}(clone がなければ --fetch で確かめた版を落とす)')
    if not (src / 'Bach_chorale_FB' / 'FB_source' / 'musicXML_master').is_dir():
        sys.exit('サブモジュール Bach_chorale_FB がない(git submodule update --init)')
    check_commit(src)
    if work == REPO or REPO in work.parents:
        sys.exit('作業のフォルダはリポジトリの外に置く(GPL のコードを混ぜないため)')
    if work.exists():
        if not args.force:
            sys.exit(f'作業のフォルダがすでにある: {work}(作り直すなら --force)')
        shutil.rmtree(work)
    shutil.copytree(src, work, ignore=IGNORE, symlinks=False)
    # 入力のフォルダは .musicxml だけ(元の clone で中間のファイルが作られていても写さない)
    mx = work / 'Bach_chorale_FB' / 'FB_source' / 'musicXML_master'
    for p in mx.iterdir():
        if p.is_dir() or not p.name.endswith('_FB.musicxml'):
            if p.is_dir():
                shutil.rmtree(p)
            else:
                p.unlink()
    n = len(list(mx.glob('*_FB.musicxml')))
    print(f'作業用のコピー: {work}(BCFB の楽譜 {n} 曲)')


if __name__ == '__main__':
    main()
