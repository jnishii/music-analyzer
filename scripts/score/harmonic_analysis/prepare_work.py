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
import tarfile
import tempfile
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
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
FETCHED = '.fetched'  # 落として展開し終えた印(中身は版)


def default_cache():
    env = os.environ.get('HARMONIC_ANALYSIS_CACHE')
    return Path(env) if env else Path.home() / '.cache' / 'harmonic_analysis'


def extract(url, dest):
    """GitHub の tar.gz を落とし、最上位のフォルダ(<名前>-<版>/)を外して dest に展開する"""
    print(f'落とす: {url}', file=sys.stderr)
    with tempfile.TemporaryFile() as tmp:
        with urllib.request.urlopen(url) as r:
            shutil.copyfileobj(r, tmp)
        tmp.seek(0)
        with tarfile.open(fileobj=tmp, mode='r:gz') as tf:
            members = []
            for m in tf.getmembers():
                parts = Path(m.name).parts
                if len(parts) < 2:
                    continue
                m.name = str(Path(*parts[1:]))
                members.append(m)
            kw = {'filter': 'data'} if hasattr(tarfile, 'data_filter') else {}
            tf.extractall(dest, members=members, **kw)


def fetch(cache):
    """確かめた版をキャッシュに用意して、その場所を返す(あれば落とさない)"""
    ver = PINNED['.'][1][:7]
    src = cache / f'harmonic_analysis-{ver}'
    if (src / FETCHED).exists():
        return src
    if src.exists():
        shutil.rmtree(src)  # 途中で止まった残り
    src.mkdir(parents=True)
    for sub, (repo, sha) in PINNED.items():
        dest = src / sub
        dest.mkdir(parents=True, exist_ok=True)
        extract(f'https://codeload.github.com/{repo}/tar.gz/{sha}', dest)
    (src / FETCHED).write_text(' '.join(f'{sub}={sha}' for sub, (_, sha) in PINNED.items()) + '\n')
    return src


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
    src = fetch(default_cache().resolve()) if args.fetch else (args.src or default_src()).resolve()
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
