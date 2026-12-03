"""楽譜分析(局所の調・和声・終止・句の頭)の帯の表示(T36、T40 で読むだけに)

楽譜分析そのものは楽曲分析アプリ(score_analysis/app、ポート 8767)が行い、結果は楽譜ごとの TSV
(<分析の置き場所>/<楽譜のファイル名>.harmony.tsv、手法ごとは methods/<手法>/)に置かれる。
ここはそれを music_io/analysis_tsv.py(T38)で読んで画面に渡すだけで、推定は走らせない(score_analysis に依存しない)。
直すのは楽曲分析アプリ。

推定(source)の ID
  shared          分析の TSV: <分析の置き場所>/<楽譜のファイル名>.harmony.tsv
                  (人が直した / 専門家の注釈 / 自動の出力 を中身で見分けて表示する)
  method:<名前>   ほかの手法の結果(T34): <分析の置き場所>/methods/<名前>/<楽譜のファイル名>.harmony.tsv
<分析の置き場所> の既定は analysis_tsv.DEFAULT_DIR(output/score_analysis)。TSV がなければ帯に案内だけを出す。

引き継ぎ: T36 で帯から直した<プロジェクト>/harmony.tsv が残っているプロジェクトでは、画面に案内を出し、
「楽譜ごとの分析に移す」(migrate)で shared の場所へ書き出す(すでにあれば確かめてから置き換え、前のものは .bak)。
プロジェクトの harmony.tsv は消さない
"""
import hashlib
import os
import socket

from music_io import analysis_tsv as tsv
from music_io import files, musicxml

EDITED = 'harmony.tsv'
SOURCE_KIND = {'auto': '自動', 'file': '自動', 'edited': '人が直した', 'expert': '専門家'}
APP_PORT = 8767   # 楽曲分析アプリ(scripts/score/analysis_app.py)の既定のポート


def _sha1_file(path):
    return hashlib.sha1(open(path, 'rb').read()).hexdigest()


def _header(path, key):
    """TSV の頭の注記 '# key: 値' の値(なければ None)"""
    with open(path, encoding='utf-8-sig') as f:
        for line in f:
            if not line.startswith('#'):
                break
            if line.startswith(f'# {key}:'):
                return line.split(':', 1)[1].strip()
    return None


_score_cache = {}


def _score(xml):
    """(tpqn, 音符, 小節)。同じファイル(更新時刻)は覚えておく"""
    k = (xml, os.path.getmtime(xml))
    if k not in _score_cache:
        tpqn, notes, _, measures = musicxml.read(xml)
        _score_cache.clear()
        _score_cache[k] = (tpqn, notes, measures)
    return _score_cache[k]


def score_name(proj):
    """楽譜の元のファイル名(score.xml.name。なければ score.xml)"""
    p = os.path.join(proj, 'score.xml.name')
    return open(p, encoding='utf-8').read().strip() if os.path.exists(p) else 'score.xml'


def shared_path(proj, analysis_dir=None):
    """note_table が読む分析の TSV の場所(楽譜の元のファイル名から)"""
    return os.path.normpath(tsv.default_path(score_name(proj), analysis_dir))


def _methods(proj, analysis_dir):
    root = os.path.normpath(os.path.join(analysis_dir or tsv.DEFAULT_DIR, 'methods'))
    stem = os.path.basename(shared_path(proj, analysis_dir))
    if not os.path.isdir(root):
        return []
    return [(m, os.path.join(root, m, stem)) for m in sorted(os.listdir(root))
            if os.path.isfile(os.path.join(root, m, stem))]


def _legacy_ok(proj):
    """プロジェクトの harmony.tsv(T36 で帯から直したもの)が今の楽譜のものか"""
    p = os.path.join(proj, EDITED)
    return os.path.exists(p) and _header(p, 'score-sha1') == _sha1_file(os.path.join(proj, 'score.xml'))


def sources(proj, analysis_dir=None):
    """選べる推定の一覧 [{id, label, kind, path}](使う順。kind: edited / expert / auto / method / error)"""
    tpqn, _, measures = _score(os.path.join(proj, 'score.xml'))
    out = []
    sp = shared_path(proj, analysis_dir)
    if os.path.exists(sp):
        try:
            h = tsv.read(sp, tpqn, measures)
            out.append(dict(id='shared', kind={'file': 'auto'}.get(h.source, h.source), path=sp,
                            label=f'分析の TSV({SOURCE_KIND.get(h.source, h.source)}、note_table が使う)'))
        except ValueError as e:
            out.append(dict(id='shared', kind='error', path=sp, label=f'分析の TSV(読めません: {e})'))
    for m, p in _methods(proj, analysis_dir):
        out.append(dict(id='method:' + m, label=f'手法: {m}', kind='method', path=p))
    return out   # 並びが使う順: 分析の TSV > ほかの手法


def load(proj, sid, analysis_dir=None):
    """推定 sid の Harmony(TSV を読むだけ)"""
    tpqn, _, measures = _score(os.path.join(proj, 'score.xml'))
    if sid == 'shared':
        path = shared_path(proj, analysis_dir)
    elif sid.startswith('method:'):
        path = dict(_methods(proj, analysis_dir)).get(sid[len('method:'):])
    else:
        path = None
    if not path or not os.path.exists(path):
        raise ValueError(f'推定がありません: {sid}')
    return tsv.read(path, tpqn, measures)   # 句の列のない古い TSV は句が分からない(phrases が None)


