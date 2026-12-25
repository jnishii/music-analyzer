"""人が修正した音を、録音(採譜モデルのフレームごとの出力)に合わせて詰め直す

人は「この音高の音が、だいたいこの時刻にある」ことを指定する(追加・音高の変更・移動)。
ここでは、その音高の発音の出力(reg_onset_output)の山を指定時刻の近くで探し、
発音時刻(山の位置を前後のフレームから小数点以下まで補間)・ベロシティ(山の位置の velocity_output)・
離鍵(frame_output が下がる時刻)を決め直す。モデルのしきい値を下回る弱い音も、位置を指定すれば拾える。

出力の形: kong.Transcriber.transcribe(..., keep_output=True) の3つ目(100フレーム/秒 × 88鍵)。
音符が Transkun のものなら、combine.fit の換算(time_shift, vel_scale)を加えて渡す。時刻は渡す側も結果も音符の時刻でそろう。
ペダルの区間も、pedal_frame_output(100フレーム/秒 × 1)の変わり目に合わせ直せる(refine_pedal)。
"""
import numpy as np

FPS = 100
BEGIN_NOTE = 21
VELOCITY_SCALE = 128


def _shift(out):
    """フレームごとの出力の時刻 − 音符の時刻(秒)。換算がなければ 0"""
    return float(out.get('time_shift', 0.0))


def _peak_shift(x, n):
    """山の位置 n の小数点以下の補正(Kong らの後処理と同じ式)"""
    if n <= 0 or n >= len(x) - 1:
        return 0.0
    a, b, c = x[n - 1], x[n], x[n + 1]
    if a > c:
        den = b - c
    else:
        den = b - a
    return float(np.clip((c - a) / den / 2, -0.5, 0.5)) if den > 0 else 0.0


def find_onset(out, pitch, t, window=0.08):
    """t の前後 window 秒で、その音高の発音の出力が最も大きい(近いほど優先)位置。
    戻り値: (発音秒, 山の高さ 0〜1)。範囲外の音高なら (t, 0)"""
    k = int(pitch) - BEGIN_NOTE
    x = out['reg_onset_output']
    if not 0 <= k < x.shape[1]:
        return t, 0.0
    s = _shift(out)
    tf = t + s
    lo, hi = max(0, int((tf - window) * FPS)), min(len(x), int((tf + window) * FPS) + 2)
    if hi <= lo:
        return t, 0.0
    seg = x[lo:hi, k]
    w = np.exp(-0.5 * ((np.arange(lo, hi) / FPS - tf) / window) ** 2)
    n = lo + int(np.argmax(seg * (0.5 + 0.5 * w)))
    return (n + _peak_shift(x[:, k], n)) / FPS - s, float(x[n, k])


def velocity_at(out, pitch, t_on):
    k = int(pitch) - BEGIN_NOTE
    v = out['velocity_output']
    n = int(round((t_on + _shift(out)) * FPS))
    if not (0 <= k < v.shape[1] and 0 <= n < len(v)):
        return None
    a, b = out.get('vel_scale', (1.0, 0.0))
    return float(np.clip(a * v[n, k] * VELOCITY_SCALE + b, 1, 127))


def find_offset(out, pitch, t_on, t_limit=None, frame_threshold=0.1, max_dur=10.0):
    """発音の後、その音高の frame_output が frame_threshold を下回る時刻。t_limit(同じ音高の次の発音)で打ち切る"""
    k = int(pitch) - BEGIN_NOTE
    f = out['frame_output']
    if not 0 <= k < f.shape[1]:
        return None
    s = _shift(out)
    n0 = int((t_on + s) * FPS) + 2
    n1 = min(len(f), int((t_on + s + max_dur) * FPS))
    if t_limit is not None:
        n1 = min(n1, int((t_limit + s) * FPS))
    if n1 <= n0:
        return t_limit if t_limit is not None else t_on + 0.05
    below = np.where(f[n0:n1, k] < frame_threshold)[0]
    n = n0 + below[0] if len(below) else n1
    return max(n / FPS - s, t_on + 0.03)


