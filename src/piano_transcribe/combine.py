"""Transkun の音符を基本にし、Kong のフレームごとの出力を「録音の手がかり」として併用するための換算

Transkun(transkun.py)は音符とペダルだけを返す。人が足した音の詰め直し・見落としの候補・提案の根拠には、
Kong(kong.py)のフレームごとの出力を使う。2つのモデルは発音時刻に数 ms の一定のずれがあり、ベロシティの尺度も
録音ごとに違うので、両方が検出した音から換算を求め、refine.py の結果を Transkun の時刻と尺度にそろえる。
"""
import numpy as np

from . import evaluate as ev

MIN_PAIRS = 20  # 両方が検出した音がこれより少なければ、ベロシティは換算しない


def fit(base, kong):
    """Kong -> 基本の音符 の換算。refine.py がフレームごとの出力と一緒に受け取る形の辞書で返す
    time_shift: Kong の時刻 − 基本の時刻(秒)、vel_scale: [傾き, 切片]"""
    base, kong = np.asarray(base, float).reshape(-1, 4), np.asarray(kong, float).reshape(-1, 4)
    shift = ev.constant_offset(kong, base)
    pairs = ev.match_notes(kong - [shift, shift, 0, 0], base)
    scale = [1.0, 0.0]
    if len(pairs) >= MIN_PAIRS:
        i, j = np.array(pairs).T
        if np.std(kong[i, 3]) > 0:
            # 最小二乗だと弱い音ほど強めに出る(平均への回帰)ので、平均と標準偏差を合わせる
            g = np.std(base[j, 3]) / np.std(kong[i, 3])
            scale = [g, np.mean(base[j, 3]) - g * np.mean(kong[i, 3])]
    return dict(time_shift=np.float64(shift), vel_scale=np.array(scale))


def to_base(notes, conv):
    """Kong の音符を、基本の音符の時刻とベロシティの尺度に直す"""
    n = np.asarray(notes, float).reshape(-1, 4).copy()
    n[:, :2] -= conv['time_shift']
    a, b = conv['vel_scale']
    n[:, 3] = np.clip(a * n[:, 3] + b, 1, 127)
    return n


def supported(base, kong_in_base):
    """基本の各音を Kong も検出したか(同じ音高で発音 ±50ms、1対1)。kong_in_base は to_base の結果"""
    ok = np.zeros(len(base), bool)
    ok[[j for _, j in ev.match_notes(kong_in_base, base)]] = True
    return ok
