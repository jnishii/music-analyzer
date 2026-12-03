"""楽譜分析(局所の調・和声・終止・句の頭)の表示と修正(T36)

楽譜分析そのものは score_analysis(harmony.py・phrase.py)が行う。ここは、プロジェクトの楽譜について
「選べる推定」を集めて画面に渡し、画面での修正を人が直した TSV として書く。
TSV の読み書きは music_io/analysis_tsv.py(T38)。score_analysis を使うのは「自動(auto)と専門家の注釈(expert)を
その場で求める」ところだけ(tests/test_dependencies.py の例外。T40 で帯を読むだけにして、なくす)。score_analysis が
なければ(リポジトリを分けた後など)、この 2 つの推定が選べなくなるだけで、TSV の帯と、ほかの機能は動く。

推定(source)の ID
  edited          人の修正(このプロジェクト): <プロジェクト>/harmony.tsv。画面で直すと、ここに書く
  shared          分析の TSV(note_table が読む場所): <分析の置き場所>/<楽譜のファイル名>.harmony.tsv
                  (自動の出力のまま / 人が直した / 専門家の注釈 を中身で見分ける)
  expert          専門家の注釈(T35。harmony.load_or_analyze が source='expert' を返すとき)
  auto            自作の自動分析(score_analysis/harmony.py。その場で求める)
  method:<名前>   ほかの手法の結果(T34): <分析の置き場所>/methods/<名前>/<楽譜のファイル名>.harmony.tsv
最初に出すもの(使う順): 人の修正 > 専門家 > 分析の TSV > 自動。<分析の置き場所> の既定は analysis_tsv.DEFAULT_DIR(output/score_analysis)

プロジェクトの TSV と note_table の関係
  画面の修正はプロジェクトの harmony.tsv に残す(プロジェクトの作業ファイル。書くたびに 1 世代前を .bak に)。
  note_table(目的 3 の分析)は <分析の置き場所>/<楽譜のファイル名>.harmony.tsv を読むので、使うときは
  「書き出す」で そこへ書き出す(export。すでにあれば確かめてから置き換え、人が直したファイルは .bak を残す)。
  harmony.tsv の頭には元の楽譜の SHA-1 を書く。楽譜を差し替えて合わなくなったら、一覧に出さない(次に直すと .bak に退けて作り直す)
"""
import hashlib
import os
import time

from music_io import analysis_tsv as tsv
from music_io import files, musicxml

EDITED = 'harmony.tsv'
SOURCE_KIND = {'auto': '自動', 'file': '自動', 'edited': '人が直した', 'expert': '専門家'}


def harmony_module():
    """score_analysis.harmony(なければ None)"""
    try:
        from score_analysis import harmony
        return harmony
    except ImportError:
        return None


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


def _edited_ok(proj):
    """プロジェクトの harmony.tsv が今の楽譜のものか"""
    p = os.path.join(proj, EDITED)
    return os.path.exists(p) and _header(p, 'score-sha1') == _sha1_file(os.path.join(proj, 'score.xml'))


def sources(proj, analysis_dir=None):
    """選べる推定の一覧 [{id, label, kind, path}](使う順。kind: edited / expert / auto / method)"""
    harmony = harmony_module()
    xml = os.path.join(proj, 'score.xml')
    tpqn, _, measures = _score(xml)
    out = []
    if _edited_ok(proj):
        out.append(dict(id='edited', label='人の修正(このプロジェクト)', kind='edited', path=os.path.join(proj, EDITED)))
    sp = shared_path(proj, analysis_dir)
    shared = None
    if os.path.exists(sp):
        try:
            h = tsv.read(sp, tpqn, measures)
            shared = dict(id='shared', kind={'file': 'auto'}.get(h.source, h.source), path=sp,
                          label=f'分析の TSV({SOURCE_KIND.get(h.source, h.source)}、note_table が使う)')
        except ValueError as e:
            shared = dict(id='shared', kind='error', path=sp, label=f'分析の TSV(読めません: {e})')
    try:   # 専門家の注釈(T35 の load_or_analyze が返すとき。分析の TSV がない場合。推定の側(score_analysis)があるときだけ)
        if shared is None and harmony is not None:
            h = harmony.load_or_analyze(xml, path=sp)
            if getattr(h, 'source', '') == 'expert':
                out.append(dict(id='expert', label='専門家の注釈', kind='expert', path=getattr(h, 'path', None)))
    except Exception:
        pass
    if shared is not None:
        out.append(shared)
    if harmony is not None:
        out.append(dict(id='auto', label='自動(自作の規則、harmony.py)', kind='auto', path=None))
    for m, p in _methods(proj, analysis_dir):
        out.append(dict(id='method:' + m, label=f'手法: {m}', kind='method', path=p))
    return out   # 並びが使う順: 人の修正 > 専門家 > 分析の TSV > 自動 > ほかの手法


