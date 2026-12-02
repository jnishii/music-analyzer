"""発音時刻の確認: 録音のスペクトログラムと、手法ごとの発音時刻の候補(numpy だけで計算する)

画面(annotator)で、録音の波形とスペクトログラムを拡大して音の発音時刻を目と耳で確かめて直すために使う。
あわせて、複数の手法の候補時刻を並べ、人が付けた時刻と比べて、どの手法が正確かを後で評価する
(talk-analyzer の edge_check.py と同じ考え方。採譜の本体には組み込んでいない)。

候補の手法(METHODS)
- model: 今の音符の発音時刻(候補ではなく基準)
- kong_peak: 採譜モデルの発音の出力(reg_onset_output、100fps × 88鍵、列 0 が MIDI 音高 21)の山。
  refine.find_onset と同じ探し方(範囲を t ± search にする)。山の高さが KONG_WEAK 未満なら None
- partial_flux: その音高の倍音(基音〜第8倍音、各 ±半音)の帯域の振幅の増え方の山
- broadband_flux: 全帯域のパワーの増え方の山(和音の最初の音や打鍵の雑音)
探す範囲は t ± search。見つからなければ None。時刻はすべて録音の先頭からの秒。

方法と理由(時間分解能 5ms を目標に選んだ。録音の標本化周波数は任意(16k〜96k)で、窓などはすべて秒で決める)
- 表示用のスペクトログラムの窓(46ms)は、発音時刻を決めるには周波数と時間の兼ね合いが合わないので使わない
- partial_flux: 倍音ごとに、その倍音の周波数の CYCLES 周期分(5〜100ms)の Hann 窓で、1ms 刻みに帯域の振幅を求める。
  窓を倍音の周波数に反比例させる(低い音・低い倍音ほど長く、高いほど短い)のは、±半音の帯域をほかの音の倍音から
  分けるのに要る周波数分解能が、周波数に比例して粗くてよいため。帯域の振幅は、帯域の中の周波数(窓の分解能の
  半分の間隔)で DFT を直接計算したパワーの和の平方根。帯域が分解能より狭ければ中心の周波数1つで読む
  (FFT の段の中心から外れた周波数で読むと、立ち上がりの途中の振幅の増え方がゆがみ、時刻が 10ms 以上ずれた)。
  窓に MIN_CYCLES 周期も入らない低い倍音は振幅が定まらないので使わない
- 時刻は、振幅の増え方(前後1ms の差)の山を前後の値から小数点以下まで補間した位置。帯域の振幅(またはパワー)の
  増え方の山は、窓の長さによらず窓の中心が立ち上がりを通るときに来るので、長い窓でも時刻はずれない
  (減衰による前へのずれは 窓の長さ^2 /(2π^2 × 減衰の時定数)程度で、100ms・0.6 秒で約 1ms)。
  対数(dB)の増え方は窓の端が立ち上がりに掛かったときに山になり、窓の長さの半分だけ早く出るので使わない
- 近くで鳴っているほかの音(others)の倍音(第1〜8倍音)と帯域が重なる(中心どうしが2半音より近い)倍音は除く。
  除いた帯域の数を付帯情報に返す。すべて除かれたら(例えば1オクターブ下の音が鳴っているとき)None
- 増え方の山のうち、山の前後(窓の半分より外の RISE_SPAN_SEC)の平均の比が RISE_PARTIAL 以上のものだけを候補にし、
  t に近いほど優先する(雑音だけでは候補を出さない。合成した白色雑音で比は最大 1.7 程度)
- broadband_flux: 録音のパワーを Hann 窓で平滑化した曲線(1ms 刻み)の増え方の山。窓は音高の周期の
  BROADBAND_PERIODS 倍(10〜100ms)。短い窓では、低い音の倍音どうしのうなり(基本周期でのパワーの揺れ)が
  増え方の山を作ってしまうため、周期の数倍の窓で揺れを均す。候補の選び方は partial_flux と同じで、比の下限は RISE_BROADBAND
- 合成音(倍音つきの減衰音)での誤差: partial_flux は A2(MIDI 45)以上で 1ms 以内、A1 で 1〜4ms、
  A0 で約 9ms 遅れる。broadband_flux は A2 以上で 3ms 以内、A1 で約 5ms、A0 で約 12ms 遅れる
  (低い音ほど、立ち上がりが基本周期の分だけ鈍く見えるため)

spectrogram は表示用。窓は 46ms(44.1kHz で 2048 標本)、4倍に零詰めした DFT から、対数周波数の段
(A0 から 8kHz または標本化周波数の半分まで、1オクターブあたり BINS_PER_OCTAVE 段)の値を読む。
"""
import numpy as np

from piano_transcribe import refine

