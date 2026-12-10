"""依存を増やさない「物差し」の手法(T37): 句の境界は LBDM、調・和声は music21 の機能の組み合わせ

自作(score_analysis/harmony.py・phrase.py)の改良の効果を測る物差し。手法として呼ぶのは score_analysis/methods.py
(lbdm、music21、music21-simple。scripts/score/method_tsv.py と楽曲分析アプリの手法のタブ)。
T44 で scripts/score/baseline_methods.py から移した(楽曲分析アプリから走らせるため。scripts の側は同じ名前を出す薄い入口)。
music21 は関数の中で読み込む(music21 の手法を使うときだけ要る。今までと同じ扱い)。
どの関数も「ラベルの表」の行(method_tsv.py の説明の列: 位置・key・roman・phrase)のリストを返す。

## LBDM(Cambouropoulos 2001 の Local Boundary Detection Model)

式は Cambouropoulos (2001) "The Local Boundary Detection Model (LBDM) and its application in the study of expressive
timing", ICMC 2001。ここでは Pearce, Müllensiefen & Wiggins (2008) "A Comparison of Statistical and Rule-Based Models of
Melodic Segmentation", ISMIR 2008 の 2.2 節の書き方に従った(式・重み・Simple Picker)。
- 旋律の線: phrase.melody(上段の上の輪郭。上段が 1 小節以上休む所は全段の上の輪郭。装飾音は除く)。T32 と同じ線
- 音と音の間の 3 つの「間隔」の列 x_i(i 番目の音と i+1 番目の音の間): 音高(半音の差の絶対値)、打鍵の間隔(IOI)、
  休み(前の音の終わりから次の音の始まりまで。重なれば 0)
- 変化の度合い r_{i,i+1} = |x_i - x_{i+1}| / (x_i + x_{i+1})(x_i + x_{i+1} = 0 なら 0)
- 境界の強さ s_i = x_i × (r_{i-1,i} + r_{i,i+1})(列の両端の外の r は 0)
- 列ごとに最大値で割って 0〜1 にし、重み 音高 0.25・IOI 0.5・休み 0.25 で足す。s_i は i+1 番目の音の前の境界の強さ
- 句の頭の選び方(Pearce ら 2008 の Simple Picker): 音 n の強さ S_n が S_n >= S_{n+1}、S_n > S_{n-1}、
  S_n > k × (それより前の強さの、線形の重み(1, 2, ..., n-1)の標準偏差)+ 同じ重みの平均 のとき境界。
  論文の式は「重みつきの平均と標準偏差」と書いてあり、ここでは普通の重みつきの標準偏差(Σw(S-平均)^2 / Σw の平方根)にした
- 加えて、最小の間隔(min_gap、小節): 間隔より近い境界は、強いものを残す(ピアノ曲の上の輪郭は細かく動くので)。
  k と min_gap は DEV で決めた(LBDM_P の値。docs/score_analysis/methods.md)

## music21(調: floatingKey、和音: chordify + romanNumeralFromChord)

- 局所の調: music21.analysis.floatingKey.KeyAnalyzer(小節ごとの調の推定(music21 の既定の 'key' の解析)を、
  前後 windowSize 小節の重みつきの多数決で滑らかにする)。windowSize は DEV で決めた(M21_P)。
  注意: music21 10.5.2 の滑らかにする処理は、覚えておいた小節ごとの表を写さずに書き換えるので、足し算が後の小節に積み重なり、
  windowSize が 3 以上ではほぼ曲全体が 1 つの調になる。music21 の既定の動きを測るため、ここでは直していない
  (直したときの DEV の数字は docs/score_analysis/methods.md)
- 拍ごとの和音: score.chordify() の和音を拍(x/4 は四分音符、x/8 の複合拍子は付点四分音符、x/2 は二分音符)ごとにまとめ、
  1 つの music21 の和音にして romanNumeralFromChord(和音, その小節の調) でローマ数字にする
  - music21(既定): 拍の中で鳴るすべての音(非和声音も、music21 の既定のまま含める)
  - music21-simple(簡単な工夫): 拍の頭で鳴っている音(打つ音と前から伸びている音)と、拍の半分以上鳴る音だけ
- ローマ数字の書き方はこのリポジトリ(harmony.roman_numeral)にそろえる: romanNumeralFromChord の根音と、和音の音の集まりから
  8 つの型(長・短・減・属七・短七・半減七・減七・長七)のどれかを決め、harmony.roman_numeral で書き直す
  (music21 の書き方は短調の vii・VII の扱いなどが違うので)。8 つの型にない和音(増三和音、音の多い和音など)は、
  music21 の三和音の種類(major / minor / diminished)で近い三和音にし、それもなければ music21 の書き方のまま
"""
import math

