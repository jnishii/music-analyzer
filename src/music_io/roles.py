"""楽譜上の役割: 同じ時刻に始まる音の中での位置

楽譜(load_musicxml・pedb.load_fmt3x のどちらの score でも)の stime・staff・pitch・kind だけを使う。
旋律かどうか(score_analysis/melody.py)とは別のもの。前から鳴っている音の上に始まる旋律などは区別しない。
"""


def _position(pitches, p):
    if len(pitches) == 1:
        return 'single'
    return 'top' if p == max(pitches) else 'bottom' if p == min(pitches) else 'inner'


def score_roles(score):
    """楽譜の音符ID -> {role, nsim, staff_role} の dict。装飾音(kind が chord 以外)は含めない。
    同じ時刻・同じ音高の重複は1つと数える。
      role: 同じ時刻に始まる音の中の位置(single 単音 / top 最高音 / inner 内声 / bottom 最低音。2 音なら top と bottom だけ)
      nsim: 同じ時刻に始まる音の数
      staff_role: 同じ譜表の中だけで見た位置(role と同じ記号)"""
    at, at_staff = {}, {}
    for n in score.values():
        if n['kind'] == 'chord':
            at.setdefault(n['stime'], set()).add(n['pitch'])
            at_staff.setdefault((n['stime'], n['staff']), set()).add(n['pitch'])
    res = {}
    for i, n in score.items():
        if n['kind'] != 'chord':
            continue
        ps = at[n['stime']]
        res[i] = dict(role=_position(ps, n['pitch']), nsim=len(ps),
                      staff_role=_position(at_staff[(n['stime'], n['staff'])], n['pitch']))
    return res
