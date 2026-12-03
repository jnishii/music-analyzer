"""局所テンポの推定(拍位置ごとの出来事の時刻 -> 滑らかなテンポ曲線)

note_table は、拍位置(四分音符単位)ごとの出来事の時刻(秒)に滑らかな曲線を当て、その傾きを局所テンポ、
曲線からのずれをタイミングのずれとする。「ゆっくりした変化はテンポ、速い変化はタイミングのずれ」の分け方は
窓の幅(half: 前後何拍で平均するか)で決まる。比べた方法と選んだ理由は docs/performance/local_tempo_evaluation.md。

方法
  fixed     前後 half 拍の三重立方重みの局所線形回帰(2026-12 までの方法)
  adaptive  fixed を基本に、次の2つを足したもの(既定)
            1. 区切り: 最後の出来事と、フェルマータの次の出来事の前で曲線を切る。曲線を当てるのは区間の中だけで、
               3点に満たない区間(最後の出来事)は直前の出来事のテンポを延ばして予測する。
               曲の終わりの遅れやフェルマータの間(ま)が、前の音たちに「早い」というずれとして広がるのを防ぐ
            2. 窓を場所ごとに狭める: 局所線形回帰の偏りは およそ 0.072 * |曲線の2階微分| * half^2。
               これが演奏のずれのふつうの大きさ(fixed の残差の絶対値の中央値 x BIAS_REL)を超える場所だけ、
               超えない幅まで窓を狭める(下限 half/4)。テンポが急に変わる場所(曲末のリタルダンドなど)だけ細かく追う
"""
import numpy as np

METHODS = ('adaptive', 'fixed')
K_BIAS = 0.072    # 三重立方の局所線形の偏り = 1/2 * mu2 * f'' * h^2(mu2 = 0.144)
BIAS_REL = 2.0    # 許す偏り = fixed の残差の絶対値の中央値の何倍か(DEV_PIECES で決めた)


def local_poly(x, y, x0, half, deg=1):
    """x0 を中心とした deg 次の三重立方重み付き回帰の係数 (値, 傾き, 2次の係数, ...)。x は昇順。
    窓(±half)に deg+2 点ないときは窓を 1.5 倍ずつ広げる"""
    h = half
    while True:
        lo, hi = np.searchsorted(x, x0 - h, 'right'), np.searchsorted(x, x0 + h, 'left')
        if hi - lo >= deg + 2 or h >= 1e4:
            break
        h *= 1.5
    xs, ys = x[lo:hi] - x0, y[lo:hi]
    w = np.clip(1 - (np.abs(xs) / h) ** 3, 0, None) ** 3
    X = np.vander(xs, deg + 1, increasing=True)
    return np.linalg.lstsq(X.T @ (w[:, None] * X), X.T @ (w * ys), rcond=None)[0]


def local_fit(x, y, x0, half):
    """x0 の周り ±half の範囲で三重立方重み付きの局所線形回帰。(予測値, 傾き) を返す"""
    c = local_poly(x, y, x0, half, 1)
    return c[0], c[1]


def _smooth(x, v, span):
    """±span の三重立方重みの移動平均(x は昇順)"""
    out = np.empty(len(x))
    for i, x0 in enumerate(x):
        lo, hi = np.searchsorted(x, x0 - span, 'right'), np.searchsorted(x, x0 + span, 'left')
        w = np.clip(1 - (np.abs(x[lo:hi] - x0) / span) ** 3, 0, None) ** 3
        out[i] = (w * v[lo:hi]).sum() / w.sum()
    return out


def segments(beats, fermatas=(), end=True):
    """区切りの番号(その出来事の前で切る)。最後の出来事(end)と、フェルマータの拍位置の次の出来事"""
    n = len(beats)
    cuts = set()
    if end and n >= 5:
        cuts.add(n - 1)
    for f in fermatas:
        k = int(np.searchsorted(beats, f, 'right'))
        if 3 <= k <= n - 1:
            cuts.add(k)
    return sorted(cuts)


def fit_tempo(beats, times, half=4.0, method='adaptive', fermatas=(), bias_rel=BIAS_REL, cut_end=True, loo=False):
    """beats: 出来事の拍位置(四分音符単位、昇順)、times: その時刻(秒)、fermatas: フェルマータのある拍位置。
    戻り値: (曲線の値 = 予測した時刻, 傾き = 1拍の秒, 使った窓の半幅)。いずれも出来事ごとの配列。
    bias_rel=None なら窓を狭めない、cut_end=False なら最後の出来事の前で切らない(評価で効き目を分けて見るため)。
    loo=True のときは、各出来事を抜いて残りから予測した時刻も返す(評価用。窓の幅と区切りは全体で決めたまま)"""
    if method not in METHODS:
        raise ValueError(f'テンポの推定法が不明: {method}(選べるのは {", ".join(METHODS)})')
    x, y = np.asarray(beats, float), np.asarray(times, float)
    n = len(x)
    hs, cuts = np.full(n, float(half)), []
    if method == 'adaptive' and n >= 4:
        cuts = segments(x, fermatas, cut_end)
        if bias_rel is not None:
            b0 = bias_rel * np.median(np.abs(y - _fit(x, y, hs, [])[0]))
            for a, b in _bounds(cuts, n):
                if b - a < 4:
                    continue
                xs, ys = x[a:b], y[a:b]
                # 曲線の2階微分の下見(局所2次、同じ窓)。前後 half/2 拍で平らにならす
                f2 = np.array([abs(2 * local_poly(xs, ys, v, half, 2)[2]) for v in xs])
                f2 = _smooth(xs, f2, half / 2)
                hs[a:b] = np.clip(np.sqrt(b0 / (K_BIAS * np.maximum(f2, 1e-12))), half / 4, half)
    pred, slope = _fit(x, y, hs, cuts)
    if not loo:
        return pred, slope, hs
    return pred, slope, hs, _fit(x, y, hs, cuts, leave_out=True)[0]


def _bounds(cuts, n):
    b = [0] + list(cuts) + [n]
    return list(zip(b[:-1], b[1:]))


def _fit(x, y, hs, cuts, leave_out=False):
    """区間ごとに局所線形回帰(窓の半幅は出来事ごとの hs)。leave_out=True なら各出来事を自分抜きで予測する。
    4点に満たない区間(最後の出来事など)は、直前(なければ直後)の出来事のテンポを延ばす"""
    n = len(x)
    pred, slope = np.full(n, np.nan), np.full(n, np.nan)
    for a, b in _bounds(cuts, n):
        if b - a < 4 and (cuts or n >= 4):
            continue
        xs, ys = x[a:b], y[a:b]
        for i in range(a, b):
            if leave_out:
                m = np.arange(a, b) != i
                c = local_poly(xs[m], ys[m], x[i], hs[i], 1)
            else:
                c = local_poly(xs, ys, x[i], hs[i], 1)
            pred[i], slope[i] = c[0], c[1]
    done = np.where(~np.isnan(pred))[0]
    for i in np.where(np.isnan(pred))[0]:
        if not len(done):
            break
        before = done[done < i]
        j = before[-1] if len(before) else done[done > i][0]
        pred[i] = pred[j] + slope[j] * (x[i] - x[j])
        slope[i] = slope[j]
    return pred, slope
