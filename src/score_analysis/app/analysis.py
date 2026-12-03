"""楽曲分析アプリの中身: 楽譜ごとに「選べる推定」を集め、画面に渡す形にする(T39)

推定(source)の ID と使う順(最初に出すのは一覧の先頭)
  file          分析の TSV: <分析の置き場所>/<楽譜のファイル名>.harmony.tsv(note_table・annotator が読む楽譜ごとの正本)。
                人が直したもの(auto-sha1 が合わない)は一覧の先頭、専門家の注釈から作ったもの・自動の出力のままは専門家の次
  expert        専門家の注釈(score_analysis/expert.py。分析の TSV が注釈から作ったものなら、そちらと同じなので出さない)
  auto          自作の自動分析(harmony.py。その場で求める)
  method:<名前> 手法ごとの結果: <手法の置き場所>/<名前>/<楽譜のファイル名>.harmony.tsv(scripts/score/method_tsv.py)。
                TSV の頭の「# 推定しないもの:」(調・和声 / 終止 / 句)は、画面で「推定しない」として出す
使う順: 人の修正 > 専門家 > 分析の TSV(自動の出力) > 自動 > 手法ごとの結果

修正(T41)は、file の TSV を書く形で足す(行の形は harmony.from_rows と同じ。to_json の segs の q・key・roman・function・
cadence・phrase をそのまま返せば TSV の行にできる)。
"""
import os
import xml.etree.ElementTree as ET

from music_io import musicxml
from score_analysis import expert, harmony

KIND_LABEL = {'edited': '人が直した', 'expert': '専門家の注釈から作った', 'file': '自動の出力', 'auto': '自動の出力'}
MISSING_ALL = ('調・和声', '終止', '句')

_score_cache = {}


def read_score(xml):
    """(tpqn, 音符, 小節)。同じファイル(更新時刻)は覚えておく"""
    k = (os.path.abspath(xml), os.path.getmtime(xml))
    if k not in _score_cache:
        tpqn, notes, _, measures = musicxml.read(xml)
        if len(_score_cache) > 8:
            _score_cache.clear()
        _score_cache[k] = (tpqn, notes, measures)
    return _score_cache[k]


def header(path):
    """TSV の頭の注記 '# 名前: 値' の辞書"""
    out = {}
    with open(path, encoding='utf-8-sig') as f:
        for line in f:
            if not line.startswith('#'):
                break
            if ':' in line and not line.startswith('#  '):
                k, v = line[1:].split(':', 1)
                out.setdefault(k.strip(), v.strip())
    return out


def missing_of(path):
    """手法が推定しないもの(TSV の頭の「# 推定しないもの:」。method_tsv.py が書く)の集まり"""
    v = header(path).get('推定しないもの', '')
    return {x.strip() for x in v.split(',') if x.strip()}


def shared_path(xml, analysis_dir=None):
    return os.path.normpath(harmony.default_path(xml, analysis_dir))


def _methods(xml, methods_dir):
    if not methods_dir or not os.path.isdir(methods_dir):
        return []
    stem = os.path.basename(harmony.default_path(xml))
    return [(m, os.path.join(methods_dir, m, stem)) for m in sorted(os.listdir(methods_dir))
            if os.path.isfile(os.path.join(methods_dir, m, stem))]


def sources(xml, analysis_dir=None, methods_dir=None, expert_dir=None):
    """選べる推定の一覧 [{id, label, kind, path, missing}](使う順。kind: edited / expert / file / auto / method / error)"""
    tpqn, _, measures = read_score(xml)
    first, mid, out = [], [], []
    sp = shared_path(xml, analysis_dir)
    shared_expert = False
    if os.path.exists(sp):
        try:
            h = harmony.read(sp, tpqn, measures)
            shared_expert = h.source == 'expert'
            item = dict(id='file', kind=h.source, path=sp, missing=[],
                        label=f'分析の TSV({KIND_LABEL.get(h.source, h.source)})')
            (first if h.source == 'edited' else mid).append(item)
        except ValueError as e:
            mid.append(dict(id='file', kind='error', path=sp, missing=[], label=f'分析の TSV(読めません: {e})'))
    info = expert.find(xml, expert_dir)
    if info is not None and not shared_expert:
        out.append(dict(id='expert', kind='expert', path=info['path'], missing=[], label=f'専門家の注釈({info["rel"]})'))
    out = first + out + mid
    out.append(dict(id='auto', kind='auto', path=None, missing=[], label='自動(自作の規則、harmony.py)'))
    for m, p in _methods(xml, methods_dir):
        out.append(dict(id='method:' + m, kind='method', path=p, missing=sorted(missing_of(p)), label=f'手法: {m}'))
    return out


