"""演奏の分析アプリ(performance_analysis/app)のサーバーの検査。楽譜と MIDI は検査の中で作る"""
import http.client
import importlib.util
import json
import os
import threading
import urllib.parse
from http.server import ThreadingHTTPServer

import numpy as np
import pytest

from music_io import midi
from performance_analysis.app import data, server

# 4/4 で 4 小節、四分音符の上行(C4 から)。最後の小節は全音符
SCALE = [60, 62, 64, 65, 67, 69, 71, 72, 71, 69, 67, 65, 64]


def _xml(path):
    ms = []
    for k in range(4):
        attr = ('<attributes><divisions>1</divisions><key><fifths>0</fifths></key><time><beats>4</beats>'
                '<beat-type>4</beat-type></time><clef><sign>G</sign><line>2</line></clef></attributes>') if k == 0 else ''
        ps = SCALE[4 * k:4 * k + 4] if k < 3 else [SCALE[12]]
        dur, typ = (1, 'quarter') if k < 3 else (4, 'whole')
        body = ''.join(f'<note><pitch><step>{"CCDDEFFGGAAB"[p % 12]}</step>{"<alter>1</alter>" if p % 12 in (1, 3, 6, 8, 10) else ""}'
                       f'<octave>{p // 12 - 1}</octave></pitch><duration>{dur}</duration><type>{typ}</type></note>' for p in ps)
        ms.append(f'<measure number="{k + 1}">{attr}{body}</measure>')
    with open(path, 'w') as f:
        f.write('<?xml version="1.0"?><score-partwise><part-list><score-part id="P1"><part-name/></score-part></part-list>'
                '<part id="P1">' + ''.join(ms) + '</part></score-partwise>')
    return path


def _midi(path, late=()):
    """0.5 秒ごと(120 BPM)に弾く。late の番号の音だけ 40ms 遅らせ、9 番目の音は弾かない。楽譜にない音を 1 つ足す"""
    notes = []
    for i, p in enumerate(SCALE):
        if i == 9:
            continue
        on = 1.0 + 0.5 * i + (0.04 if i in late else 0)
        notes.append((on, on + (1.9 if i == 12 else 0.45), p, 60 + i))
    notes.append((3.2, 3.4, 90, 30))
    midi.write_midi(path, sorted(notes))
    return path


TSV = """bar\tbeat\tkey\troman\tfunction\tcadence\tphrase
1\t1\tC\tI\t\t\t{
2\t1\t\tV\t\t\t
3\t1\t\tV7\t\t\t{
4\t1\t\tI\t\tPAC\t
"""


@pytest.fixture
def files(tmp_path):
    d = tmp_path / 'in'
    d.mkdir()
    xml = _xml(str(d / 'scale.xml'))
    mid = _midi(str(d / 'scale.mid'), late={4})
    return dict(xml=xml, mid=mid, analysis=str(tmp_path / 'analysis'), projects=str(tmp_path / 'projects'))


class Srv:
    def __init__(self, app, extra_hosts=('127.0.0.1',)):
        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), server.make_handler(app, extra_hosts=extra_hosts))
        threading.Thread(target=self.httpd.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True).start()

    def get(self, path, q=None, host=None):
        c = http.client.HTTPConnection('127.0.0.1', self.httpd.server_address[1], timeout=60)
        c.request('GET', path + ('?' + urllib.parse.urlencode(q) if q else ''), headers={'Host': host} if host else {})
        r = c.getresponse()
        raw = r.read()
        return r.status, (json.loads(raw) if r.getheader('Content-Type', '').startswith('application/json') else raw)

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture
def srv(files, tmp_path):
    s = Srv(server.App(str(tmp_path / 'nopedb'), files['projects'], files['analysis']))
    yield s
    s.close()


def _verovio():
    # 読み込みはしない(Verovio は最初に読み込んだスレッドでしか正しく動かないので、描画のスレッドより先に読まない)
    return importlib.util.find_spec('verovio') is not None


def test_予測の発音とずれ(files):
    spec = data.resolve('file', '/nonexistent', None, files['mid'], files['xml'])
    d = data.build(spec)
    by = {s['q']: s for s in d['score_notes']}
    assert len(d['score_notes']) == 13
    # 弾かなかった音(10 番目、拍位置 9)は missing で、予測の発音は前後の間(5.5 秒の付近)
    assert by[9.0]['status'] == 'missing' and by[9.0]['on'] is None
    assert abs(by[9.0]['pred'] - 5.5) < 0.05
    # 遅らせた音(拍位置 4)は、ずれが正で、ほかの音より大きい
    devs = {q: s['dev'] for q, s in by.items() if s['dev'] is not None}
    assert devs[4.0] > 15 and devs[4.0] == max(devs.values())
    # 予測 + ずれ = 実際の発音
    s = by[4.0]
    assert abs(s['pred'] + s['dev'] / 1000 - s['on']) < 2e-3
    # 局所テンポは 120 BPM の付近
    assert all(abs(b - 120) < 10 for _, _, b in d['tempo'])
    # 小節の時刻は曲線から(1 小節 = 4 拍 ≈ 2 秒)
    assert [m['n'] for m in d['measures']] == ['1', '2', '3', '4']
    assert abs((d['measures'][1]['t0'] - d['measures'][0]['t0']) - 2.0) < 0.1
    # 楽譜にない音(音高 90)は sid なし
    assert [n for n in d['notes'] if n['pitch'] == 90][0]['sid'] is None
    # 音の間の伸び縮み(T43): 120 BPM の等間隔なので、遅らせた音の前後を除いて 0 の付近(最初と最後の出来事は None)
    assert all('stretch' in s for s in d['score_notes']) and by[0.0]['stretch'] is None
    assert d['perf_idyom']['available'] is False
    # 楽曲分析の TSV がなければ帯なし(自動推定は走らせない)
    assert d['harmony'] is None and 'ありません' in d['harmony_reason']
    # 1段の楽譜の元は、音符に id が付いている
    assert 'id="n-P1-1-1"' in d['strip_xml']


