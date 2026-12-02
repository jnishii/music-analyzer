"""上書きしないファイルの書き込み(annotator・viewer などで共通に使う)

約束: 元からあるファイルは、確かめずに上書きしない。書き込みは同じフォルダの一時ファイル
(<path>.part)に書いてから os.replace で置き換えるので、途中で失敗しても元のファイルは壊れない
(失敗したら .part は消す)。

使い方
    from music_io import files
    files.write_bytes(path, data)                  # path があれば FileExists。なければ書く
    files.write_bytes(path, data, overwrite=True)  # あっても置き換える(人が「上書き」を選んだときだけ)
    files.write_text(path, text)                   # 文字列(UTF-8)
    files.copy_file(src, dst)                      # 複製
    with files.writing(path) as tmp:               # 書く関数がパスを受け取るとき(midi.write_midi など)
        midi.write_midi(tmp, notes)                # tmp(<path>.part)に書く。抜けると path に置き換わる
    # np.savez は拡張子 .npz を足してしまうので、開いたファイルを渡す:
    #     with files.writing(path) as tmp, open(tmp, 'wb') as f: np.savez_compressed(f, ...)
    files.backup(path)                             # path があれば path.bak に複製(.bak は上書きする)
    files.free_name(path)                          # 空いている名前(名前.mid, 名前-2.mid, 名前-3.mid, ...)

例外 FileExists(FileExistsError の一種): overwrite=False で path がすでにあるとき投げる。属性
    path        すでにあるファイルのパス
    size, mtime 大きさ(バイト)と更新時刻(浮動小数点の秒)
    suggestion  空いている別名(free_name(path))。別名に意味がないときは None
    message     画面に出す文言(既定は「ファイルがすでにあります: <path>」)
    extra       応答に足す項目(dict)
  to_json() が {error, exists: {path, size, mtime}, suggestion, **extra} を返す。サーバーはこれを 409 で返す。
  overwrite の判断は呼ぶ側(画面の選択)がする。この関数たちが勝手に上書きすることはない。
"""
import contextlib
import os
import shutil


class FileExists(FileExistsError):
    """書き出し先にファイルがすでにある(または、読み込んだあとに別の画面で更新された)"""

    def __init__(self, path, message=None, suggestion='', extra=None):
        self.path = os.path.abspath(path)
        st = os.stat(self.path) if os.path.exists(self.path) else None
        self.size = st.st_size if st else None
        self.mtime = st.st_mtime if st else None
        self.suggestion = free_name(self.path) if suggestion == '' else suggestion
        self.message = message or f'ファイルがすでにあります: {self.path}'
        self.extra = dict(extra or {})
        super().__init__(self.message)

    def to_json(self):
        return dict(self.extra, error=self.message,
                    exists=dict(path=self.path, size=self.size, mtime=self.mtime),
                    suggestion=self.suggestion)


def free_name(path):
    """path がなければそのまま、あれば 名前-2.拡張子、名前-3.拡張子、… の空いている最初のもの"""
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    k = 2
    while os.path.exists(f'{base}-{k}{ext}'):
        k += 1
    return f'{base}-{k}{ext}'


@contextlib.contextmanager
def writing(path, overwrite=False):
    """一時ファイル(path + '.part')のパスを渡し、ブロックを抜けたら path に置き換える。
    overwrite=False で path があれば、何も書かずに FileExists。ブロックの中で例外が起きたら .part を消す"""
    if not overwrite and os.path.exists(path):
        raise FileExists(path)
    tmp = path + '.part'
    try:
        yield tmp
        if not overwrite and os.path.exists(path):  # 書いている間にできた
            raise FileExists(path)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def write_bytes(path, data, overwrite=False):
    with writing(path, overwrite) as tmp:
        with open(tmp, 'wb') as f:
            f.write(data)
    return path


def write_text(path, text, overwrite=False, encoding='utf-8'):
    return write_bytes(path, text.encode(encoding), overwrite)


def copy_file(src, dst, overwrite=False):
    with writing(dst, overwrite) as tmp:
        shutil.copyfile(src, tmp)
    return dst


def backup(path):
    """path があれば path + '.bak' に複製する(.bak は上書きしてよい)。複製したら .bak のパスを返す"""
    if not os.path.exists(path):
        return None
    return copy_file(path, path + '.bak', overwrite=True)
