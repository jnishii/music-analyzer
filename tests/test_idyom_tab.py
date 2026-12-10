"""IDyOM のタブと音符ごとの表の列(T50)の検査

結果のファイルの置き場所の探し方(サブフォルダ・組)、結果の行から楽譜の音符への対応(音符 ID・タイで落ちた音符の onset での補い・
時刻での割り当て)、note_table の idyom_* の列(結果がなければ空)、楽曲分析アプリの /api/idyom、演奏の分析アプリのデータ。
IDyOM がなくても通る(結果のファイルは検査の中で作る)。
"""
import http.client
import json
import os
import threading
import urllib.parse
from http.server import ThreadingHTTPServer

import pytest

from music_io import idyom as mi
from music_io import musicxml
from performance_analysis import note_table
from score_analysis.app import server
from test_harmony import ENDS, PIECE, _xml

META = {'楽譜': 'piece.xml', '流れ': 'test', 'IDyOM': '試験', '学習データ': '試験用'}


@pytest.fixture
def xml(tmp_path):
    return _xml(str(tmp_path / 'piece.xml'), PIECE, ENDS)


def _notes(xml):
    tp, notes, _, _ = musicxml.read(xml)
    return tp, notes


def _write(path, rows, meta=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    mi.write_result(path, rows, dict(meta or META))


def _melody_rows(xml):
    """旋律(上段の最高音)の出来事: 全部の chord の音符のうち staff 1 の最高音を 1 つずつ。IC は小節番号に比例"""
    tp, notes = _notes(xml)
    by = {}
    for i, n in notes.items():
        if n['staff'] == 1 and n['voice'] == 2 and n['pitch'] is not None:
            by.setdefault(n['stime'], []).append((i, n))
    rows = []
    for k, t in enumerate(sorted(by), 1):
        i, n = by[t][0]
        rows.append(dict(event=k, onset=t / tp, dur=n['dur_ticks'] / tp, pitch=n['pitch'], label='', note_ids=(i,), new_ids=(i,), phrase=0,
                         ic=0.1 * int(n['bar']) + 0.01 * k, entropy=2.0, probability=0.5))
    return rows


def _chord_rows(xml):
    """和音の流れ: 小節ごとに 1 つ(音符 ID は小節の最初の音符だけ。位置から補うのは onset)。IC は小節番号"""
    tp, notes = _notes(xml)
    rows = []
    for k in range(1, len(PIECE) + 1):
        ids = tuple(i for i, n in notes.items() if int(n['bar']) == k)
        rows.append(dict(event=k, onset=(k - 1) * 4.0, dur=4.0, pitch=k, label=f'c{k}', note_ids=ids[:1], new_ids=ids[:1], phrase=0,
                         ic=float(k), entropy=1.0, probability=0.1))
    return rows


def test_結果の置き場所をサブフォルダまで探す(tmp_path):
    d = tmp_path / 'idyom'
    for sub, name in [('bcmcl', 'a.melody.tsv'), ('bcmcl', 'a.bass.tsv'), ('bcmcl', 'ab.melody.tsv'), ('pedb', 'a.melody.tsv'),
                      ('', 'a.chord_d_rel.tsv'), ('bcmcl', 'a.melody.tsv.bak'), ('bcmcl', 'a.b.c.tsv')]:
        os.makedirs(d / sub, exist_ok=True)
        (d / sub / name).write_text('x')
    r = mi.find_results(str(d), 'a')
    assert [(x['set'], sorted(x['streams'])) for x in r] == [('', ['chord_d_rel']), ('bcmcl', ['bass', 'melody']), ('pedb', ['melody'])]
    assert mi.find_results(str(d), 'ない') == [] and mi.find_results(str(tmp_path / 'nai'), 'a') == []
    assert mi.stream_order(['zeta', 'chord_a', 'bass', 'melody']) == ['melody', 'bass', 'chord_a', 'zeta']


def test_出来事の位置_ID_が分からない行は_onset_で補う(xml):
    tp, notes = _notes(xml)
    rows = _chord_rows(xml)
    # 3 小節目の行は、楽譜にない音符 ID(タイでつながって落ちた音符)。onset は楽譜の位置と 1 拍ずれる(弱起の空白など)ので、
    # 分かる行の中央値のずれで補う
    for r in rows:
        r['onset'] += 1.0
    rows[2]['note_ids'] = rows[2]['new_ids'] = ('P9-3-9',)
    ev = mi.event_spans(rows, mi.note_positions(notes, tp))
    assert len(ev) == len(PIECE)
    assert [e['q'] for e in ev] == [4.0 * k for k in range(len(PIECE))]   # 補った行も 8.0
    assert ev[2]['end'] == 12.0 and ev[2]['ids'] == ('P9-3-9',)
    # 位置が分からず onset もない行は飛ばす
    rows[3]['note_ids'] = rows[3]['new_ids'] = ('P9-4-9',)
    rows[3]['onset'] = None
    assert len(mi.event_spans(rows, mi.note_positions(notes, tp))) == len(PIECE) - 1


def test_音符への割り当て(xml):
    tp, notes = _notes(xml)
    nq = mi.note_positions(notes, tp)
    mel = _melody_rows(xml)
    by_id = mi.values_by_note(mel, nq, by_id=True)
    assert set(by_id) == {r['note_ids'][0] for r in mel}            # 出来事の音符だけ(内声・低音には付かない)
    assert abs(by_id[mel[0]['note_ids'][0]][0] - mel[0]['ic']) < 1e-9
    by_time = mi.values_by_note(_chord_rows(xml), nq, by_id=False)
    # 小節 k の発音の位置を含む出来事(小節ごとの和音)の値 = k。全部の音符に付く
    assert len(by_time) == len([i for i in notes if notes[i]['pitch'] is not None])
    assert all(by_time[i][0] == float(int(notes[i]['bar'])) for i in by_time)


def test_note_columns(xml, tmp_path):
    d = str(tmp_path / 'idyom')
    assert mi.note_columns(d, xml) == {}                              # 結果がなければ空
    _write(os.path.join(d, 'set1', 'piece.melody.tsv'), _melody_rows(xml))
    _write(os.path.join(d, 'set1', 'piece.chord_d_rel.tsv'), _chord_rows(xml))
    _write(os.path.join(d, 'set1', 'piece.chord_a.tsv'), [dict(r, ic=99.0) for r in _chord_rows(xml)])
    with open(os.path.join(d, 'set1', 'piece.bass.tsv'), 'w') as f:    # 読めないファイルは飛ばす
        f.write('x\n')
    cols = mi.note_columns(d, xml)
    tp, notes = _notes(xml)
    mel = _melody_rows(xml)
    i0 = mel[0]['note_ids'][0]
    assert set(cols[i0]) == {'idyom_melody_ic', 'idyom_melody_entropy', 'idyom_harmony_ic', 'idyom_harmony_entropy'}   # バスは読めないので付かない
    assert cols[i0]['idyom_melody_entropy'] == 2.0 and cols[i0]['idyom_harmony_ic'] == 1.0   # 1 小節目の和音
    inner = next(i for i, n in notes.items() if n['staff'] == 1 and n['voice'] != 2 and n['bar'] == 5)
    assert 'idyom_melody_ic' not in cols[inner] and cols[inner]['idyom_harmony_ic'] == 5.0     # 旋律でない音には旋律の列がない
    # 和声の流れを替えられる(既定は chord_d_rel)。ない流れなら和声の列は付かない
    assert mi.note_columns(d, xml, harmony_stream='chord_a')[i0]['idyom_harmony_ic'] == 99.0
    assert 'idyom_harmony_ic' not in mi.note_columns(d, xml, harmony_stream='chord_b')[i0]
    assert mi.note_columns(d, xml, set_name='ない組') == {}


def test_note_table_の列(xml, tmp_path):
    assert all(c in note_table.COLS for c in mi.IDYOM_COLS)
    assert note_table.COLS[-len(mi.IDYOM_COLS):] == mi.IDYOM_COLS and mi.IDYOM_COLS[0] == 'idyom_melody_ic'
    tp, notes = _notes(xml)
    rows = [dict(note_id=i) for i in notes]
    d = str(tmp_path / 'idyom')
    note_table.add_idyom(rows, xml, d)                               # 結果がなければ何も足さない(列は空)
    assert not any('idyom_melody_ic' in r for r in rows)
    _write(os.path.join(d, 'piece.melody.tsv'), _melody_rows(xml))   # 直下に置いてもよい
    rows = note_table.add_idyom([dict(note_id=i) for i in notes], xml, d)
    have = [r for r in rows if 'idyom_melody_ic' in r]
    assert len(have) == len(_melody_rows(xml)) and all('idyom_bass_ic' not in r for r in rows)
    line = note_table.fmt(None), note_table.fmt(have[0]['idyom_melody_ic'])
    assert line[0] == '' and line[1] != ''


# ---- 楽曲分析アプリの API

class Client:
    def __init__(self, httpd):
        self.port = httpd.server_address[1]

    def api(self, path, **q):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=30)
        c.request('GET', path + ('?' + urllib.parse.urlencode(q) if q else ''))
        r = c.getresponse()
        out = r.status, json.loads(r.read())
        c.close()
        return out


