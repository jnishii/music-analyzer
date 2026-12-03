"""手法の比較(scripts/score/method_tsv.py、compare_methods.py)の検査: ローマ数字の読み取り、
外部の手法の結果(ラベルの表)から TSV への変換、DCML 形式の注釈との比較"""
import csv
import importlib.util
import os

import pytest

from music_io import musicxml
from score_analysis import harmony
from test_harmony import ENDS, PIECE, _xml

HERE = os.path.dirname(__file__)


def _load(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, '..', 'scripts', 'score', name + '.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope='module')
def cm():
    return _load('compare_methods')


@pytest.fixture(scope='module')
def mt():
    return _load('method_tsv')


C, c, a, d, f = (0, False), (0, True), (9, True), (2, True), (5, True)


@pytest.mark.parametrize('roman,key,want', [
    ('V7', C, (7, 'M')), ('ii6', C, (2, 'm')), ('IM7', C, (0, 'M')), ('viio7/V', C, (6, 'o')), ('V65/ii', C, (9, 'M')),
    ('bVI', C, (8, 'M')), ('VI', c, (8, 'M')), ('bII6', c, (1, 'M')), ('III', c, (3, 'M')), ('viio', a, (8, 'o')), ('VII', a, (7, 'M')),
    ('#vio6', d, (11, 'o')), ('#iii6', c, (4, 'm')), ('viiø7', C, (11, 'o')), ('I64', C, (0, 'M')), ('V/V/V', C, (9, 'M')),
    ('iv', f, (10, 'm')), ('N', C, None), ('It6', C, None), ('', C, None), ('V7', None, None),
])
def test_parse_roman(cm, roman, key, want):
    assert cm.parse_roman(roman, key) == want


def test_parse_roman_matches_own_output(cm):
    """harmony.roman_numeral が書くローマ数字を読み戻すと、根音と型が戻る(短調の vii / VII のあいまいなもの以外)"""
    for tonic in (0, 9):
        for minor in (False, True):
            for r in range(12):
                for q in harmony.CHORD_TYPES:
                    rn, _ = harmony.roman_numeral(r, q, None, tonic, minor)
                    if minor and rn.upper().startswith('VII'):
                        continue
                    assert cm.parse_roman(rn, (tonic, minor)) == (r, cm.QUAL[q]), (rn, tonic, minor)


# 合成の楽譜(test_harmony の PIECE)の正解: (小節, 調, DCML の localkey, numeral, chord_type, root(五度), 終止, 句の頭)
TRUTH = [(1, 'C', 'I', 'I', 'M', 0, '', ''), (2, 'C', 'I', 'IV', 'M', -1, '', ''), (3, 'C', 'I', 'V', 'Mm7', 1, '', ''),
         (4, 'C', 'I', 'I', 'M', 0, 'PAC', ''), (5, 'C', 'I', 'I', 'M', 0, '', '{'), (6, 'C', 'I', 'vi', 'm', 3, '', ''),
         (7, 'C', 'I', 'ii', 'm', 2, '', ''), (8, 'C', 'I', 'V', 'M', 1, 'HC', ''), (9, 'C', 'I', 'I', 'M', 0, '', '{'),
         (10, 'C', 'I', 'IV', 'M', -1, '', ''), (11, 'C', 'I', 'V', 'Mm7', 1, '', ''), (12, 'C', 'I', 'I', 'M', 0, 'PAC', ''),
         (13, 'G', 'V', 'I', 'M', 0, '', '{'), (14, 'G', 'V', 'V', 'M', 1, '', ''), (15, 'G', 'V', 'I', 'M', 0, '', ''),
         (16, 'G', 'V', 'IV', 'M', -1, '', ''), (17, 'G', 'V', 'V', 'Mm7', 1, '', ''), (18, 'G', 'V', 'I', 'M', 0, '', ''),
         (19, 'G', 'V', 'ii', 'm', 2, '', ''), (20, 'G', 'V', 'V', 'Mm7', 1, '', ''), (21, 'G', 'V', 'I', 'M', 0, 'PAC', ''),
         (22, 'C', 'I', 'V', 'Mm7', 1, '', '{'), (23, 'C', 'I', 'I', 'M', 0, 'PAC', '')]


def _dcml(path):
    cols = ['mn', 'mn_onset', 'globalkey', 'localkey', 'chord', 'numeral', 'chord_type', 'root', 'bass_note', 'changes',
            'relativeroot', 'cadence', 'phraseend']
    with open(path, 'w', newline='') as fp:
        w = csv.writer(fp, delimiter='\t')
        w.writerow(cols)
        for bar, _, lk, num, ct, root, cad, ph in TRUTH:
            w.writerow([bar, '0', 'C', lk, num + ('7' if ct == 'Mm7' else ''), num, ct, root, root, '', '', cad, ph])
    return path


def _labels(path, offset=False):
    """正解と同じラベルの表(外部の手法の結果の入口の形)"""
    with open(path, 'w') as fp:
        fp.write(('offset' if offset else 'bar\tbeat') + '\tkey\troman\tcadence\tphrase\n')
        for bar, key, _, num, ct, _, cad, ph in TRUTH:
            pos = str((bar - 1) * 4) if offset else f'{bar}\t1'
            fp.write(f"{pos}\t{key}\t{num}{'7' if ct == 'Mm7' else ''}\t{cad}\t{ph}\n")
    return path


def test_labels_to_tsv_and_compare(cm, mt, tmp_path):
    xml = _xml(str(tmp_path / 'piece.xml'), PIECE, ENDS)
    dcml = _dcml(str(tmp_path / 'piece.harmonies.tsv'))
    for offset in (False, True):
        h = mt.rows_to_harmony(mt.read_labels(_labels(str(tmp_path / f'labels{offset}.tsv'), offset)), xml)
        out = mt.method_path('ext', xml, str(tmp_path / f'methods{offset}'))
        mt.write(h, out, 'ext', '検査')
        assert '# 手法: ext' in open(out, encoding='utf-8').read()
        r = cm.evaluate_file(out, xml, dcml, None)
        n = r['cnt']['n']
        assert r['cnt']['key'] == r['cnt']['root'] == r['cnt']['roman'] == n
        assert r['cad'] == dict(gold=5, pred=5, hits=5, same=5)
        assert r['ph'] == dict(gold=4, pred=4, hits=4)


def test_builtin_method_and_no_overwrite_of_edited(cm, mt, tmp_path):
    xml = _xml(str(tmp_path / 'piece.xml'), PIECE, ENDS)
    dcml = _dcml(str(tmp_path / 'piece.harmonies.tsv'))
    out_dir = str(tmp_path / 'methods')
    mt.main(['auto', xml, '--out', out_dir])
    out = mt.method_path('auto', xml, out_dir)
    tpqn, _, _, measures = musicxml.read(xml)
    h = harmony.read(out, tpqn, measures)
    auto = harmony.analyze(xml)
    assert [s['roman'] for s in h.segs] == [s['roman'] for s in auto.segs]
    r = cm.evaluate_file(out, xml, dcml, None)
    assert r['cnt']['key'] / r['cnt']['n'] > 0.9 and r['cnt']['roman'] / r['cnt']['n'] > 0.8
    assert r['cad']['hits'] >= 3
    # 人が直したファイルは書き直さない
    text = open(out, encoding='utf-8').read().replace('\tV7\t', '\tV\t', 1)
    open(out, 'w', encoding='utf-8').write(text)
    mt.main(['auto', xml, '--out', out_dir])
    assert open(out, encoding='utf-8').read() == text
    # 比べるスクリプトの全体(PIECES の代わりに 1 曲)
    tsv = str(tmp_path / 'cmp.tsv')
    cm.PIECES = {'piece': (os.path.basename(xml), 'repo', 'piece', None)}
    os.makedirs(tmp_path / 'dcml' / 'repo' / 'harmonies')
    _dcml(str(tmp_path / 'dcml' / 'repo' / 'harmonies' / 'piece.harmonies.tsv'))
    assert cm.main(['--dir', out_dir, '--dcml', str(tmp_path / 'dcml'), '--data', str(tmp_path), '--tsv', tsv]) == 0
    lines = open(tsv, encoding='utf-8').read().splitlines()
    assert lines[1].startswith('auto\tpiece') and any(x.startswith('auto\tTEST 合計') for x in lines)
    assert cm.main(['--dir', out_dir, '--dcml', str(tmp_path / 'dcml'), '--data', str(tmp_path), '--tsv', tsv]) == 1   # 上書きしない
