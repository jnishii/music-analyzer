"""楽曲分析アプリの中身: 楽譜ごとに「選べる推定」を集め、画面に渡す形にする(T39)

推定(source)の ID と使う順(最初に出すのは一覧の先頭)
  file          分析の TSV: <分析の置き場所>/<楽譜のファイル名>.harmony.tsv(note_table・annotator が読む楽譜ごとの正本)。
                人が直したもの(auto-sha1 が合わない)は一覧の先頭、専門家の注釈から作ったもの・自動の出力のままは専門家の次
  expert        専門家の注釈(score_analysis/expert.py。分析の TSV が注釈から作ったものなら、そちらと同じなので出さない)
  auto          自作の自動分析(harmony.py。その場で求める)
  method:<名前> 手法ごとの結果: <手法の置き場所>/<名前>/<楽譜のファイル名>.harmony.tsv(scripts/score/method_tsv.py)。
                TSV の頭の「# 推定しないもの:」(調・和声 / 終止 / 句)は、画面で「推定しない」として出す
使う順: 人の修正 > 専門家 > 分析の TSV(自動の出力) > 自動 > 手法ごとの結果

タブ(T56): 和声のタブは source / compare、句のタブは psource / pcompare を表示する(推定を別々に選べる)。
句の頭は和音と別に持つ(analysis_tsv の形式 2)ので、句の頭を置いても和音は分かれない。

修正(T41・T56): 画面は、表示している和声の推定の和音の行(q・key・roman・function・cadence)と、表示している句の推定の句の頭(q)を
直して送る。save はそれを楽譜ごとの分析の TSV(file)に「人が直したファイル」(auto-sha1 なし。頭に元にした推定)として書く。
  - 元にした推定が file でなく、TSV がすでにあれば(中身を問わず)確かめる(FileExists -> 409)。置き換えるときは前のものを .bak に
  - file を元に直すとき、読み込んだ後に別の所で書かれていれば(更新時刻が違えば)確かめる(409)。書くたびに 1 世代前を .bak に
  - 調・ローマ数字・機能・終止の値を確かめ、読めなければ ValueError(400。どの小節のどの値かを知らせる)
"""
import os
import time
import xml.etree.ElementTree as ET

import numpy as np