METHODS = ['model', 'kong_peak', 'partial_flux', 'broadband_flux']
METHOD_LABELS = {
    'model': '今の時刻',
    'kong_peak': '採譜モデルの発音の山',
    'partial_flux': '倍音の帯域の増え方',
    'broadband_flux': '全帯域の増え方',
}

F_MIN = 27.5  # A0
F_MAX = 8000.0
SPEC_WIN_SEC = 2048 / 44100  # 表示用の窓(約 46ms)
BINS_PER_OCTAVE = 36
SPEC_RANGE_DB = 80.0  # 表示の濃淡の幅(表示範囲の最大から下)
SPEC_MAX_SEC = 10.0  # 1回に返すスペクトログラムの長さの上限

HOP_SEC = 0.001  # 候補を探す刻み
N_HARMONICS = 8
CYCLES = 20  # partial_flux の窓の長さ(倍音の周期の数)
WIN_MIN_SEC, WIN_MAX_SEC = 0.005, 0.1
MIN_CYCLES = 8  # 窓に入る周期がこれより少ない倍音は使わない
EXCLUDE_SEMITONES = 2.0  # ほかの音の倍音がこれより近い帯域を除く(±半音の帯域どうしが重なる)
RISE_PARTIAL = 2.0  # 山の前後の帯域の振幅の比の下限
BROADBAND_WIN_SEC = 0.01  # broadband_flux の窓の最短(音高がなければこの長さ)
BROADBAND_PERIODS = 3  # broadband_flux の窓の長さ(音高の周期の数)
RISE_BROADBAND = 1.5  # 山の前後のパワーの比の下限
RISE_SPAN_SEC = 0.03  # 山の前後の比を測る長さ
KONG_WEAK = 0.02  # 発音の出力の山がこれより低ければ候補なし(refine_notes の weak と同じ)


def midi_hz(pitch):
    return 440.0 * 2 ** ((float(pitch) - 69) / 12)


