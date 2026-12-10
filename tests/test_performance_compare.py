"""演奏の分析アプリの重ね描き・分析の画面のデータ(T43)の検査。PEDB の場所・表は検査の中で作る(PEDB がなくても通る)"""
import http.client
import json
import math
import os
import shutil
import threading
import urllib.parse
from http.server import ThreadingHTTPServer

import pytest

from performance_analysis import note_table
from performance_analysis.app import compare, data, server
from test_performance_app import SCALE, _xml


def _rows(perf, late_beat=None, stretch_at=None):
    """4/4 で 4 小節、四分音符 13 音の表。120 BPM。stretch_at の拍の前の間隔だけ 2 割伸ばす。late_beat の音は 40ms 遅らせる"""
    rows, t = [], 1.0
    for i, p in enumerate(SCALE):
        if stretch_at is not None and i == stretch_at:
            t += 0.1
        on = t + (0.04 if i == late_beat else 0)
        rows.append(dict(performance=perf, note_id=f'P1-{i // 4 + 1}-{i % 4 + 1}', bar=i // 4 + 1, beat=float(i), staff=1, voice=1, pitch=p,
                         dur_beats=1.0, ornament='', melody=1, chord_role='single', chord_size=1, status='ok', n_perf_notes=1, onset=on,
                         offset=on + 0.4, velocity=60 + i, velocity_z=(i - 6) / 4, local_tempo_bpm=120.0,
                         timing_dev_ms=(on - t) * 1000 + (0.0 if i != 5 else 7.0), event_dev_ms=0.0, chord_async_ms=(on - t) * 1000,
                         cadence='PAC' if i == 8 else '', phrase_pos=0 if i in (0, 8) else 0.5,
                         beats_from_phrase_start=float(i if i < 8 else i - 8), beats_to_phrase_end=float(8 - i if i < 8 else 16 - i),
                         function='T' if i < 8 else 'D'))
        t += 0.5
    return rows


@pytest.fixture
def env(tmp_path):
    """PEDB 風の場所(曲 demo-1 の 3 演奏。p2 は楽譜の版が違い 1 音の音高が違う)と、表の置き場所"""
    root, tables = tmp_path / 'pedb', tmp_path / 'tables'
    tables.mkdir()
    xml = _xml(str(tmp_path / 'demo.xml'))
    for name, ver, kw in [('demo-o-p1', 'demo.xml', dict(stretch_at=9)), ('demo-s-p1', 'demo.xml', dict(late_beat=4)),
                          ('demo-o-p2', 'demo-p2.xml', dict())]:
        d = root / name
        d.mkdir(parents=True)
        shutil.copy(xml, d / ver)
        rows = _rows(name, **kw)
        if ver != 'demo.xml':
            rows[3]['pitch'] = 99                      # 版の違い: 基準の楽譜と音高が合わない音
        note_table.write_rows(str(tables / f'{name}.csv'), rows)
    return dict(root=str(root), tables=str(tables), tmp=tmp_path)


def test_伸び縮みの定義():
    rows = _rows('x', stretch_at=9)
    st = note_table.ioi_stretch(rows)
    # 9 番目の音の前の間隔だけ 0.5 -> 0.6 秒。局所テンポは 120 BPM のままなので +100 × ln(1.2) ≒ +18.2
    assert abs(st[9.0] - 100 * math.log(1.2)) < 1e-6
    assert all(abs(v) < 1e-6 for b, v in st.items() if b != 9.0)
    assert 0.0 not in st and 12.0 not in st            # 最初と最後の出来事は含めない