def refine_notes(out, notes, ids, window=0.08, weak=0.02):
    """notes: [{id, on, off, pitch, vel, ...}] のうち ids の音を詰め直す。
    fixed_off / fixed_vel が真の音は、人が決めた離鍵・ベロシティを残す。
    keep_dur が真の音は、離鍵を決め直さず、発音と一緒に動かす(Transkun の離鍵は「鍵を離した時刻」で、
    Kong の frame_output から決める「音が止んだ時刻」より分析に向くため)。
    戻り値: {id: {on, off, vel, evidence, weak}}。evidence は発音の出力の山の高さ。
    weak=True は、その付近に発音の手がかりがほとんどない(人の指定どおりの時刻を残す)"""
    ids = set(ids)
    by_pitch = {}
    for n in notes:
        by_pitch.setdefault(int(n['pitch']), []).append(n)
    res = {}
    for n in notes:
        if n['id'] not in ids:
            continue
        p = int(n['pitch'])
        t, ev = find_onset(out, p, float(n['on']), window)
        is_weak = ev < weak
        if is_weak:
            t = float(n['on'])
        nxt = [m['on'] for m in by_pitch[p] if m is not n and m['on'] > t + 0.03]
        r = dict(on=t, evidence=ev, weak=bool(is_weak))
        if not n.get('fixed_vel'):
            v = velocity_at(out, p, t)
            r['vel'] = int(round(v)) if v is not None and not is_weak else int(n['vel'])
        if n.get('keep_dur') and not n.get('fixed_off'):
            r['off'] = max(min([float(n['off']) + t - float(n['on'])] + nxt), t + 0.03)
        elif not n.get('fixed_off'):
            off = find_offset(out, p, t, min(nxt) if nxt else None)
            r['off'] = off if off is not None and not is_weak else max(float(n['off']), t + 0.05)
        res[n['id']] = r
    return res


PEDAL_KEY = 'pedal_frame_output'


def has_pedal_output(out):
    return PEDAL_KEY in out


def _pedal_crossings(out, threshold=0.5):
    """ペダルのフレームごとの出力が threshold を上に / 下に横切る時刻(前後のフレームの間を線形補間)"""
    y = np.asarray(out[PEDAL_KEY], np.float64).reshape(len(out[PEDAL_KEY]), -1)[:, 0]
    a, b = y[:-1], y[1:]
    up = np.where((a < threshold) & (b >= threshold))[0]
    down = np.where((a >= threshold) & (b < threshold))[0]
    at = lambda i: (i + (threshold - a[i]) / (b[i] - a[i])) / FPS - _shift(out)
    return at(up), at(down)


def _nearest(ts, t, window):
    if not len(ts):
        return None
    i = int(np.argmin(np.abs(ts - t)))
    return float(ts[i]) if abs(ts[i] - t) <= window else None


def refine_pedal(out, spans, window=0.15, threshold=0.5, min_len=0.02):
    """ペダルの区間 spans([[踏んだ秒, 離した秒], ...])の両端を、モデルのペダルの出力(pedal_frame_output)の
    変わり目(threshold を横切る時刻)のうち ±window 秒で最も近いものに合わせる。近くに変わり目がなければその端は動かさない。
    戻り値: [{on, off, on_found, off_found}]。踏む端は上への変わり目、離す端は下への変わり目に合わせる"""
    up, down = _pedal_crossings(out, threshold)
    res = []
    for a, b in spans:
        a, b = float(a), float(b)
        na, nb = _nearest(up, a, window), _nearest(down, b, window)
        on = na if na is not None else a
        off = nb if nb is not None else b
        if off < on + min_len:  # 合わせると区間がつぶれるなら、元のまま
            on, off, na, nb = a, b, None, None
        res.append(dict(on=on, off=off, on_found=na is not None, off_found=nb is not None))
    return res


def roll_image(out, key='frame_output'):
    """ピアノロールの背景用: フレーム × 88鍵 の 0〜255 の配列"""
    return np.clip(np.asarray(out[key]) * 255, 0, 255).astype(np.uint8)