@pytest.fixture
def app_env(tmp_path):
    data = tmp_path / 'data' / 'piece-o-p1'
    data.mkdir(parents=True)
    x = _xml(str(data / 'piece.xml'), PIECE, ENDS)
    app = server.App(data=str(tmp_path / 'data'), dir=str(tmp_path), analysis_dir=str(tmp_path / 'analysis'),
                     expert_dir=str(tmp_path / 'analysis'), chord_model=False)
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), server.make_handler(app, extra_hosts=('127.0.0.1',)))
    threading.Thread(target=httpd.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True).start()
    yield dict(client=Client(httpd), xml=x, idyom=os.path.join(str(tmp_path / 'analysis'), 'idyom'))
    httpd.shutdown()
    httpd.server_close()


def test_API_まだ解析していない(app_env):
    st, r = app_env['client'].api('/api/idyom', score='pedb:piece-o-p1')
    assert st == 200 and r['available'] is False and r['sets'] == [] and r['streams'] == {} and r['files'] == []


def test_API_流れと組(app_env):
    x, d = app_env['xml'], app_env['idyom']
    _write(os.path.join(d, 'bcmcl', 'piece.melody.tsv'), _melody_rows(x), dict(META, モデル='ltm'))
    _write(os.path.join(d, 'bcmcl', 'piece.chord_d_rel.tsv'), _chord_rows(x))
    with open(os.path.join(d, 'bcmcl', 'piece.bass.tsv'), 'w') as f:
        f.write('x\n')
    _write(os.path.join(d, 'pedb', 'piece.melody.tsv'), _melody_rows(x)[:5])
    c = app_env['client']
    st, r = c.api('/api/idyom', score='pedb:piece-o-p1')
    assert st == 200 and r['available'] and r['set'] == 'bcmcl'
    assert [(s['set'], s['streams']) for s in r['sets']] == [('bcmcl', ['melody', 'bass', 'chord_d_rel']), ('pedb', ['melody'])]
    mel, ch = r['streams']['melody'], r['streams']['chord_d_rel']
    assert 'error' in r['streams']['bass']                              # 読めない流れはその流れだけ error
    assert mel['meta']['モデル'] == 'ltm' and mel['n'] == len(_melody_rows(x)) and mel['skipped'] == 0
    q, end, ic, ent, ph, label = mel['events'][0]
    assert q == 0.0 and end == 0.5 and abs(ic - 0.11) < 1e-6 and ent == 2.0 and label == ''   # 八分音符(0.5 拍)
    assert [e[0] for e in ch['events']] == [4.0 * k for k in range(len(PIECE))] and ch['events'][3][5] == 'c4'
    assert abs(mel['mean_ic'] - sum(e[2] for e in mel['events']) / mel['n']) < 1e-9
    assert len(mel['notes']) == mel['n'] and len(ch['notes']) > mel['n']   # 色分け用: 旋律は出来事の音符、和音は小節の全音符
    st, r = c.api('/api/idyom', score='pedb:piece-o-p1', set='pedb')
    assert r['set'] == 'pedb' and list(r['streams']) == ['melody'] and r['streams']['melody']['n'] == 5


