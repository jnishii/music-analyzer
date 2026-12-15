"""GitHub のリポジトリの決まった版を落とし、キャッシュに展開する(clone の代わり)

落とすのは初回だけで、展開し終えたら印のファイル(FETCHED)を置き、次からはそれを使う。
途中で止まった残り(印のないフォルダ)は消して落とし直す。

標準ライブラリだけを使い、Python 3.8 でも動く(harmonic_analysis の規則の環境から使うため)。
"""
import os
import shutil
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

FETCHED = '.fetched'  # 落として展開し終えた印(中身は版)


def cache_root(env, name):
    """キャッシュの場所: 環境変数 env > ~/.cache/<name>"""
    v = os.environ.get(env)
    return Path(v).expanduser() if v else Path.home() / '.cache' / name


def extract(url, dest):
    """tar.gz を落とし、最上位のフォルダ(GitHub では <名前>-<版>/)を外して dest に展開する"""
    print(f'落とす: {url}', file=sys.stderr)
    with tempfile.TemporaryFile() as tmp:
        with urllib.request.urlopen(url, timeout=120) as r:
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


def github_url(repo, sha):
    return f'https://codeload.github.com/{repo}/tar.gz/{sha}'


def fetch_pinned(dest, parts, url=github_url):
    """parts {下のフォルダ('.' は dest 自身): (owner/repo, 版)} を dest に用意して dest を返す(あれば落とさない)"""
    dest = Path(dest)
    if (dest / FETCHED).exists():
        return dest
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    for sub, (repo, sha) in parts.items():
        d = dest / sub
        d.mkdir(parents=True, exist_ok=True)
        extract(url(repo, sha), d)
    (dest / FETCHED).write_text(' '.join(f'{sub}={sha}' for sub, (_, sha) in parts.items()) + '\n')
    return dest