def test_BeatTime_は端の外を延ばす():
    bt = data.BeatTime([0, 1, 2], [1.0, 1.5, 2.0], [0.5, 0.5, 0.5])
    assert np.allclose(bt([-1, 0.5, 3]), [0.5, 1.25, 2.5])


def test_楽曲分析の帯(files):
    os.makedirs(files['analysis'])
    with open(os.path.join(files['analysis'], 'scale.harmony.tsv'), 'w') as f:
        f.write(TSV)
    d = data.build(data.resolve('file', '/nonexistent', None, files['mid'], files['xml']), files['analysis'])
    h = d['harmony']
    assert [s['roman'] for s in h['segs']] == ['I', 'V', 'V7', 'I']
    assert h['phrases'] == [0.0, 8.0] and h['source'] == 'edited'
    assert h['segs'][3]['cadence'] == 'PAC'
    # 音ごとの和音(note_table の列)
    assert [s['roman'] for s in d['score_notes'] if s['q'] == 8.0] == ['V7']


@pytest.mark.skipif(not _verovio(), reason='verovio がない')
def test_API_ファイルの演奏(srv, files):
    q = dict(perf='file', midi=files['mid'], score=files['xml'])
    status, d = srv.get('/api/performance', q)
    assert status == 200, d
    assert '<svg' in d['strip_svg'][:300] and 'n-P1-1-1' in d['strip_svg']
    assert 'strip_xml' not in d and d['audio'] is False
    assert d['summary']['missing'] == 1 and d['summary']['extra'] == 1
    status, d = srv.get('/api/audio', q)
    assert status == 400 and '録音' in d['error']


def test_API_録音を返す(srv, files, tmp_path):
    wav = tmp_path / 'in' / 'scale.wav'
    import wave
    with wave.open(str(wav), 'wb') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000); w.writeframes(b'\0\0' * 800)
    status, raw = srv.get('/api/audio', dict(perf='file', midi=files['mid'], score=files['xml'], audio=str(wav)))
    assert status == 200 and raw[:4] == b'RIFF'
    status, d = srv.get('/api/audio', dict(perf='file', midi=files['mid'], score=files['xml'], audio=files['xml']))
    assert status == 400 and '種類' in d['error']


def test_API_採譜GUIのプロジェクト(srv, files):
    d = os.path.join(files['projects'], 'demo')
    os.makedirs(d)
    status, o = srv.get('/api/options')
    assert status == 200 and o['annotator'] == [] and o['pedb'] == []
    import shutil
    shutil.copy(files['xml'], os.path.join(d, 'score.xml'))
    with open(os.path.join(d, 'score.xml.name'), 'w') as f:
        f.write('scale.xml')
    status, r = srv.get('/api/performance', dict(perf='annotator:demo'))
    assert status == 400 and '保存した MIDI' in r['error']
    shutil.copy(files['mid'], os.path.join(d, 'demo.mid'))
    status, o = srv.get('/api/options')
    assert o['annotator'] == [dict(name='demo', audio=False, score='scale.xml')]
    # 分析の TSV は楽譜の元のファイル名(score.xml.name)で探す
    assert data.analysis_path(data.resolve('annotator:demo', '', files['projects'])).endswith('scale.harmony.tsv')
    status, r = srv.get('/api/performance', dict(perf='annotator:../in'))
    assert status == 400


def test_API_誤った指定(srv):
    for q in [dict(perf='pedb:nothing:match'), dict(perf='pedb:x:foo'), dict(perf='what'),
              dict(perf='file', midi='/nonexistent.mid', score='/nonexistent.xml')]:
        status, r = srv.get('/api/performance', q)
        assert status == 400 and r['error']


@pytest.mark.parametrize('host', ['evil.example', 'evil.example:8767'])
def test_Host_が不正なら403(srv, host):
    for path in ('/', '/api/options', '/api/performance'):
        status, r = srv.get(path, host=host)
        assert status == 403 and 'localhost' in r['error']


def test_静的ファイル(srv):
    status, raw = srv.get('/')
    assert status == 200 and '演奏の分析'.encode() in raw
    status, _ = srv.get('/../server.py')
    assert status == 404
    status, _ = srv.get('/%2e%2e/server.py')
    assert status == 404