def app_running(port=APP_PORT):
    """楽曲分析アプリが起動しているか(同じ計算機のポートに接続できるか)"""
    try:
        with socket.create_connection(('127.0.0.1', port), timeout=0.3):
            return True
    except OSError:
        return False


def legacy(proj, analysis_dir=None):
    """T36 のプロジェクトの harmony.tsv の案内(なければ None)。
    {path, ok(今の楽譜のものか), shared(分析の TSV の場所), shared_exists, same(すでに分析の TSV と同じ内容か)}"""
    p = os.path.join(proj, EDITED)
    if not os.path.exists(p):
        return None
    sp = shared_path(proj, analysis_dir)
    same = os.path.exists(sp) and open(sp, 'rb').read() == open(p, 'rb').read()
    return dict(path=p, ok=_legacy_ok(proj), shared=sp, shared_exists=os.path.exists(sp), same=same)


def _measure_at(measures, q, tpqn):
    """位置 q(四分音符)を含む小節の添字"""
    i = 0
    for k, m in enumerate(measures):
        if m['start'] / tpqn <= q + 1e-9:
            i = k
        else:
            break
    return i


def to_json(h, xml):
    """画面に渡す形。segs: [{q(四分音符), end, mi(小節の添字), bar, beat, key, roman, function, cadence, phrase}]。
    句の頭が和音の途中にあれば、そこで和音を 2 つに分ける(画面とファイルで句の頭を行の頭として扱うため)"""
    tpqn, _, measures = _score(xml)
    ph = sorted({round(p, 6) for p in (h.phrase_starts() or [])})
    segs = []
    for s in h.segs:
        a, b = s['start'] / h.tpqn, s['end'] / h.tpqn
        cuts = [a] + [p for p in ph if a + 1e-6 < p < b - 1e-6] + [b]
        for k, (x, y) in enumerate(zip(cuts, cuts[1:])):
            mi = _measure_at(measures, x, tpqn)
            m = measures[mi]
            segs.append(dict(q=x, end=y, mi=mi, bar=str(m['number']), beat=round(x - m['start'] / tpqn + 1, 4),
                             key=tsv.key_name(*s['key']) if s['key'] else '', roman=s['roman'] or '',
                             function=s['function'] or '', cadence=s['cadence'] if k == 0 else '',
                             phrase=any(abs(p - x) < 1e-6 for p in ph)))
    return dict(segs=segs, phrases=ph, phrase_source=h.phrase_source, source=h.source)


def score_info(xml):
    """小節(四分音符の位置と長さ)と、楽譜の音の始まり [[位置, [音符ID]]](画面で時刻に直すため)"""
    tpqn, notes, measures = _score(xml)
    by_q = {}
    for nid, n in notes.items():
        if n.get('kind', 'chord') == 'chord' and n['pitch'] is not None:
            by_q.setdefault(round(n['stime'] / tpqn, 6), []).append(nid)
    return dict(measures=[dict(n=str(m['number']), q=m['start'] / tpqn, len=m['length'] / tpqn) for m in measures],
                onsets=[[q, ids] for q, ids in sorted(by_q.items())])


def get(proj, sid=None, compare=None, analysis_dir=None):
    """画面の分析の帯の中身: 選べる推定・選んだ推定(と比べる推定)の和音の並び・小節・音の始まり。
    推定がなければ data は None(楽曲分析アプリで分析してもらう)"""
    xml = os.path.join(proj, 'score.xml')
    if not os.path.exists(xml):
        return dict(available=False, reason='楽譜が指定されていません')
    srcs = sources(proj, analysis_dir)
    ids = [s['id'] for s in srcs]
    sid = sid if sid in ids else (ids[0] if ids else None)
    res = dict(available=True, sources=srcs, source=sid, data=None, score_name=score_name(proj),
               shared_path=shared_path(proj, analysis_dir), legacy=legacy(proj, analysis_dir),
               app=dict(port=APP_PORT, running=app_running()), **score_info(xml))
    if sid is not None:
        res['data'] = to_json(load(proj, sid, analysis_dir), xml)
    if sid is not None and compare and compare in ids and compare != sid:
        res.update(compare=compare, compare_data=to_json(load(proj, compare, analysis_dir), xml))
    return res


def migrate(proj, body, analysis_dir=None):
    """プロジェクトの harmony.tsv(T36)を楽譜ごとの分析の TSV(shared_path)へ書き出す。
    すでにあれば overwrite のときだけ置き換え、置き換えるときは前のものを .bak に残す"""
    src = os.path.join(proj, EDITED)
    if not os.path.exists(src):
        raise ValueError('移すプロジェクトの harmony.tsv がありません')
    if not _legacy_ok(proj):
        raise ValueError('プロジェクトの harmony.tsv は今の楽譜のものではありません(楽譜を差し替えた後)。移せません')
    path = shared_path(proj, analysis_dir)
    text = open(src, encoding='utf-8').read()
    if os.path.exists(path):
        if not body.get('overwrite'):
            kind = '人が直したファイル' if tsv.is_edited(path) else '自動の出力'
            raise files.FileExists(path, f'分析の TSV がすでにあります({kind})', suggestion=None)
        files.backup(path)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    files.write_text(path, text, overwrite=True)
    return dict(path=path)
