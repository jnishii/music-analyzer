"""楽曲分析アプリの中身: 楽譜ごとに「選べる推定」を集め、画面に渡す形にする(T39)

推定(source)の ID と使う順(最初に出すのは一覧の先頭)
  file          分析の TSV: <分析の置き場所>/<楽譜のファイル名>.harmony.tsv(note_table・annotator が読む楽譜ごとの正本)。
                人が直したもの(auto-sha1 が合わない)は一覧の先頭、専門家の注釈から作ったもの・自動の出力のままは専門家の次
  expert        専門家の注釈(score_analysis/expert.py。分析の TSV が注釈から作ったものなら、そちらと同じなので出さない)
  auto          自作の自動分析(harmony.py。その場で求める)
  ha            (b') ha_direct を楽譜ごとの単位の指定(<分析の置き場所>/<楽譜のファイル名>.units.tsv)どおりにその場で判定したもの(T55、
                score_analysis/chord_units.py)。重み(models/ha_direct_bcmcl.npz)がなければ読めない推定として理由を出す。終止・句は推定しない
  method:<名前> 手法ごとの結果: <手法の置き場所>/<名前>/<楽譜のファイル名>.harmony.tsv(scripts/score/method_tsv.py)。
                TSV の頭の「# 推定しないもの:」(調・和声 / 終止 / 句)は、画面で「推定しない」として出す
使う順: 人の修正 > 専門家 > 分析の TSV(自動の出力) > 自動 > (b') ha_direct > 手法ごとの結果

判定の単位(T55): 和声のタブで、全曲か範囲(小節の頭から)ごとに (b') の単位(小節・半小節・拍・切り口)とまとめ方(prob・vote・pool)を変える。
指定は楽譜ごとの units.tsv に書く(set_units。人の指定なので、読み込んだ後に別の所で書かれていれば 409、1 世代前を .bak)。
分析の TSV が (b') ha_direct を元に直したもの(頭の「元にした推定」が "(b') ha_direct" で始まる)なら、指定の変わった範囲だけ判定し直して
TSV の和音を置き換える。人が直した和音(前の指定の判定と位置・長さ・値のどれかが違う行)は残す(rejudge)。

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
from music_io import idyom as idyom_io
from score_analysis import chord_units, expert, harmony, phrase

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


def sources(xml, analysis_dir=None, methods_dir=None, expert_dir=None, chord_model=None):
    """選べる推定の一覧 [{id, label, kind, path, missing}](使う順。kind: edited / expert / file / auto / ha / method / error)。
    chord_model: (b') の重みのパス(None なら (b') ha_direct を出さない)"""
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
    if chord_model:
        out.append(_ha_source(xml, analysis_dir, chord_model))
    for m, p in _methods(xml, methods_dir):
        out.append(dict(id='method:' + m, kind='method', path=p, missing=sorted(missing_of(p)), label=f'手法: {m}'))
    return out


def load(xml, sid, analysis_dir=None, methods_dir=None, expert_dir=None, chord_model=None):
    """推定 sid の (Harmony, 推定しないものの集まり)"""
    tpqn, _, measures = read_score(xml)
    if sid == 'auto':
        return harmony.analyze(xml), set()
    if sid == HA:
        if not chord_model:
            raise ValueError("(b') ha_direct は使えません(重みの場所がありません)")
        spec, _, _, err = units_spec(xml, analysis_dir)
        if err:
            raise ValueError(err)
        return ha_harmony(xml, spec, chord_model), set(HA_MISSING)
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


def get(xml, sid=None, compare=None, analysis_dir=None, methods_dir=None, expert_dir=None, psid=None, pcompare=None,
        chord_model=None):
    """画面の中身: 選べる推定・和声の推定(source。と比べる推定 compare)の和音の並び・句の推定(psource・pcompare。T56)・
    小節・音の始まり・鳴らす音・旋律の線。
    和声のタブ((a))は source と compare を、句のタブ((b))は psource と pcompare を表示して比べる(推定は別々に選べる)。
    psource の既定は source(句を推定しないものなら、句を推定する最初の推定)"""
    srcs = sources(xml, analysis_dir, methods_dir, expert_dir, chord_model)
    ids = [s['id'] for s in srcs if s['kind'] != 'error']
    pids = [s['id'] for s in srcs if s['kind'] != 'error' and '句' not in s['missing']]
    sid = sid if sid in ids else ids[0]
    psid = psid if psid in pids else sid if sid in pids else (pids[0] if pids else None)
    dirs = (analysis_dir, methods_dir, expert_dir)
    cache = {}

    def data_of(x):
        if x not in cache:
            h, miss = load(xml, x, *dirs, chord_model=chord_model)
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
    res['units'] = units_info(xml, analysis_dir, chord_model, srcs)
    return res


def idyom(xml, idyom_dir, set_name=None):
    """IDyOM のタブ(T50): 結果の TSV(<idyom_dir>/<組>/<楽譜のファイル名>.<流れ>.tsv。組は bcmcl・pedb などのサブフォルダ、直下もよい)を読み、
    画面に渡す形にする。結果がなければ available が False(画面は「まだ解析していません」)。
    戻り値: dir・files(見つかったファイル)・available・sets(見つかった組と流れ)・set(読んだ組)・
      streams {流れ: {meta(ファイルの頭の記録)、events [[位置, 終わり, IC, エントロピー, 句の印, 和音名など]]、notes {音符 ID: IC}、
                      mean_ic・mean_entropy・n、path}}(読めない流れは {error})。
    位置は四分音符(楽譜の音符 ID から求める。ほかのタブの位置と同じ)。notes は楽譜の音に色を付けるため
    (旋律・バスは出来事の音符、ほかは音符の発音の位置を含む切り口・和音の値。note_table の列と同じ規則)"""
    stem = os.path.splitext(os.path.basename(xml))[0]
    found = idyom_io.find_results(idyom_dir, stem)
    out = dict(dir=idyom_dir, files=[p for f in found for p in f['streams'].values()], available=bool(found),
               sets=[dict(set=f['set'], streams=idyom_io.stream_order(f['streams'])) for f in found], set=None, streams={})
    if not found:
        return out
    pick = next((f for f in found if f['set'] == set_name), found[0])
    out['set'] = pick['set']
    tpqn, notes, _ = read_score(xml)
    nq = idyom_io.note_positions(notes, tpqn)
    for s in idyom_io.stream_order(pick['streams']):
        path = pick['streams'][s]
        try:
            meta, rows = idyom_io.read_result(path)
        except (ValueError, OSError) as e:
            out['streams'][s] = dict(error=str(e), path=path)
            continue
        evs = idyom_io.event_spans(rows, nq)
        vals = idyom_io.values_by_note(rows, nq, by_id=s in ('melody', 'bass'))
        ic = [e['ic'] for e in evs if e['ic'] is not None]
        en = [e['entropy'] for e in evs if e['entropy'] is not None]
        out['streams'][s] = dict(
            meta=meta, path=path, n=len(evs), skipped=len(rows) - len(evs),
            mean_ic=sum(ic) / len(ic) if ic else None, mean_entropy=sum(en) / len(en) if en else None,
            events=[[round(e['q'], 6), round(e['end'], 6), e['ic'], e['entropy'], e['phrase'], e['label']] for e in evs],
            notes={i: v[0] for i, v in vals.items() if v[0] is not None})
    return out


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


def save(xml, body, analysis_dir=None, methods_dir=None, expert_dir=None, chord_model=None):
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
    srcs = sources(xml, analysis_dir, methods_dir, expert_dir, chord_model)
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
    return get(xml, 'file', body.get('compare'), analysis_dir, methods_dir, expert_dir, 'file', body.get('pcompare'), chord_model)


# ---- 判定の単位(T55)
HA = 'ha'
HA_MISSING = ('句', '終止')
_ha_cache = {}


def _ha_source(xml, analysis_dir, chord_model):
    """推定の一覧の (b') ha_direct の項目(重みがない・単位の指定が読めないときは読めない推定として理由を出す)"""
    path = chord_units.spec_path(xml, analysis_dir)
    try:
        chord_units.load_model(chord_model)
    except FileNotFoundError as e:
        return dict(id=HA, kind='error', path=None, missing=sorted(HA_MISSING), label=f'{chord_units.HA_LABEL}(使えません: {e})')
    spec, _, _, err = units_spec(xml, analysis_dir)
    if err:
        return dict(id=HA, kind='error', path=path, missing=sorted(HA_MISSING), label=f'{chord_units.HA_LABEL}(単位の指定が読めません: {err})')
    _, _, measures = read_score(xml)
    return dict(id=HA, kind='ha', path=path, missing=sorted(HA_MISSING),
                label=f'{chord_units.HA_LABEL}(単位の指定: {chord_units.label(spec, measures)}。調は自作)')


def units_spec(xml, analysis_dir=None):
    """楽譜の単位の指定: (spec(なければ全曲が小節・prob), ファイルのパス, 更新時刻(なければ None), 読めない理由(なければ None))"""
    tpqn, _, measures = read_score(xml)
    path = chord_units.spec_path(xml, analysis_dir)
    try:
        spec, err = chord_units.read_spec(path, measures, tpqn), None
    except ValueError as e:
        spec, err = None, str(e)
    return spec or chord_units.default_spec(), path, (os.path.getmtime(path) if os.path.exists(path) else None), err


def ha_harmony(xml, spec, chord_model):
    """(b') を spec どおりに判定した Harmony(同じ楽譜・指定・重みは覚えておく)。重みがなければ FileNotFoundError"""
    model = chord_units.load_model(chord_model)
    mp = os.path.abspath(chord_model)
    key = (os.path.abspath(xml), os.path.getmtime(xml), tuple((r['mi'], r['unit'], r['how']) for r in spec), mp, os.path.getmtime(mp))
    if key not in _ha_cache:
        if len(_ha_cache) > 16:
            _ha_cache.clear()
        h, _ = chord_units.harmony_of(xml, spec, model)
        h.phrases = None
        _ha_cache[key] = h
    return _ha_cache[key]


def follows_ha(path):
    """分析の TSV が (b') ha_direct を元に直したものか(頭の「元にした推定」)"""
    return bool(path) and os.path.exists(path) and header(path).get('元にした推定', '').startswith(chord_units.HA_LABEL)


def units_info(xml, analysis_dir=None, chord_model=None, srcs=None):
    """画面の単位の欄: 指定の区間 [{mi, q, end, bar, unit, how}]・ファイル・重みの有無・分析の TSV が (b') を元にしているか"""
    tpqn, _, measures = read_score(xml)
    spec, path, mtime, err = units_spec(xml, analysis_dir)
    model_error = None
    if not chord_model:
        model_error = "(b') ha_direct は使えません(重みの場所がありません)"
    else:
        try:
            chord_units.load_model(chord_model)
        except FileNotFoundError as e:
            model_error = str(e)
    end = (measures[-1]['start'] + measures[-1]['length']) / tpqn
    items = []
    for a, b, unit, how in chord_units.ranges(spec, measures):
        items.append(dict(mi=a, q=measures[a]['start'] / tpqn, end=measures[b]['start'] / tpqn if b < len(measures) else end,
                          bar=str(measures[a]['number']), last=str(measures[b - 1]['number']), unit=unit, how=how))
    return dict(enabled=model_error is None, model_error=model_error, read_error=err, spec=items, path=path, exists=mtime is not None,
                mtime=mtime, single=chord_units.DEFAULT_SINGLE, single_ja=chord_units.SINGLE_JA[chord_units.DEFAULT_SINGLE],
                follows=follows_ha(shared_path(xml, analysis_dir)), units=list(chord_units.UNITS), hows=list(chord_units.HOWS),
                unit_ja=chord_units.UNIT_JA, how_ja=chord_units.HOW_JA)


def _vals(r):
    return (r['key'], r['roman'], r['function'], r['cadence'])


def _sig(r):
    return (round(r['q'], 6), round(r['end'], 6)) + _vals(r)


def _subtract(lo, hi, cuts):
    out = [(lo, hi)]
    for a, b in cuts:
        nxt = []
        for x, y in out:
            if b <= x + 1e-9 or a >= y - 1e-9:
                nxt.append((x, y))
                continue
            if a > x + 1e-9:
                nxt.append((x, a))
            if b < y - 1e-9:
                nxt.append((b, y))
        out = nxt
    return out


def merge_region(rows, new_auto, auto_sigs, qa, qb, end_all):
    """分析の TSV の和音の行 rows([{q, end, key, roman, function, cadence}]。位置の順)の [qa, qb) を判定し直す。
    自動の行(前の指定の判定 auto_sigs と位置・長さ・値が同じ行)は新しい判定 new_auto に置き換え、人が直した行はその長さのまま残す。
    qb より後は元のまま(qb をまたいでいた自動の行は qb から元の値で続ける)。返すのは (新しい行, 残した人の行の数)"""
    eps = 1e-6
    is_auto = lambda r: _sig(r) in auto_sigs  # noqa: E731
    before = [r for r in rows if r['q'] < qa - eps]
    inside = [r for r in rows if qa - eps <= r['q'] < qb - eps]
    after = [r for r in rows if r['q'] >= qb - eps]
    human = [r for r in before + inside if r['end'] > qa + eps and r['q'] < qb - eps and not is_auto(r)]
    protected = [(max(r['q'], qa), min(r['end'], qb)) for r in human]
    pieces = []
    for sg in new_auto:
        lo, hi = max(sg['q'], qa), min(sg['end'], qb)
        if hi <= lo + eps:
            continue
        for x, y in _subtract(lo, hi, protected):
            pieces.append(dict(q=x, end=y, key=sg['key'], roman=sg['roman'], function=sg['function'], cadence='', _new=True))
    out = sorted(before + [r for r in inside if not is_auto(r)] + pieces, key=lambda r: r['q'])
    old_b = next((r for r in reversed(rows) if r['q'] <= qb + eps), None)
    if qb < end_all - eps and not (after and abs(after[0]['q'] - qb) < eps) and old_b is not None:
        cur = next((r for r in reversed(out) if r['q'] <= qb + eps), None)
        if cur is None or _vals(cur)[:3] != _vals(old_b)[:3]:
            out.append(dict(old_b, q=qb, cadence='', _new=True))
    final = []
    for r in sorted(out + after, key=lambda r: r['q']):
        if r.get('_new') and final and not r['cadence'] and _vals(final[-1])[:3] == _vals(r)[:3]:
            continue
        final.append(r)
    for a, b in zip(final, final[1:]):
        a['end'] = b['q']
    if final:
        final[-1]['end'] = end_all
    return [{k: v for k, v in r.items() if k != '_new'} for r in final], len(human)


def rejudge(xml, path, old, new, chord_model):
    """(b') を元に直した分析の TSV を、指定の変わった範囲だけ新しい指定で判定し直した (和音の行, 句の頭, 変わった範囲, 残した人の行の数)"""
    tpqn, _, measures = read_score(xml)
    cur = to_json(harmony.read(path, tpqn, measures), xml)
    end_all = (measures[-1]['start'] + measures[-1]['length']) / tpqn
    rows = [dict(q=s['q'], end=s['end'], key=s['key'], roman=s['roman'], function=s['function'], cadence=s['cadence'])
            for s in cur['segs']]
    old_auto = to_json(ha_harmony(xml, old, chord_model), xml)['segs']
    new_auto = to_json(ha_harmony(xml, new, chord_model), xml)['segs']
    auto_sigs = {_sig(s) for s in old_auto}
    kept, regions = 0, []
    for a, b in chord_units.changed(old, new, measures):
        qa = measures[a]['start'] / tpqn
        qb = measures[b]['start'] / tpqn if b < len(measures) else end_all
        rows, k = merge_region(rows, new_auto, auto_sigs, qa, qb, end_all)
        kept += k
        regions.append(f'{measures[a]["number"]}〜{measures[b - 1]["number"]} 小節')
    return rows, cur['phrases'], regions, kept


def set_units(xml, body, analysis_dir=None, methods_dir=None, expert_dir=None, chord_model=None):
    """単位の指定を変える(T55)。body: {spec: [{mi, unit, how}](新しい指定の全部), base_mtime(読み込んだときの units.tsv の更新時刻),
    file_mtime(分析の TSV の更新時刻), overwrite, restore({rows, phrases}: 取り消し・やり直しで分析の TSV をこの中身に戻す),
    source, compare, psource, pcompare(返す画面の選び)}。
    分析の TSV が (b') を元にしていれば、変わった範囲だけ判定し直して書く(人が直した和音は残す。restore があればその中身)。
    確かめが要るときは files.FileExists(409)。返すのは get と同じ画面の中身と units_result(変わった範囲・TSV を書いたか・残した人の行の数)"""
    if not chord_model:
        raise ValueError("(b') ha_direct は使えません(重みの場所がありません)")
    chord_units.load_model(chord_model)
    tpqn, _, measures = read_score(xml)
    old, upath, _, err = units_spec(xml, analysis_dir)
    spec = body.get('spec')
    if not isinstance(spec, list) or not spec:
        raise ValueError('単位の指定(spec)がありません')
    try:
        new = chord_units.normalize([dict(mi=int(r['mi']), unit=str(r['unit']), how=str(r.get('how') or 'prob')) for r in spec],
                                    len(measures))
    except (KeyError, TypeError) as e:
        raise ValueError(f'単位の指定の形が違います: {e}')
    if err:
        old = new   # 読めない指定を置き換えるとき: 判定し直す範囲はない(分析の TSV は変えない)
    sp = shared_path(xml, analysis_dir)
    overwrite = bool(body.get('overwrite'))
    write_file, rows, phrases, regions, kept = follows_ha(sp), None, None, [], 0
    if write_file:
        fm = body.get('file_mtime')
        if not overwrite and (fm is None or abs(float(fm) - os.path.getmtime(sp)) > 1e-6):
            raise files.FileExists(sp, '分析の TSV が、読み込んだ後に別の所で書かれています。単位を変えて判定し直しますか(前のものは .bak に残します)',
                                   suggestion=None)
        if body.get('restore'):
            rows, phrases = body['restore'].get('rows') or [], body['restore'].get('phrases') or []
            regions = [f'{measures[a]["number"]}〜{measures[b - 1]["number"]} 小節' for a, b in chord_units.changed(old, new, measures)]
        else:
            rows, phrases, regions, kept = rejudge(xml, sp, old, new, chord_model)
        hd = header(sp)
        text = build_text(xml, rows, phrases, hd.get('元にした推定', ''), hd.get('expert'), hd.get('元にした句の推定'))
    else:
        regions = [f'{measures[a]["number"]}〜{measures[b - 1]["number"]} 小節' for a, b in chord_units.changed(old, new, measures)]
    chord_units.write_spec(upath, new, measures, tpqn, body.get('base_mtime'), overwrite, chord_units.spec_notes(xml))
    if write_file:
        files.backup(sp)
        files.write_text(sp, text, overwrite=True)
    res = get(xml, body.get('source'), body.get('compare'), analysis_dir, methods_dir, expert_dir, body.get('psource'),
              body.get('pcompare'), chord_model)
    res['units_result'] = dict(regions=regions, file=write_file, kept=kept)
    return res
