"""既存の MIDI を出発点にするプロジェクト(T13)

プロジェクトに出発点の MIDI の複製(start.mid)があれば、画面の最初の音符・ペダルはモデルの出力ではなく
start.mid のもの。モデルは裏で実行し、再調整・候補・ずれの推定に使う。
  - 音符の id は i<番号>(start.mid の音符を発音順に並べた行)、由来は 'start'
  - 録音と MIDI の時刻のずれ(lag = MIDI の時刻 - 録音の時刻。PEDB の同時記録の MIDI では +30〜60ms)を、
    モデルの音符の発音時刻との対応から推定する(estimate_lag)。補正するかは画面で選び、meta.json の "start" に残す
  - 補正したら、音符とペダルの時刻から applied_lag を引いたものを出発点とする(start.mid は書き換えない)
  - 候補は、モデルの音符(m<番号>)と見落としの候補(c<番号>)のうち、出発点の音と重ならないもの
"""
import numpy as np

from music_io import midi

LAG_RANGE = 0.2    # 探すずれの範囲(±秒)
LAG_STEP = 0.001   # 探す刻み(秒)
MATCH_TOL = 0.02   # 対応とみなす発音時刻の差(秒)
CAND_TOL = 0.05    # 候補を出発点の音と同じとみなす差(server._new_candidates と同じ)


def read_start(path):
    """start.mid の音符 [発音, 離鍵, 音高, ベロシティ](発音順)とペダル [踏む, 離す]"""
    notes = np.asarray(midi.read_midi_notes(path), float).reshape(-1, 4)
    pedal = np.asarray(midi.read_midi_pedal(path), float).reshape(-1, 2)
    return notes, pedal


def estimate_lag(start_notes, model_notes, rng=LAG_RANGE, step=LAG_STEP, tol=MATCH_TOL):
    """出発点の MIDI と録音(モデルの音符)の時刻のずれ lag(MIDI の時刻 - 録音の時刻、秒)を推定する。

    方法: ずれ d を -rng..+rng で step 刻みに動かし、「同じ音高のモデルの音が、発音 - d から ±tol にある
    MIDI の音」の数を数える(発音時刻の点の並びどうしの相互相関。幅 tol の箱で数える)。
    数が最大の d の近く(±tol)で対応の取れた音の差の中央値を、推定値とする。
    モデルの音符の発音時刻は回帰の出力から求めたもの(フレームの 10ms より細かい)なので、補間は要らない。
    戻り値: dict(lag 秒 または None, matched 対応の取れた音の割合, matched_at_zero ずらさないときの割合,
                 n_notes, n_matched, spread_ms 対応の取れた音の差の四分位範囲)"""
    s = np.asarray(start_notes, float).reshape(-1, 4)
    m = np.asarray(model_notes, float).reshape(-1, 4)
    res = dict(lag=None, matched=0.0, matched_at_zero=0.0, n_notes=int(len(s)), n_matched=0, spread_ms=None,
               method='モデルの音符の発音時刻との対応(±%dms を %dms 刻み、幅 ±%dms)' % (
                   round(rng * 1000), round(step * 1000), round(tol * 1000)))
    if not len(s) or not len(m):
        return res
    grid = np.arange(-round(rng / step), round(rng / step) + 1) * step
    # MIDI の音ごとに、同じ音高のモデルの音との差(MIDI - モデル)のうち範囲に入るもの
    pairs_i, pairs_d = [], []
    by_pitch = {}
    for k, r in enumerate(m):
        by_pitch.setdefault(int(r[2]), []).append(r[0])
    by_pitch = {p: np.array(v) for p, v in by_pitch.items()}
    for i, r in enumerate(s):
        mo = by_pitch.get(int(r[2]))
        if mo is None:
            continue
        d = r[0] - mo
        d = d[np.abs(d) <= rng + tol]
        pairs_i.extend([i] * len(d))
        pairs_d.extend(d.tolist())
    if not pairs_d:
        return res
    pairs_i, pairs_d = np.array(pairs_i), np.array(pairs_d)
    hit = np.zeros((len(s), len(grid)), bool)
    near = np.abs(pairs_d[:, None] - grid[None, :]) <= tol + 1e-9
    np.logical_or.at(hit, pairs_i, near)
    score = hit.sum(axis=0)
    best = score.max()
    top = np.flatnonzero(score == best)
    d0 = grid[top[len(top) // 2]]  # 同じ数が続くときは、その中ほど
    # d0 の近くで、MIDI の音ごとに最も近い対応を1つ取る
    diffs = {}
    for i, d in zip(pairs_i, pairs_d):
        if abs(d - d0) <= tol and (i not in diffs or abs(d - d0) < abs(diffs[i] - d0)):
            diffs[i] = d
    v = np.array(list(diffs.values()))
    q1, q3 = np.percentile(v, [25, 75])
    res.update(lag=round(float(np.median(v)), 4), matched=round(len(v) / len(s), 3),
               matched_at_zero=round(float(score[len(grid) // 2]) / len(s), 3),
               n_matched=int(len(v)), spread_ms=round(float(q3 - q1) * 1000, 1))
    return res


def shifted(notes, pedal, lag):
    """音符とペダルの時刻から lag を引く(0 より前にはしない)"""
    notes = np.array(notes, float).reshape(-1, 4)
    pedal = np.array(pedal, float).reshape(-1, 2)
    if lag:
        notes[:, :2] = np.maximum(notes[:, :2] - lag, 0.0)
        pedal[:] = np.maximum(pedal - lag, 0.0)
    return notes, pedal


def candidates(start_notes, model_notes, model_cand, tol=CAND_TOL):
    """出発点の音にない、モデルの音符と見落としの候補: [(id, 行)](id は m<番号> / c<番号>)"""
    s = np.asarray(start_notes, float).reshape(-1, 4)
    out = []
    for pre, arr in (('m', model_notes), ('c', model_cand)):
        for k, r in enumerate(np.asarray(arr, float).reshape(-1, 4)):
            same = s[s[:, 2] == r[2], 0]
            if not len(same) or np.min(np.abs(same - r[0])) > tol:
                out.append((f'{pre}{k}', r))
    return out