def test_重ね描きのデータ(env):
    c = compare.Compare(env['root'], env['tables'], None, None, None)
    assert [p['name'] for p in c.pieces()['demo']] == ['demo-o-p1', 'demo-o-p2', 'demo-s-p1']
    o = c.overlay('demo')
    assert o['ref'] == 'demo.xml' and o['beats'] == [float(i) for i in range(13)]
    by = {p['name']: p for p in o['performances']}
    assert by['demo-o-p1']['player'] == 'p1' and by['demo-o-p1']['interp'] == 'o' and by['demo-s-p1']['interp'] == 's'
    # 版が違う演奏の音高の合わない 1 音は除く(その拍は欠ける)
    assert by['demo-o-p2']['excluded'] == 1 and by['demo-o-p1']['excluded'] == 0 and o['excluded'] == 1
    assert by['demo-o-p2']['tempo'][3] is None and by['demo-o-p1']['tempo'][3] == 120.0
    # 伸び縮み・ずれ・強さ
    assert abs(by['demo-o-p1']['stretch'][9] - 100 * math.log(1.2)) < 1e-2
    assert by['demo-s-p1']['dev'][4] > 30 and abs(by['demo-o-p1']['dev'][4]) < 1
    assert by['demo-o-p1']['vz'][10] == pytest.approx(1.0) and abs(by['demo-o-p1']['tempo_rel'][5]) < 1e-6
    # 楽譜の構造: 小節の頭・終止・句の頭
    assert [m['q'] for m in o['bars']] == [0.0, 4.0, 8.0, 12.0]
    assert o['cadences'] == [dict(q=8.0, type='PAC')] and o['phrases'] == [0.0, 8.0]
    with pytest.raises(ValueError):
        c.overlay('nothing')


def test_分析のデータ(env):
    c = compare.Compare(env['root'], env['tables'], None, None, None)
    a = c.analysis('demo')
    assert set(a['groups']) == {'cadence', 'phrase', 'bar', 'chord', 'function'}
    # 機能: T が 8 音(拍 0〜7)、D が 5 音(拍 8〜12)。ずれ(dev)の箱は演奏ごと
    f = a['stats']['function']['dev']
    assert f['T']['demo-o-p1']['n'] == 8 and f['D']['demo-o-p1']['n'] == 5
    assert f['T']['demo-s-p1']['hi'] >= f['T']['demo-s-p1']['q3'] >= f['T']['demo-s-p1']['med'] >= f['T']['demo-s-p1']['q1'] >= f['T']['demo-s-p1']['lo']
    # 版違いの演奏は除いた音の分だけ少ない
    assert a['stats']['function']['dev']['T']['demo-o-p2']['n'] == 7
    # 小節の頭・拍の頭
    assert a['stats']['bar']['dev']['小節の頭']['demo-o-p1']['n'] == 4
    # 終止のまわり: 曲末(最後の出来事から 4 拍以内)の終止だけなので、区分は空(PAC は拍 8 で最後の拍 12 から 4 拍)
    assert a['stats']['cadence']['dev']['到着'] == {}
    assert a['stats']['chord']['vz']['単音']['demo-o-p1']['n'] == 13
    # 区分ごとの値(伸び縮みは出来事ごと。同じ拍は 1 つ)
    assert a['stats']['function']['stretch']['D']['demo-o-p1']['n'] <= 5
    # IDyOM の結果がなければ点なし
    assert a['idyom']['available'] is False and 'IDyOM' in a['idyom']['reason'] and a['idyom']['models'] == []


def test_終止のまわりの区分():
    cads = [20.0, 60.0]
    assert [compare.cad_bin(b, cads) for b in (20.0, 19.5, 18.5, 17.0, 13.0, 21.0, 22.0, 23.5, 40.0)] == \
        ['到着', '前1', '前2', '前4', '前8', '後1', '後2', '後4', '遠い']
    assert compare.cad_bin(40.0, [20.0, 41.0]) == '前1'
    # 前の終止にも次の終止にも近い所は近い方
    assert compare.cad_bin(21.5, [20.0, 24.0]) == '後2'


def test_箱ひげ():
    b = compare.box([1, 2, 3, 4, 5, 100])
    assert b['n'] == 6 and b['out'] == 1 and b['hi'] == 5 and b['lo'] == 1 and b['q1'] < b['med'] < b['q3']


