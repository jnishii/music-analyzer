"""修正の件数の数え方(piano_transcribe/annotator/edits.py)の検査"""
import numpy as np

from piano_transcribe.annotator import edits

MODEL = np.array([[0.1, 0.5, 60, 50], [1.0, 1.5, 62, 50], [2.0, 2.5, 64, 50], [3.0, 3.5, 65, 50]], float)
CAND = np.array([[4.0, 4.2, 67, 30], [5.0, 5.2, 69, 30], [6.0, 6.2, 70, 30]], float)


def n(id_, on, off, pitch, **kw):
    return dict(id=id_, on=on, off=off, pitch=pitch, vel=50, **kw)


def test_何も直さなければ0():
    notes = [n(f'm{i}', *m[:3].tolist()) for i, m in enumerate(MODEL)]
    cands = [dict(id=f'c{i}') for i in range(3)]
    r = edits.count_edits(notes, cands, MODEL, CAND)
    assert (r['added'], r['deleted'], r['moved'], r['pitch_changed'], r['length_changed']) == (0, 0, 0, 0, 0)
    assert r['accepted_candidates'] == r['rejected_candidates'] == 0 and r['remaining_candidates'] == 3


def test_種類ごとの件数():
    notes = [
        n('m0', 0.1, 0.7, 60),                                   # 長さの変更
        n('m1', 1.02, 1.52, 62, edited=True, refined=True),      # 移動(長さは同じ)
        n('m2', 2.0, 2.5, 66, edited=True),                      # 音高の変更
        # m3 は削除
        n('c0', 4.0, 4.2, 67, edited=True, refined=True, weak=True),  # 受け入れた候補(手がかりなし)
        n('u1', 7.0, 7.3, 72, edited=True, refined=True),        # 人が追加
        n('s1', 8.0, 8.3, 73, edited=True, refined=True),        # 楽譜の提案で追加
    ]
    cands = [dict(id='c2')]                                       # c1 は却下、c2 は未確認
    j = {'a': dict(kind='missing', status='fixed'), 'b': dict(kind='missing', status='unknown'),
         'c': dict(kind='extra', status='fixed')}
    r = edits.count_edits(notes, cands, MODEL, CAND, j, [1, 2])
    assert r['added'] == 2 and r['deleted'] == 1
    assert r['moved'] == 1 and r['pitch_changed'] == 1 and r['length_changed'] == 1
    assert r['accepted_candidates'] == 1 and r['rejected_candidates'] == 1 and r['remaining_candidates'] == 1
    assert r['refined'] == 3 and r['no_evidence'] == 1
    assert r['judgments'] == {'missing': {'fixed': 1, 'unknown': 1}, 'extra': {'fixed': 1}}
    assert r['judgment_total'] == 3 and r['onset_checks'] == 2


def test_しきい値より小さい差は数えない():
    notes = [n('m0', 0.1005, 0.5005, 60)]
    r = edits.count_edits(notes, [], MODEL[:1], CAND[:0])
    assert r['moved'] == 0 and r['length_changed'] == 0