def load(proj, sid, analysis_dir=None):
    """推定 sid の Harmony"""
    harmony = harmony_module()
    xml = os.path.join(proj, 'score.xml')
    tpqn, _, measures = _score(xml)
    if sid in ('auto', 'expert') and harmony is None:
        raise ValueError(f'楽譜分析(score_analysis)がないので使えません: {sid}')
    if sid == 'auto':
        return harmony.analyze(xml)
    if sid == 'edited':
        if not _edited_ok(proj):
            raise ValueError('このプロジェクトの楽譜の人の修正がありません')
        return tsv.read(os.path.join(proj, EDITED), tpqn, measures)
    if sid == 'expert':
        return harmony.load_or_analyze(xml, path=shared_path(proj, analysis_dir))
    if sid == 'shared':
        path = shared_path(proj, analysis_dir)
    elif sid.startswith('method:'):
        path = dict(_methods(proj, analysis_dir)).get(sid[len('method:'):])
    else:
        path = None
    if not path or not os.path.exists(path):
        raise ValueError(f'推定がありません: {sid}')
    h = tsv.read(path, tpqn, measures)
    if h.phrases is None and harmony is not None:   # 句の列のない古い形: 句は自動分析で補う(load_or_analyze と同じ)
        auto = harmony.analyze(xml)
        h.phrases = sorted(round(t * h.tpqn / auto.tpqn) for t in auto.phrases)
        h.phrase_source = 'auto'
    return h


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
    """画面の分析の帯の中身: 選べる推定・選んだ推定(と比べる推定)の和音の並び・小節・音の始まり"""
    xml = os.path.join(proj, 'score.xml')
    if not os.path.exists(xml):
        return dict(available=False, reason='楽譜が指定されていません')
    srcs = sources(proj, analysis_dir)
    ids = [s['id'] for s in srcs]
    sid = sid if sid in ids else ids[0]
    res = dict(available=True, sources=srcs, source=sid, data=to_json(load(proj, sid, analysis_dir), xml),
               score_name=score_name(proj), shared_path=shared_path(proj, analysis_dir), **score_info(xml))
    if compare and compare in ids and compare != sid:
        res.update(compare=compare, compare_data=to_json(load(proj, compare, analysis_dir), xml))
    ep = os.path.join(proj, EDITED)
    res['edited_mtime'] = os.path.getmtime(ep) if _edited_ok(proj) else None
    return res


def _rows(body, xml):
    """画面の行 [{q, key, roman, function, cadence, phrase}] -> TSV の行(bar・beat。小節番号が重複する楽譜では pos)"""
    tpqn, _, measures = _score(xml)
    count = {}
    for m in measures:
        count[str(m['number'])] = count.get(str(m['number']), 0) + 1
    rows = []
    for k, r in enumerate(sorted(body, key=lambda r: float(r['q'])), 1):
        q = float(r['q'])
        m = measures[_measure_at(measures, q, tpqn)]
        row = dict(key=r.get('key') or '', roman=r.get('roman') or '', function=r.get('function') or '',
                   cadence=r.get('cadence') or '', phrase='{' if r.get('phrase') else '', pos=f'{q:g}', _line=k)
        if count[str(m['number'])] == 1:
            row.update(bar=str(m['number']), beat=f'{q - m["start"] / tpqn + 1:g}')
        rows.append(row)
    return rows


def build_text(proj, rows, base_label=''):
    """画面の行から、人が直した TSV の文字列を作る(読めない値は ValueError)"""
    xml = os.path.join(proj, 'score.xml')
    tpqn, _, measures = _score(xml)
    if not rows:
        raise ValueError('和音が 1 つもありません')
    h = tsv.from_rows(_rows(rows, xml), tpqn, measures, columns=tsv.COLUMNS)
    notes = [f'楽譜: {score_name(proj)}', f'score-sha1: {_sha1_file(xml)}',
             f'annotator で修正: {time.strftime("%Y-%m-%d %H:%M:%S")}']
    if base_label:
        notes.insert(0, f'元にした推定: {base_label}')
    return tsv.to_text(h, edited=True, notes=notes)


def save(proj, body):
    """画面の修正をプロジェクトの harmony.tsv に書く。body: {rows, base_label, base_mtime, overwrite}。
    読み込んだ後に別の画面で書かれていれば(base_mtime が今の更新時刻と違えば)FileExists。1 世代前は .bak"""
    path = os.path.join(proj, EDITED)
    text = build_text(proj, body.get('rows') or [], body.get('base_label') or '')
    if os.path.exists(path):
        now = os.path.getmtime(path)
        base = body.get('base_mtime')
        if _edited_ok(proj) and not body.get('overwrite') and (base is None or abs(float(base) - now) > 1e-6):
            raise files.FileExists(path, '分析の修正が別の画面で保存されています', suggestion=None)
        files.backup(path)   # 前の楽譜のもの・前の修正を .bak に残す
    files.write_text(path, text, overwrite=True)
    return dict(path=path, edited_mtime=os.path.getmtime(path))


def export(proj, body, analysis_dir=None):
    """人の修正を note_table が読む場所(shared_path)へ書き出す。すでにあれば overwrite のときだけ置き換え、
    人が直したファイルなら前のものを .bak に残す"""
    if not _edited_ok(proj):
        raise ValueError('書き出す人の修正がありません(帯で直すと作られます)')
    path = shared_path(proj, analysis_dir)
    text = open(os.path.join(proj, EDITED), encoding='utf-8').read()
    if os.path.exists(path):
        if not body.get('overwrite'):
            kind = '人が直したファイル' if tsv.is_edited(path) else '自動の出力'
            raise files.FileExists(path, f'分析の TSV がすでにあります({kind})', suggestion=None)
        if tsv.is_edited(path):
            files.backup(path)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    files.write_text(path, text, overwrite=True)
    return dict(path=path)