def _frames(x, centers, n):
    """標本の位置 centers を中心とする長さ n の切り出し(範囲外は 0)。形 (len(centers), n)"""
    idx = (np.asarray(centers, np.int64) - n // 2)[:, None] + np.arange(n)[None, :]
    ok = (idx >= 0) & (idx < len(x))
    return np.where(ok, np.asarray(x)[np.clip(idx, 0, len(x) - 1)], 0).astype(np.float32)


def _spectrum(x, sr, times, n, nfft=None):
    """時刻 times(秒)を中心とする Hann 窓 n 標本の振幅スペクトル(窓の大きさで正規化)"""
    w = np.hanning(n).astype(np.float32)
    seg = _frames(x, np.round(np.asarray(times) * sr), n) * w
    return np.abs(np.fft.rfft(seg, n=nfft or n, axis=1)) / np.sqrt(np.sum(w ** 2))


def log_freqs(sr, bins_per_octave=BINS_PER_OCTAVE):
    """スペクトログラムの各段の中心周波数(A0 から 8kHz または標本化周波数の半分まで)"""
    top = min(F_MAX, sr / 2)
    n = int(np.floor(np.log2(top / F_MIN) * bins_per_octave)) + 1
    return F_MIN * 2 ** (np.arange(n) / bins_per_octave)


def spectrogram(x, sr, start, end, hop=0.002):
    """指定範囲の振幅スペクトログラム(対数周波数)を 0〜255 の濃淡で返す。
    hop は秒(0.001〜0.005 に収める)。フレーム i の中心時刻は start + i * hop。
    戻り値: dict(image=uint8 の配列 [周波数の段(低い順), フレーム], start, hop, freqs(各段の中心周波数),
                  bins_per_octave, f_min, f_max, window(秒), db_max)"""
    hop = float(np.clip(hop, 0.001, 0.005))
    start = max(0.0, float(start))
    end = min(float(end), len(x) / sr, start + SPEC_MAX_SEC)
    n_frames = max(0, int(np.floor((end - start) / hop)) + 1) if end > start else 0
    freqs = log_freqs(sr)
    res = dict(start=start, hop=hop, freqs=freqs, bins_per_octave=BINS_PER_OCTAVE, f_min=float(freqs[0]),
               f_max=float(freqs[-1]), window=SPEC_WIN_SEC, db_max=None)
    if n_frames == 0:
        res['image'] = np.zeros((len(freqs), 0), np.uint8)
        return res
    n = int(round(SPEC_WIN_SEC * sr))
    nfft = 1 << int(np.ceil(np.log2(4 * n)))  # 4倍以上に零詰め
    times = start + np.arange(n_frames) * hop
    rows = []
    for i in range(0, n_frames, 128):  # メモリを抑えるため分けて計算する
        mag = _spectrum(x, sr, times[i:i + 128], n, nfft)
        pos = freqs * nfft / sr  # 線形の段の番号(小数)
        k = np.floor(pos).astype(int)
        a = (pos - k)[None, :]
        rows.append(mag[:, k] * (1 - a) + mag[:, np.minimum(k + 1, mag.shape[1] - 1)] * a)
    db = 20 * np.log10(np.concatenate(rows).T + 1e-10)
    top = float(db.max())
    level = np.clip((db - (top - SPEC_RANGE_DB)) / SPEC_RANGE_DB, 0, 1)
    res.update(image=np.ascontiguousarray((level * 255).astype(np.uint8)), db_max=top)
    return res


def _band_amplitude(x, sr, times, n, f_lo, f_hi):
    """帯域 f_lo〜f_hi の振幅(帯域の中の周波数の DFT のパワーの和の平方根)。周波数は窓の分解能の半分の間隔で取る。
    帯域が窓の分解能より狭いときは中心の周波数1つだけにする(段の中心から外れた周波数で読むと時刻がずれるため)"""
    step = sr / n / 2
    k = int(np.floor((f_hi - f_lo) / step))
    fs = np.array([np.sqrt(f_lo * f_hi)]) if k < 1 else np.linspace(f_lo, f_hi, k + 1)
    w = np.hanning(n).astype(np.float32)
    seg = _frames(x, np.round(np.asarray(times) * sr), n) * w
    basis = np.exp(-2j * np.pi * np.outer(np.arange(n), fs) / sr).astype(np.complex64)
    pw = np.abs(seg @ basis) ** 2 / np.sum(w ** 2)
    return np.sqrt(pw.sum(axis=1) / len(fs))


def _pick(e, times, t, search, half, threshold):
    """e(パワーまたは振幅の曲線)の増え方(前後1刻みの差)の山のうち、山の前後(窓の半分より外の RISE_SPAN_SEC)の
    平均の比が threshold 以上のもの。t に近いほど優先する(refine.find_onset と同じ重み)。
    戻り値: (補間した時刻 or None, 選んだ山の前後の比(候補がなければ、比が最も大きかった山の比))"""
    d = np.zeros_like(e)
    d[1:-1] = np.maximum(0, e[2:] - e[:-2])
    span = max(1, int(round(RISE_SPAN_SEC / HOP_SEC)))
    best, best_rise, top_rise = None, None, None
    for i in np.where((np.abs(times - t) <= search + 1e-9) & (d > 0))[0]:
        if not (0 < i < len(d) - 1 and d[i] >= d[i - 1] and d[i] >= d[i + 1]):
            continue
        before = e[max(0, i - half - span):max(1, i - half)].mean()
        after = e[min(len(e) - 1, i + half):i + half + span].mean()
        rise = float(after / before) if before > 0 else float('inf')
        top_rise = rise if top_rise is None else max(top_rise, rise)
        if rise < threshold:
            continue
        score = d[i] * (0.5 + 0.5 * np.exp(-0.5 * ((times[i] - t) / search) ** 2))
        if best is None or score > best[0]:
            best, best_rise = (score, i), rise
    rise = best_rise if best is not None else top_rise
    rise = rise if rise is None or np.isfinite(rise) else None
    if best is None:
        return None, rise
    i = best[1]
    return float(times[i] + refine._peak_shift(d, i) * HOP_SEC), rise


def _harmonic_bands(pitch, sr, others):
    """倍音ごとの (番号, 周波数, 除くか)。標本化周波数の半分を超える倍音は入れない"""
    f0 = midi_hz(pitch)
    other_f = np.array([midi_hz(q) * g for q in others for g in range(1, N_HARMONICS + 1)])
    bands = []
    for h in range(1, N_HARMONICS + 1):
        f = f0 * h
        if f * 2 ** (1 / 12) >= sr / 2:
            break
        if f * WIN_MAX_SEC < MIN_CYCLES:  # 窓に数周期しか入らない低い倍音は振幅が定まらない
            continue
        near = len(other_f) and np.min(np.abs(12 * np.log2(other_f / f))) < EXCLUDE_SEMITONES
        bands.append((h, f, bool(near)))
    return bands


def partial_flux(x, sr, pitch, t, search=0.15, others=()):
    """その音高の倍音の帯域の振幅の増え方の山。戻り値: (時刻 or None, 付帯情報)"""
    bands = _harmonic_bands(pitch, sr, [q for q in others if int(q) != int(pitch)])
    used = [(h, f) for h, f, ex in bands if not ex]
    info = dict(bands=len(used), excluded=len(bands) - len(used), used_harmonics=[h for h, _ in used],
                rise=None)
    if not used:
        return None, info
    halves = [int(round(np.clip(CYCLES / f, WIN_MIN_SEC, WIN_MAX_SEC) / 2 / HOP_SEC)) for _, f in used]
    m = max(halves) + int(round(RISE_SPAN_SEC / HOP_SEC)) + 2
    k = int(round(search / HOP_SEC))
    times = t + np.arange(-k - m, k + m + 1) * HOP_SEC
    e = 0
    for h, f in used:
        n = int(round(np.clip(CYCLES / f, WIN_MIN_SEC, WIN_MAX_SEC) * sr))
        e = e + _band_amplitude(x, sr, times, n, f * 2 ** (-1 / 12), f * 2 ** (1 / 12))
    tp, info['rise'] = _pick(e, times, t, search, max(halves), RISE_PARTIAL)
    return tp, info


def broadband_flux(x, sr, t, search=0.15, pitch=None):
    """全帯域のパワーの増え方の山。窓は音高の周期の BROADBAND_PERIODS 倍(10〜100ms、音高がなければ最短)。
    戻り値: (時刻 or None, 付帯情報)"""
    win = BROADBAND_WIN_SEC if pitch is None else float(np.clip(BROADBAND_PERIODS / midi_hz(pitch),
                                                                  BROADBAND_WIN_SEC, WIN_MAX_SEC))
    n = max(16, int(round(win * sr)))
    half = int(round(win / 2 / HOP_SEC))
    margin = half + int(round(RISE_SPAN_SEC / HOP_SEC)) + 2
    times = t + np.arange(-int(round(search / HOP_SEC)) - margin, int(round(search / HOP_SEC)) + margin + 1) * HOP_SEC
    lo = max(0, int(round(times[0] * sr)) - n)
    hi = min(len(x), int(round(times[-1] * sr)) + n)
    info = dict(rise=None, window=win)
    if hi - lo < n:
        return None, info
    seg = np.asarray(x[lo:hi], np.float64)
    seg = seg - seg.mean()
    w2 = np.hanning(n) ** 2
    m = len(seg) + n - 1
    e = np.fft.irfft(np.fft.rfft(seg ** 2, m) * np.fft.rfft(w2 / w2.sum(), m), m)  # 窓の中心の位置のパワー
    idx = np.clip(np.round(times * sr).astype(int) - lo + n // 2, 0, len(e) - 1)
    tp, info['rise'] = _pick(e[idx], times, t, search, half, RISE_BROADBAND)
    return tp, info


def kong_peak(out, pitch, t, search=0.15):
    """採譜モデルの発音の出力の山(refine.find_onset と同じ)。戻り値: (時刻 or None, 山の高さ)"""
    if out is None or 'reg_onset_output' not in out:
        return None, None
    tp, height = refine.find_onset(out, pitch, t, window=search)
    return (tp if height >= KONG_WEAK else None), height


def candidates(x, sr, out, pitch, t, search=0.15, others=()):
    """時刻 t 付近の、音高 pitch の発音時刻の候補を手法ごとに返す。
    others: 近くで鳴っているほかの音の音高(partial_flux で、その倍音と重なる帯域を除く)。
    戻り値: dict(model, kong_peak, partial_flux, broadband_flux(秒 or None), info=付帯情報)"""
    t = float(t)
    others = sorted({int(q) for q in others if int(q) != int(pitch)})
    kp, height = kong_peak(out, pitch, t, search)
    pf, pinfo = partial_flux(x, sr, pitch, t, search, others)
    bf, binfo = broadband_flux(x, sr, t, search, pitch)
    return dict(model=t, kong_peak=kp, partial_flux=pf, broadband_flux=bf,
                info=dict(search=search, others=others, kong_height=height,
                          partial_bands=pinfo['bands'], partial_excluded=pinfo['excluded'],
                          partial_harmonics=pinfo['used_harmonics'], partial_rise=pinfo['rise'],
                          broadband_rise=binfo['rise']))


def overlapping_pitches(notes, note, search=0.15):
    """notes のうち、note の発音時刻 ± search の間に鳴っている(on〜off が重なる)ほかの音高"""
    t = float(note['on'])
    return sorted({int(m['pitch']) for m in notes
                   if m is not note and m.get('id') != note.get('id') and int(m['pitch']) != int(note['pitch'])
                   and float(m['on']) <= t + search and float(m['off']) >= t - search})


def candidates_for_notes(x, sr, out, notes, ids, search=0.15):
    """notes: [{id, on, off, pitch, ...}] のうち ids の音の候補。戻り値: {id: candidates(...) の結果}"""
    ids = set(ids)
    return {n['id']: candidates(x, sr, out, n['pitch'], n['on'], search, overlapping_pitches(notes, n, search))
            for n in notes if n['id'] in ids}