def test_回帰の結果とIC(env):
    """T52 の回帰の結果(regress.json)と楽譜の IC があれば、分析の画面のデータに入る"""
    work = env['tmp'] / 'perfidyom'
    work.mkdir()
    reg = dict(created='2026-12-10T00:00:00', desc={}, models=[
        dict(label='P1 melody', y='timing_dev_ms', x='ic', all=dict(coef=0.8, lo=0.3, hi=1.3, n=10, clusters=3),
             per_piece=dict(demo=dict(coef=0.5, lo=-0.5, hi=1.5, n=5))),
        dict(label='P3 和声(位置なし)', y='tempo_rel', x='harmony_ic_s', all=dict(coef=0.1, lo=0, hi=1, n=3, clusters=1), per_piece={})])
    (work / 'regress.json').write_text(json.dumps(reg))
    c = compare.Compare(env['root'], env['tables'], None, None, str(work))
    r = c.analysis('demo')['idyom']
    assert [m['label'] for m in r['models']] == ['P1 melody'] and r['regress']['created'].startswith('2026-12-10')
    # 楽譜の IC の列を入れた行から点ができる(rows のキャッシュに入れて確かめる)
    rows = c.rows('demo-o-p1')
    for k, rr in enumerate(rows):
        rr['idyom_melody_ic'], rr['idyom_melody_entropy'] = 1.0 + k, 2.0
    perfs, _ = c.collect('demo')
    rel = c.idyom_relation('demo', perfs)
    assert rel['available'] and rel['points']['bass'] == []
    pts = [p for p in rel['points']['melody'] if p[4] == perfs.index(next(q for q in perfs if q['name'] == 'demo-o-p1'))]
    assert len(pts) == 12 and pts[0][0] == 1.0 and pts[0][6] == 2.0      # 最後の拍は除く


class Srv:
    def __init__(self, app):
        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), server.make_handler(app, extra_hosts=('127.0.0.1',)))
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


def test_API(env):
    s = Srv(server.App(env['root'], str(env['tmp'] / 'projects'), str(env['tmp'] / 'analysis'), tables=env['tables'],
                       perf_idyom=str(env['tmp'] / 'none')))
    try:
        status, j = s.get('/api/pieces')
        assert status == 200 and list(j['pieces']) == ['demo'] and all(p['table'] for p in j['pieces']['demo'])
        status, o = s.get('/api/overlay', dict(piece='demo'))
        assert status == 200 and len(o['performances']) == 3 and len(o['beats']) == 13
        status, a = s.get('/api/analysis', dict(piece='demo'))
        assert status == 200 and a['idyom']['available'] is False
        status, e = s.get('/api/overlay', dict(piece='nothing'))
        assert status == 400 and '表' in e['error']
        status, e = s.get('/api/analysis', dict(piece='demo'), host='evil.example')
        assert status == 403
        # 画面の部品: 静的ファイルが配られ、タブと段が入っている
        status, raw = s.get('/compare.js')
        assert status == 200 and b'ovRender' in raw
        status, raw = s.get('/')
        assert b'data-tab="overlay"' in raw and b'id="graph-ic"' in raw and b'id="an-box"' in raw
    finally:
        s.close()


def test_演奏の分析のデータに伸び縮みと演奏のIC(env, tmp_path):
    """タイムラインのデータ(data.build)の楽譜の音に stretch、T52 の演奏のリズムの IC(あれば)が入る"""
    from music_io import idyom as mi
    pdir = tmp_path / 'pi'
    pdir.mkdir()
    ids = [f'P1-{i // 4 + 1}-{i % 4 + 1}' for i in range(13)]
    rows = [dict(event=k + 1, onset=float(k), dur=0, pitch=2, label='', note_ids=(i,), new_ids=(i,), phrase=0, ic=1.5 + k, entropy=2.0,
                 probability=0.1) for k, i in enumerate(ids)]
    mi.write_result(str(pdir / 'demo-o-p1.melody_rhythm_perf_ltm.tsv'), rows, {'演奏': 'x', '流れ': 'melody_rhythm_perf'})
    s = data.perf_idyom_series('demo-o-p1', str(pdir))
    assert s['available'] and list(s['series']) == ['melody_rhythm_perf']
    assert s['series']['melody_rhythm_perf']['pts'][0] == [ids[0], 1.5] and len(s['series']['melody_rhythm_perf']['pts']) == 13
    assert not data.perf_idyom_series('demo-o-p1', str(tmp_path / 'nothing'))['available']
    assert not data.perf_idyom_series('other-o-p1', str(pdir))['available']