def load(xml, sid, analysis_dir=None, methods_dir=None, expert_dir=None):
    """推定 sid の (Harmony, 推定しないものの集まり)"""
    tpqn, _, measures = read_score(xml)
    if sid == 'auto':
        return harmony.analyze(xml), set()
    if sid == 'expert':
        h = expert.harmony_for(xml, expert_dir)
        if h is None:
            raise ValueError('この楽譜の専門家の注釈がありません')
        return _fill_phrases(h, xml), set()
    if sid == 'file':
        path = shared_path(xml, analysis_dir)
    elif sid.startswith('method:'):
        path = dict(_methods(xml, methods_dir)).get(sid[len('method:'):])
    else:
        path = None
    if not path or not os.path.exists(path):
        raise ValueError(f'推定がありません: {sid}')
    h = harmony.read(path, tpqn, measures)
    miss = missing_of(path) if sid.startswith('method:') else set()
    if '句' in miss:
        h.phrases = None
    elif h.phrases is None:   # 句の列のない古い形: 句は自動分析で補う(harmony.load_or_analyze と同じ)
        _fill_phrases(h, xml)
    return h, miss


def _fill_phrases(h, xml):
    if h.phrases is None:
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


def to_json(h, xml, missing=()):
    """画面に渡す形。segs: [{q(四分音符), end, mi(小節の添字), bar, beat, key, roman, function, cadence, phrase}]。
    句の頭が和音の途中にあれば、そこで和音を 2 つに分ける(annotator の T36 と同じ。修正で句の頭を行の頭として扱うため)。
    missing: 推定しないもの(調・和声 / 終止 / 句)"""
    tpqn, _, measures = read_score(xml)
    ph = sorted({round(p, 6) for p in (h.phrase_starts() or [])})
    segs = []
    for s in h.segs:
        a, b = s['start'] / h.tpqn, s['end'] / h.tpqn
        cuts = [a] + [p for p in ph if a + 1e-6 < p < b - 1e-6] + [b]
        for k, (x, y) in enumerate(zip(cuts, cuts[1:])):
            mi = _measure_at(measures, x, tpqn)
            m = measures[mi]
            segs.append(dict(q=x, end=y, mi=mi, bar=str(m['number']), beat=round(x - m['start'] / tpqn + 1, 4),
                             key=harmony.key_name(*s['key']) if s['key'] else '', roman=s['roman'] or '',
                             function=s['function'] or '', cadence=s['cadence'] if k == 0 else '',
                             phrase=any(abs(p - x) < 1e-6 for p in ph)))
    return dict(segs=segs, phrases=ph, phrase_source=h.phrase_source, source=h.source,
                missing=sorted(missing), expert=getattr(h, 'expert', None))


def tempo_of(xml):
    """楽譜の最初のテンポ(<sound tempo>、四分音符/分)。なければ None"""
    with open(xml, 'rb') as f:
        data = f.read()
    if data[:2] == b'PK':
        data = musicxml.extract_mxl(data)
    try:
        for s in ET.fromstring(data).iter('sound'):
            if s.get('tempo'):
                return float(s.get('tempo'))
    except (ET.ParseError, ValueError):
        pass
    return None


def score_info(xml):
    """小節(四分音符の位置と長さ)・楽譜の音の始まり [[位置, [音符ID]]](ページの楽譜の上の横の位置を決めるため)・
    鳴らす音 [[位置, 長さ, 音高]](四分音符。装飾音は短く)・最初のテンポ"""
    tpqn, notes, measures = read_score(xml)
    by_q, play = {}, []
    for nid, n in notes.items():
        if n['pitch'] is None:
            continue
        q = n['stime'] / tpqn
        if n.get('kind', 'chord') == 'chord':
            by_q.setdefault(round(q, 6), []).append(nid)
            play.append([round(q, 6), round(n['dur_ticks'] / tpqn, 6), n['pitch']])
        else:   # 装飾音: 短く(前打音は主音の 1/16 拍前。合成音の確かめ用の簡略化)
            play.append([round(q - (0.0625 if n['kind'] != 'after-note' else 0), 6), 0.0625, n['pitch']])
    play.sort()
    return dict(measures=[dict(n=str(m['number']), q=m['start'] / tpqn, len=m['length'] / tpqn) for m in measures],
                onsets=[[q, ids] for q, ids in sorted(by_q.items())], notes=play, tempo=tempo_of(xml))


def get(xml, sid=None, compare=None, analysis_dir=None, methods_dir=None, expert_dir=None):
    """画面の中身: 選べる推定・選んだ推定(と比べる推定)の和音の並び・小節・音の始まり・鳴らす音"""
    srcs = sources(xml, analysis_dir, methods_dir, expert_dir)
    ids = [s['id'] for s in srcs if s['kind'] != 'error']
    sid = sid if sid in ids else ids[0]
    dirs = (analysis_dir, methods_dir, expert_dir)
    h, miss = load(xml, sid, *dirs)
    res = dict(sources=srcs, source=sid, data=to_json(h, xml, miss), shared_path=shared_path(xml, analysis_dir),
               score_name=os.path.basename(xml), **score_info(xml))
    if compare and compare in ids and compare != sid:
        h2, miss2 = load(xml, compare, *dirs)
        res.update(compare=compare, compare_data=to_json(h2, xml, miss2))
    return res
