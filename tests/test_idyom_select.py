"""観点の選択の山登り(music_io/idyom_select.py)の検査(T58)。IDyOM がなくても通る(評価は偽の関数)"""
import pytest

from music_io import idyom_select as sel
from music_io.idyom_select import Search, combinations


def test_combinations_order():
    assert combinations(['a', 'b', 'c'], 2) == [['b', 'c'], ['a', 'c'], ['a', 'b']]
    assert combinations(['a', 'b'], 3) == []
    assert combinations(['a', 'b'], 2) == [['a', 'b']]


def _weight(table):
    """系(集合)の値を表から引く。表にない系は 5 - 使った候補の数 * 0.1(足すほど良い)で、
    'x' だけを含む系は予測する観点を含まない(None)"""
    def f(state):
        if set(state) == {'x'}:
            return None
        return table.get(frozenset(state), 5.0 - 0.1 * len(state))
    return f


def test_hill_climb_forward_then_stop():
    calls = []
    f = _weight({frozenset(['a']): 3.0, frozenset(['b']): 4.0, frozenset(['a', 'b']): 2.5, frozenset(['a', 'c']): 2.9,
                 frozenset(['a', 'b', 'c']): 2.6, frozenset(['a', 'b', 'd']): 2.7})

    def many(states):
        calls.append(list(states))
        return [f(s) for s in states]

    s = Search(many)
    state, w = s.run(['a', 'b', 'c', 'd', 'x'])
    assert set(state) == {'a', 'b'} and w == 2.5
    evaluated = [frozenset(t) for batch in calls for t in batch]
    assert len(evaluated) == len(set(evaluated))             # 同じ集合は評価し直さない
    assert frozenset(['x']) in evaluated                      # 評価値なしの系も 1 度は評価に出る
    assert s.cache[frozenset(['x'])] is None


def test_none_is_worst_and_ties_prefer_later():
    f = lambda st: None if 'a' not in st else {1: 3.0}.get(len(st), 3.0)   # a を含む系はどれも同じ値
    s = Search(lambda sts: [f(t) for t in sts])
    state, w = s.run(['a', 'b', 'c'])
    # 同じ値 3.0 の中では並べた順の後ろにあるものが先に来る: 最初の段は (a)(b)(c) のうち a しか値がない
    assert state == ('a',) and w == 3.0


def test_backward_step():
    # 3 つの系 (c, b, a) から a を除いた方が良いなら後ろ向きに戻る
    table = {frozenset('a'): 4.0, frozenset('ab'): 3.0, frozenset('abc'): 2.0, frozenset('bc'): 1.5, frozenset('ac'): 2.5,
             frozenset('abd'): 9.0, frozenset('abcd'): 9.0}
    s = Search(lambda sts: [table.get(frozenset(t), 8.0) for t in sts])
    state, w = s.run(['a', 'b', 'c', 'd'])
    assert set(state) == {'b', 'c'} and w == 1.5


def test_default_workers_positive():
    assert sel.default_workers() >= 1
    assert sel.default_workers(10 ** 9) == 1                 # ヒープが主記憶より大きければ 1 本