import numpy as np

from music_io import musicxml
from score_analysis import harmony, phrase

# LBDM の設定(重みは Cambouropoulos 2001。k と min_gap は DEV の bet-snt008-2 で決めた)
LBDM_P = dict(w_pitch=0.25, w_ioi=0.5, w_rest=0.25, k=0.5, min_gap=4.0)
# music21 の設定(window は floatingKey の windowSize(小節)。DEV で決めた)
M21_P = dict(window=4)


# ---------------------------------------------------------------- LBDM

def _change(a, b):
    """変化の度合い r = |a - b| / (a + b)(a + b = 0 なら 0)"""
    return abs(a - b) / (a + b) if a + b > 0 else 0.0


def lbdm_profile(x):
    """1 つの間隔の列 x_1..x_n -> 境界の強さ s_i = x_i (r_{i-1,i} + r_{i,i+1})(正規化の前)"""
    x = [float(v) for v in x]
    n = len(x)
    r = [_change(x[i], x[i + 1]) for i in range(n - 1)]   # r[i] = r_{i,i+1}
    return np.array([x[i] * ((r[i - 1] if i > 0 else 0.0) + (r[i] if i < n - 1 else 0.0)) for i in range(n)])


def lbdm_strength(mel, p=LBDM_P):
    """旋律 [(始まり, 終わり, 音高, ...)] -> 音ごとの境界の強さ(その音の前の境界。最初の音は 0)"""
    if len(mel) < 2:
        return np.zeros(len(mel))
    pitch = [abs(b[2] - a[2]) for a, b in zip(mel, mel[1:])]
    ioi = [b[0] - a[0] for a, b in zip(mel, mel[1:])]
    rest = [max(0, b[0] - a[1]) for a, b in zip(mel, mel[1:])]
    total = np.zeros(len(mel) - 1)
    for x, w in ((pitch, p['w_pitch']), (ioi, p['w_ioi']), (rest, p['w_rest'])):
        s = lbdm_profile(x)
        if s.max() > 0:
            total += w * s / s.max()
    return np.concatenate([[0.0], total])


def simple_picker(S, k):
    """Pearce ら 2008 の Simple Picker: 境界と判定した位置(S の添字)のリスト"""
    out = []
    for n in range(1, len(S)):
        if not (S[n] > S[n - 1] and (n + 1 >= len(S) or S[n] >= S[n + 1])):
            continue
        w = np.arange(1, n + 1, dtype=float)   # 前の値 S_0..S_{n-1} に 1..n の重み
        prev = S[:n]
        mean = float(w @ prev / w.sum())
        sd = math.sqrt(float(w @ (prev - mean) ** 2 / w.sum()))
        if S[n] > k * sd + mean:
            out.append(n)
    return out


def _thin(cands, gap):
    """cands: [(位置, 強さ)]。gap(tick)より近いものは強い方を残す"""
    keep = []
    for t, s in sorted(cands, key=lambda c: -c[1]):
        if all(abs(t - u) >= gap for u, _ in keep):
            keep.append((t, s))
    return sorted(keep)


def lbdm_phrases(tpqn, notes, measures, p=LBDM_P):
    """句の頭の位置(tick)の並び。最初の要素は旋律の最初の音"""
    notes = [n for n in notes if n.get('kind', 'chord') == 'chord' and n['pitch'] is not None]
    bar_med = int(np.median([m['length'] for m in measures]))
    mel = phrase.melody(notes, bar_med)
    if not mel:
        return []
    S = lbdm_strength(mel, p)
    picks = [(mel[n][0], S[n]) for n in simple_picker(S, p['k'])]
    picks = _thin(picks, p['min_gap'] * bar_med) if p['min_gap'] > 0 else picks
    return [mel[0][0]] + [t for t, _ in picks if t > mel[0][0]]


