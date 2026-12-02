"""楽譜上の役割(music_io.roles)と、note_table の列の検査"""
from music_io import roles
from performance_analysis import note_table


def _n(stime, staff, pitch, kind='chord'):
    return dict(stime=stime, staff=staff, pitch=pitch, kind=kind)


def test_score_roles_chord_single_hands_ornament_dup():
    score = {
        'a': _n(0, 1, 72), 'b': _n(0, 1, 67), 'c': _n(0, 2, 48), 'd': _n(0, 2, 55),   # 4 音の和音(両手)
        'e': _n(480, 1, 60),                                                            # 単音
        'f': _n(960, 1, 64), 'g': _n(960, 2, 40),                                      # 2 音(内声はない)
        'h': _n(960, 1, 66, kind='grace'),                                             # 装飾音は含めない
        'i': _n(1440, 1, 60), 'j': _n(1440, 2, 60), 'k': _n(1440, 1, 64),              # 同じ音高の重複は 1 つ
    }
    r = roles.score_roles(score)
    assert 'h' not in r
    assert (r['a']['role'], r['b']['role'], r['d']['role'], r['c']['role']) == ('top', 'inner', 'inner', 'bottom')
    assert r['a']['nsim'] == 4
    assert (r['a']['staff_role'], r['b']['staff_role']) == ('top', 'bottom')   # 上段は 72 と 67
    assert (r['c']['staff_role'], r['d']['staff_role']) == ('bottom', 'top')
    assert r['e'] == dict(role='single', nsim=1, staff_role='single')
    assert (r['f']['role'], r['g']['role'], r['f']['nsim']) == ('top', 'bottom', 2)
    assert r['i']['nsim'] == 2 and r['i']['role'] == r['j']['role'] == 'bottom' and r['k']['role'] == 'top'


def test_note_table_has_role_columns():
    for c in ('chord_role', 'chord_size', 'staff_role'):
        assert c in note_table.COLS
    assert note_table.COLS.index('chord_role') > note_table.COLS.index('pitch')