# ---- 演奏の分析アプリのデータ

def test_演奏の分析アプリのデータ(tmp_path):
    import test_performance_app as tpa
    from performance_analysis.app import data
    x = tpa._xml(str(tmp_path / 'scale.xml'))
    mid = tpa._midi(str(tmp_path / 'scale.mid'))
    tp, notes = _notes(x)
    rows = [dict(event=k, onset=n['stime'] / tp, dur=n['dur_ticks'] / tp, pitch=n['pitch'], label='', note_ids=(i,), new_ids=(i,), phrase=0,
                 ic=1.0 + k, entropy=2.0, probability=0.5) for k, (i, n) in enumerate(sorted(notes.items(), key=lambda kv: kv[1]['stime']), 1)]
    spec = data.resolve('file', '/nonexistent', None, mid, x)
    d = data.build(spec, str(tmp_path / 'analysis'))
    assert d['idyom']['available'] is False and all('melody' not in n['idyom'] for n in d['score_notes'])   # 結果がなければ出さない
    assert d['idyom']['harmony_stream'] == 'chord_d_rel'
    _write(os.path.join(str(tmp_path / 'analysis'), 'idyom', 'pedb', 'scale.melody.tsv'), rows)
    d = data.build(spec, str(tmp_path / 'analysis'))
    assert d['idyom']['available'] and d['idyom']['set'] == 'pedb' and d['idyom']['streams'] == ['melody']
    assert d['idyom']['meta']['IDyOM'] == '試験'
    got = [n for n in d['score_notes'] if 'melody' in n['idyom']]
    assert len(got) == 13 and all(len(n['idyom']['melody']) == 2 for n in got)
    assert sorted(n['idyom']['melody'][0] for n in got) == [2.0 + k for k in range(13)]