def lbdm_rows(xml_path, p=LBDM_P):
    """LBDM の句の頭を、ラベルの表の行(offset と phrase だけ)にする"""
    tpqn, notes, _, measures = musicxml.read(xml_path)
    first = measures[0]['start']
    return [dict(offset=str((t - first) / tpqn), phrase='{') for t in lbdm_phrases(tpqn, list(notes.values()), measures, p)]


# ---------------------------------------------------------------- music21

TYPES = {frozenset(v): k for k, v in harmony.CHORD_TYPES.items()}
TRIAD = {'major': 'M', 'minor': 'm', 'diminished': 'o'}


def _beat_len(ts):
    """拍の長さ(四分音符)。複合拍子は付点四分、x/2 は二分音符、それ以外は 4 / 分母"""
    if ts is None:
        return 1.0
    if ts.denominator >= 8 and ts.numerator % 3 == 0:
        return 1.5
    return 4.0 / ts.denominator


def _to_roman(rn, ch, key):
    """music21 の RomanNumeral と和音 -> このリポジトリの書き方のローマ数字(モジュールの説明)"""
    root = rn.root().pitchClass
    pcs = frozenset((p.pitchClass - root) % 12 for p in ch.pitches)
    q = TYPES.get(pcs) or TRIAD.get(rn.quality)
    if q is None:
        return rn.figure
    tonic = key.tonic.pitchClass
    bass = ch.bass().pitchClass
    return harmony.roman_numeral(root, q, bass, tonic, key.mode == 'minor')[0]


def music21_rows(xml_path, simple=False, p=M21_P):
    """music21 の調(floatingKey)と拍ごとの和音(chordify + romanNumeralFromChord)をラベルの表の行にする"""
    from music21 import analysis, chord, converter, roman, stream
    s = converter.parse(xml_path, forceSource=True)
    ka = analysis.floatingKey.KeyAnalyzer(s)
    ka.windowSize = p['window']
    keys = ka.run()
    part = s.parts[0]
    mstarts = [(m.offset, m.quarterLength, m.getContextByClass('TimeSignature')) for m in part.getElementsByClass(stream.Measure)]
    cf = s.chordify()
    slices = [(float(c.getOffsetInHierarchy(cf)), float(c.quarterLength), c) for c in cf.recurse().getElementsByClass(chord.Chord)]
    slices.sort(key=lambda x: x[0])
    rows = []
    j = 0
    for i, (m_off, m_len, ts) in enumerate(mstarts):
        key = keys[i] if i < len(keys) else None
        if key is None:
            continue
        bl = _beat_len(ts)
        # 弱起の小節(拍子より短い)は、小節の終わりにそろえて拍を切る
        full = ts.barDuration.quarterLength if ts is not None else m_len
        b = m_off + float(m_len) - float(full) if m_len < full else m_off
        while b < m_off + m_len - 1e-9:
            lo, hi = max(b, m_off), min(b + bl, m_off + m_len)
            b += bl
            if hi <= lo:
                continue
            while j < len(slices) and slices[j][0] + slices[j][1] <= lo + 1e-9:
                j += 1
            pitches, head, dur = {}, set(), {}
            for off, ql, c in slices[j:]:
                if off >= hi - 1e-9:
                    break
                ov = min(off + ql, hi) - max(off, lo)
                if ov <= 1e-9:
                    continue
                for n in c.notes:
                    name = n.pitch.nameWithOctave
                    pitches.setdefault(name, n.pitch)
                    dur[name] = dur.get(name, 0.0) + ov
                    if off <= lo + 1e-9:
                        head.add(name)   # 拍の頭で鳴っている(打つ音か、前から伸びている音)
            if simple:   # 拍の頭で鳴っている音と、拍の半分以上鳴る音だけ
                pitches = {k: v for k, v in pitches.items() if k in head or dur[k] >= (hi - lo) / 2 - 1e-9}
            rows.append(dict(offset=str(lo), key=f'{key.tonic.name} {key.mode}', roman=_beat_roman(pitches, key, roman, chord)))
    return rows


def _beat_roman(pitches, key, roman, chord):
    if not pitches:
        return 'N'
    ch = chord.Chord(list(pitches.values()))
    try:
        rn = roman.romanNumeralFromChord(ch, key)
    except Exception:   # music21 が読めない和音(音の多い和音など)
        return 'N'
    return _to_roman(rn, ch, key)