from music_io import analysis_tsv, files, musicxml
from score_analysis import expert, harmony, phrase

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
    """画面に渡す形。segs: [{q(四分音符), end, mi(小節の添字), bar, beat, key, roman, function, cadence, phrase}]、
    句の頭 phrases [q]。句の頭は和音と別に持つ(T56)ので、句の頭が和音の途中にあっても和音は分けない
    (seg の phrase は、その和音の頭が句の頭か。表示の補助)。missing: 推定しないもの(調・和声 / 終止 / 句)"""
    tpqn, _, measures = read_score(xml)
    ph = sorted({round(p, 6) for p in (h.phrase_starts() or [])})
    segs = []
    for s in h.segs:
        x, y = s['start'] / h.tpqn, s['end'] / h.tpqn
        mi = _measure_at(measures, x, tpqn)
        m = measures[mi]
        segs.append(dict(q=x, end=y, mi=mi, bar=str(m['number']), beat=round(x - m['start'] / tpqn + 1, 4),
                         key=harmony.key_name(*s['key']) if s['key'] else '', roman=s['roman'] or '',
                         function=s['function'] or '', cadence=s['cadence'] or '',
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


def melody_of(xml):
    """旋律の線(句の推定の手がかり。phrase.melody: 上段の上の輪郭、上段が 1 小節以上休む所は全段の上の輪郭。装飾音は除く)。
    [[位置, 終わり(四分音符), 音高, [音符ID]]](句のタブで符頭に印を付けて線で結ぶ。T56)"""
    tpqn, notes, measures = read_score(xml)
    ns = [dict(n, id=i) for i, n in notes.items() if n.get('kind', 'chord') == 'chord' and n['pitch'] is not None]
    if not ns or not measures:
        return []
    bar_med = int(np.median([m['length'] for m in measures]))
    ids = {}
    for n in ns:
        ids.setdefault((n['stime'], n['pitch']), []).append(n['id'])
    return [[round(a / tpqn, 6), round(b / tpqn, 6), p, ids.get((a, p), [])] for a, b, p, _ in phrase.melody(ns, bar_med)]


def score_info(xml):
    """小節(四分音符の位置と長さ)・楽譜の音の始まり [[位置, [音符ID]]](ページの楽譜の上の横の位置を決めるため)・
    鳴らす音 [[位置, 長さ, 音高]](四分音符。装飾音は短く)・最初のテンポ・旋律の線"""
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
                onsets=[[q, ids] for q, ids in sorted(by_q.items())], notes=play, tempo=tempo_of(xml),
                melody=melody_of(xml))


def _phrase_part(d):
    """句のタブに渡す形(to_json の句の部分)"""
    return dict(phrases=d['phrases'], phrase_source=d['phrase_source'], source=d['source'], missing=d['missing'])


def get(xml, sid=None, compare=None, analysis_dir=None, methods_dir=None, expert_dir=None, psid=None, pcompare=None):
    """画面の中身: 選べる推定・和声の推定(source。と比べる推定 compare)の和音の並び・句の推定(psource・pcompare。T56)・
    小節・音の始まり・鳴らす音・旋律の線。
    和声のタブ((a))は source と compare を、句のタブ((b))は psource と pcompare を表示して比べる(推定は別々に選べる)。
    psource の既定は source(句を推定しないものなら、句を推定する最初の推定)"""
    srcs = sources(xml, analysis_dir, methods_dir, expert_dir)
    ids = [s['id'] for s in srcs if s['kind'] != 'error']
    pids = [s['id'] for s in srcs if s['kind'] != 'error' and '句' not in s['missing']]
    sid = sid if sid in ids else ids[0]
    psid = psid if psid in pids else sid if sid in pids else (pids[0] if pids else None)
    dirs = (analysis_dir, methods_dir, expert_dir)
    cache = {}

    def data_of(x):
        if x not in cache:
            h, miss = load(xml, x, *dirs)
            cache[x] = to_json(h, xml, miss)
        return cache[x]
    sp = shared_path(xml, analysis_dir)
    res = dict(sources=srcs, source=sid, data=data_of(sid), shared_path=sp,
               file_mtime=os.path.getmtime(sp) if os.path.exists(sp) else None,
               score_name=os.path.basename(xml), **score_info(xml))
    if compare and compare in ids and compare != sid:
        res.update(compare=compare, compare_data=data_of(compare))
    ph = dict(source=psid, data=_phrase_part(data_of(psid)) if psid else None)
    if pcompare and pcompare in pids and pcompare != psid:
        ph.update(compare=pcompare, compare_data=_phrase_part(data_of(pcompare)))
    res['phrase'] = ph
    return res


def idyom(xml, idyom_dir):
    """IDyOM の結果のファイル(<idyom_dir>/<楽譜のファイル名>.* か <idyom_dir>/<楽譜のファイル名>/)。中身の表示は T50"""
    stem = os.path.splitext(os.path.basename(xml))[0]
    found = []
    if idyom_dir and os.path.isdir(idyom_dir):
        for name in sorted(os.listdir(idyom_dir)):
            if name == stem or name.startswith(stem + '.'):
                found.append(os.path.join(idyom_dir, name))
    return dict(dir=idyom_dir, files=found, available=bool(found))


# ---- 修正(T41。T56 で句の頭を和音と別に)
CADENCES = ('PAC', 'IAC', 'HC', 'DC', 'EC', 'PC')
FUNCTIONS = ('T', 'S', 'D')
FILE_KIND = {'edited': '人が直したファイル', 'expert': '専門家の注釈から作ったファイル', 'file': '自動の出力', 'error': '読めないファイル'}


def _fmt(x):
    return f'{x:.6f}'.rstrip('0').rstrip('.')


def _where(measures, q, tpqn):
    m = measures[_measure_at(measures, q, tpqn)]
    return f'{m["number"]} 小節 {_fmt(q - m["start"] / tpqn + 1)} 拍'


def check_rows(rows, xml):
    """画面の和音の行 [{q, key, roman, function, cadence}] の値を確かめて整える(ø は % でもよい)。
    読めない値があれば、その位置と値を並べた ValueError"""
    tpqn, _, measures = read_score(xml)
    if not rows:
        raise ValueError('和音が 1 つもありません')
    end = (measures[-1]['start'] + measures[-1]['length']) / tpqn
    out, errs, seen = [], [], set()
    for r in sorted(rows, key=lambda r: float(r['q'])):
        q = float(r['q'])
        at = _where(measures, q, tpqn)
        key = str(r.get('key') or '').strip()
        roman = str(r.get('roman') or '').strip().replace('%', 'ø')
        fn = str(r.get('function') or '').strip().upper()
        cad = str(r.get('cadence') or '').strip().upper()
        if not 0 <= q < end:
            errs.append(f'{at}: 楽譜の外です')
        if round(q, 6) in seen:
            errs.append(f'{at}: 同じ位置に和音が 2 つあります')
        seen.add(round(q, 6))
        if analysis_tsv.parse_key(key) is None:
            errs.append(f'{at}: 調「{key}」が読めません(大文字=長調 C F# Bb、小文字=短調 a c# eb)')
        if not analysis_tsv.roman_ok(roman):
            errs.append(f'{at}: ローマ数字「{roman}」が読めません(例 V7 ii6 V65/V viio7 bII6 Ger65。和音なしは N)')
        if fn and fn not in FUNCTIONS:
            errs.append(f'{at}: 機能「{fn}」が読めません(T / S / D か空)')
        if cad and cad not in CADENCES:
            errs.append(f'{at}: 終止「{cad}」が読めません({" / ".join(CADENCES)} か空)')
        out.append(dict(q=q, key=key, roman=roman, function=fn, cadence=cad))
    if errs:
        raise ValueError('直せません: ' + ' / '.join(errs[:5]) + (f' ほか {len(errs) - 5} 件' if len(errs) > 5 else ''))
    return out


def check_phrases(phrases, xml):
    """句の頭の位置 [q] を確かめて並べる(同じ位置は 1 つに)。楽譜の外は ValueError"""
    tpqn, _, measures = read_score(xml)
    end = (measures[-1]['start'] + measures[-1]['length']) / tpqn
    out, errs = set(), []
    for x in phrases or []:
        try:
            q = float(x)
        except (TypeError, ValueError):
            errs.append(f'句の頭の位置「{x}」が読めません')
            continue
        if not 0 <= q < end:
            errs.append(f'{_where(measures, max(0.0, min(q, end - 1e-6)), tpqn)}: 句の頭が楽譜の外です')
            continue
        out.add(round(q, 6))
    if errs:
        raise ValueError('直せません: ' + ' / '.join(errs[:5]))
    return sorted(out)


def _pos_row(q, measures, tpqn, count):
    """位置 q の TSV の位置の列(bar・beat。小節番号が重複する楽譜では pos だけ)"""
    m = measures[_measure_at(measures, q, tpqn)]
    row = dict(pos=_fmt(q))
    if count[str(m['number'])] == 1:
        row.update(bar=str(m['number']), beat=_fmt(q - m['start'] / tpqn + 1))
    return row


def _tsv_rows(rows, xml, phrases=()):
    """画面の和音の行と句の頭 -> TSV の和音の行と句の頭の行"""
    tpqn, _, measures = read_score(xml)
    count = {}
    for m in measures:
        count[str(m['number'])] = count.get(str(m['number']), 0) + 1
    out = [dict(_pos_row(r['q'], measures, tpqn, count), key=r['key'], roman=r['roman'], function=r['function'],
                cadence=r['cadence'], _line=k) for k, r in enumerate(rows, 1)]
    prow = [dict(_pos_row(q, measures, tpqn, count), phrase='{', _line=k) for k, q in enumerate(phrases, 1)]
    return out, prow


def build_text(xml, rows, phrases, base_label='', expert_origin=None, phrase_label=None):
    """画面の和音の行と句の頭から、人が直した TSV(形式 2)の文字列を作る(読めない値は ValueError)。
    phrase_label: 句を和声と別の推定から取ったとき、その名前(頭に「# 元にした句の推定:」)"""
    tpqn, _, measures = read_score(xml)
    crow, prow = _tsv_rows(check_rows(rows, xml), xml, check_phrases(phrases, xml))
    h = analysis_tsv.from_rows(crow, tpqn, measures, columns=analysis_tsv.CHORD_COLUMNS, phrase_rows=prow)
    h.expert = expert_origin
    notes = [f'楽譜: {os.path.basename(xml)}', f'楽曲分析アプリで修正: {time.strftime("%Y-%m-%d %H:%M:%S")}']
    if phrase_label:
        notes.insert(0, f'元にした句の推定: {phrase_label}')
    if base_label:
        notes.insert(0, f'元にした推定: {base_label}')
    return analysis_tsv.to_text(h, edited=True, notes=notes)


def _base(xml, sid, srcs, analysis_dir, methods_dir, expert_dir, part='harmony'):
    """元にした推定の (頭に書く名前, 専門家の注釈の名前)。file なら今の TSV の頭の値を引き継ぐ。
    part: 'harmony'(和音の表。調・和声を推定しない推定は元にできない)か 'phrase'(句の頭。句を推定しない推定は元にできない)"""
    src = next((s for s in srcs if s['id'] == sid), None)
    if src is None or src['kind'] == 'error':
        raise ValueError(f'元にする推定がありません: {sid}')
    if sid == 'file':
        hd = header(src['path'])
        base = hd.get('元にした推定') or src['label']
        return (hd.get('元にした句の推定') or base) if part == 'phrase' else base, hd.get('expert')
    miss = set(src['missing'])
    if part == 'harmony' and '調・和声' in miss:
        raise ValueError('この推定は調・和声を推定しないので、修正の元にできません(和声のタブの「表示」を変えてください)')
    if part == 'phrase' and '句' in miss:
        raise ValueError('この推定は句を推定しないので、句の頭の元にできません(句のタブの「表示」を変えてください)')
    label = src['label'] + (f'({"・".join(sorted(miss))}は推定しない)' if miss and part == 'harmony' else '')
    origin = None
    if sid == 'expert':
        h = expert.harmony_for(xml, expert_dir)
        origin = getattr(h, 'expert', None) if h is not None else None
    return label, origin


def save(xml, body, analysis_dir=None, methods_dir=None, expert_dir=None):
    """画面の修正を楽譜ごとの分析の TSV に書き、書いた後の画面の中身(get と同じ。表示は和声・句とも file)を返す。
    body: {rows(和音の行), phrases(句の頭の位置 [q]), source(和音の元にした推定), psource(句の頭の元にした推定。既定は source),
    compare, pcompare, base_mtime(読み込んだときの TSV の更新時刻。なければ null), overwrite}。
    画面は和音と句の頭の両方を、表示しているとおりに送る(和声のタブで直しても句の頭は句のタブで表示しているもの)。
    phrases がなければ、rows の phrase の印を句の頭にする(T41 の形)。
    確かめが要るときは files.FileExists(サーバーは 409)。overwrite で置き換える。前のものは .bak に"""
    path = shared_path(xml, analysis_dir)
    sid = body.get('source') or 'file'
    psid = body.get('psource') or sid
    rows = body.get('rows') or []
    phrases = body.get('phrases')
    if phrases is None:
        phrases = [r['q'] for r in rows if r.get('phrase')]
    srcs = sources(xml, analysis_dir, methods_dir, expert_dir)
    label, origin = _base(xml, sid, srcs, analysis_dir, methods_dir, expert_dir)
    plabel, porigin = _base(xml, psid, srcs, analysis_dir, methods_dir, expert_dir, part='phrase')
    text = build_text(xml, rows, phrases, label, origin or porigin, None if plabel == label else plabel)
    if os.path.exists(path) and not body.get('overwrite'):
        base = body.get('base_mtime')
        if sid != 'file' or psid != 'file':
            kind = next((FILE_KIND.get(s['kind'], '') for s in srcs if s['id'] == 'file'), '')
            if sid == 'file':
                what = f'句の頭を「{plabel}」を元にした修正で置き換えますか(和声は今の TSV のまま。'
            elif psid == 'file':
                what = f'和声を「{label}」を元にした修正で置き換えますか(句の頭は今の TSV のまま。'
            elif plabel == label:
                what = f'「{label}」を元にした修正で置き換えますか('
            else:
                what = f'和声は「{label}」、句の頭は「{plabel}」を元にした修正で置き換えますか('
            raise files.FileExists(path, f'この楽譜の分析の TSV がすでにあります({kind})。{what}前のものは .bak に残します)',
                                   suggestion=None)
        if base is None or abs(float(base) - os.path.getmtime(path)) > 1e-6:
            raise files.FileExists(path, '分析の TSV が、読み込んだ後に別の所で書かれています。上書きしますか(前のものは .bak に残します)',
                                   suggestion=None)
    files.backup(path)   # 1 世代前(なければ何もしない)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    files.write_text(path, text, overwrite=True)
    return get(xml, 'file', body.get('compare'), analysis_dir, methods_dir, expert_dir, 'file', body.get('pcompare'))
