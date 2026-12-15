"""BCMCL v1.0(バッハのコラールの和音名のデータ集、CC BY 4.0)の場所

場所の決め方: 引数 > 環境変数 BCMCL_DIR > リポジトリ直下のリンク BCMCL/(あれば) >
確かめた版(PINNED)を GitHub から初回だけ落としたキャッシュ(既定 ~/.cache/bcmcl、環境変数 BCMCL_CACHE)。
データはリポジトリに入れない。
"""
import os

from music_io.github_fetch import cache_root, fetch_pinned

PINNED = ('juyaolongpaul/BCMCL', 'fe990001b8847722ba05553892e14442298e473f')
LINK = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'BCMCL')


def cached_dir():
    return cache_root('BCMCL_CACHE', 'bcmcl') / f'BCMCL-{PINNED[1][:7]}'


def data_dir(arg=None, fetch=True):
    """BCMCL の場所を返す。fetch が真なら、どこにもないときに確かめた版を落とす"""
    p = arg or os.environ.get('BCMCL_DIR')
    if p:
        return os.path.expanduser(p)
    if os.path.isdir(LINK):
        return os.path.abspath(LINK)
    if not fetch:
        return str(cached_dir())
    return str(fetch_pinned(cached_dir(), {'.': PINNED}))
