"""和声・調・終止・句の推定の手法を走らせ、手法ごとの結果(methods/<手法>/<楽譜名>.harmony.tsv)を作る・調べる・消す(T44)

scripts/score/method_tsv.py の中身をここに移した(楽曲分析アプリの手法のタブからも走らせるため)。method_tsv.py は引数を読んでここを呼ぶ薄い入口で、
コマンドの動作と出力は移す前と同じ(tests/test_methods.py で確かめる)。手法の一覧と説明は docs/score_analysis/methods.md・app_spec.md の「手法のタブ」。

手法(名前):
  auto                 自作の自動分析(harmony.py、phrase.py。T31 の終止の選び方)
  auto-phrase-cadence  自作で、終止を句の境界で選ぶもの(T32 の試み)
  lbdm                 物差し: 句の頭だけ(LBDM。T37、baselines.py)
  music21 / music21-simple   物差し: 調・和声だけ(music21。T37。music21 が入っているときだけ)
  ha_direct[-<単位>][-<まとめ方>][-<1 音の切り口>]   (b') 和音名を直接当てる DNN(T53・T55。重み models/ha_direct_bcmcl.npz が要る)
  ha_rule_e[-<単位>]   (a) Algorithm E(T53)。harmonic_analysis の出力(--result)を読む。アプリは手法のタブの「結果を読み込む」(T61)
  そのほかの名前        外部の手法の結果(--result の「ラベルの表」)。同じく手法のタブの「結果を読み込む」(T61)から作れる
書き込みの規則(今までと同じ): すでにあるファイルは、自動の出力のまま(auto-sha1 が合う)なら書き直す。人が直したもの(合わない)は
overwrite のときだけ(.bak を残す)。消すのも同じで、人が直したものは confirm のときだけ(.bak に残してから消す)。
"""
import csv
import glob
import importlib.util
import os
import re
import time
import xml.etree.ElementTree as ET

from music_io import files, musicxml
from score_analysis import baselines, chord_dnn, chord_units, harmony

DEFAULT_OUT = os.path.join(harmony.DEFAULT_DIR, 'methods')
ESTIMATES = ('調・和声', '終止', '句')   # 手法が推定するもの(TSV の頭の「# 推定しないもの:」はこの中の推定しないもの)

# 自作の手法: 名前 -> (説明, harmony.P に上書きする値)
BUILTIN = {
    'auto': ('自作の自動分析(score_analysis/harmony.py、phrase.py。終止は T31 の選び方)', {}),
    'auto-phrase-cadence': ('自作の自動分析で、終止を句の境界で選ぶもの(T32 の試み、cad_phrase=True)', {'cad_phrase': True}),
}

# 依存を増やさない物差しの手法(T37、baselines.py): 名前 -> (説明, 楽譜のパス -> ラベルの表の行)。
# 句だけ・調と和声だけの手法なので、TSV には推定したものだけが入る(compare_methods.py では推定しないものは「-」か 0)
BASELINE = {
    'lbdm': ('LBDM(Cambouropoulos 2001)の句の頭だけ。旋律は phrase.melody。'
             f'k={baselines.LBDM_P["k"]}、最小の間隔 {baselines.LBDM_P["min_gap"]} 小節', baselines.lbdm_rows),
    'music21': (f'music21 の floatingKey(windowSize={baselines.M21_P["window"]})と、拍ごとの chordify + '
                'romanNumeralFromChord(拍の中のすべての音)。終止・句はなし', baselines.music21_rows),
    'music21-simple': (f'music21 の floatingKey(windowSize={baselines.M21_P["window"]})と、拍ごとの chordify + '
                       'romanNumeralFromChord(拍の頭で鳴る音と拍の半分以上鳴る音だけ)。終止・句はなし',
                       lambda x: baselines.music21_rows(x, simple=True)),
}


def method_path(method, xml_path, out_dir=None):
    return harmony.default_path(xml_path, os.path.join(out_dir or DEFAULT_OUT, method))


def run_builtin(method, xml_path):
    tpqn, notes, _, measures = musicxml.read(xml_path)
    return harmony.analyze_score(tpqn, list(notes.values()), measures, dict(harmony.P, **BUILTIN[method][1]))


# ---------------------------------------------------------------- 外部の手法の結果の読み込み

_key = chord_units.parse_key_text   # 調の文字列(T55 で score_analysis/chord_units.py に移した)


def read_labels(path, xml_path=None):
    """ラベルの表(TSV か CSV)を行のリストにする(列は scripts/score/method_tsv.py の説明)"""
    text = open(path, encoding='utf-8-sig').read()
    lines = [x for x in text.splitlines() if x.strip() and not x.startswith('#')]
    delim = '\t' if '\t' in lines[0] else ','
    rows = [{k.strip(): (v or '').strip() for k, v in r.items() if k} for r in csv.DictReader(lines, delimiter=delim)]
    if rows and not {'key', 'roman', 'cadence', 'phrase'} & set(rows[0]):
        raise ValueError('ラベルの表に key・roman・cadence・phrase のどの列もありません(1 行目は列名)')
    return rows


# ---------------------------------------------------------------- harmonic_analysis の和音名(T53)

HA_DIRECT, HA_RULE_E = 'ha_direct', 'ha_rule_e'


def is_ha(method):
    return method.split('-')[0] in (HA_DIRECT, HA_RULE_E)


SINGLE_TOKENS = {'keep1': 'keep', 'none1': 'none', 'carry1': 'carry', 'pool1': 'pool'}


def ha_options(method):
    """ha_direct-half-pool などの手法名 -> (単位, まとめ方)。単位の既定は小節、まとめ方の既定は prob"""
    unit, how, _ = ha_options3(method)
    return unit, how


def ha_options3(method):
    """手法名 -> (単位, まとめ方, 1 音の切り口の扱い)。1 音の切り口の扱いは -none1(既定)・-carry1・-pool1・-keep1(含める。T53)。chord_units"""
    unit, how, single = 'measure', 'prob', chord_units.DEFAULT_SINGLE
    for part in method.split('-')[1:]:
        if part in chord_dnn.UNITS:
            unit = part
        elif part in chord_dnn.HOWS:
            how = part
        elif part in SINGLE_TOKENS:
            single = SINGLE_TOKENS[part]
        else:
            raise ValueError(f'手法名 {method} の「{part}」が読めません(単位 {"/".join(chord_dnn.UNITS)}、'
                             f'まとめ方 {"/".join(chord_dnn.HOWS)}、1 音の切り口 {"/".join(SINGLE_TOKENS)})')
    return unit, how, single


def ha_name(unit='measure', how='prob', single=chord_units.DEFAULT_SINGLE):
    """(単位, まとめ方, 1 音の切り口) -> 手法名(既定の部分は省く。切り口の単位ではまとめ方を書かない)。ha_options3 の逆"""
    if unit not in chord_dnn.UNITS or how not in chord_dnn.HOWS or single not in chord_units.SINGLES:
        raise ValueError(f'単位・まとめ方・1 音の切り口が読めません: {unit} {how} {single}')
    parts = [HA_DIRECT]
    if unit != 'measure':
        parts.append(unit)
    if how != 'prob' and unit != 'slice':
        parts.append(how)
    if single != chord_units.DEFAULT_SINGLE:
        parts.append(single + '1')
    return '-'.join(parts)


# (b') の和音名を TSV の行にする道は、楽曲分析アプリと共有する(score_analysis/chord_units.py。T55)
roman_of = chord_units.roman_of
chord_rows = chord_units.chord_rows
rows_to_harmony = chord_units.rows_to_harmony


def ha_direct_units(xml_path, method, model=None, spec=None):
    """(b') の単位ごとの和音名 [dict(start, end, cls, bass, ...)](chord_units.judge。重みは models/ha_direct_bcmcl.npz)。
    spec(単位の指定。chord_units の形)を渡すと手法名の単位・まとめ方の代わりにそれを使う(楽曲分析アプリの指定と同じ結果になる)"""
    unit, how, single = ha_options3(method)
    tpqn, notes, _, measures = musicxml.read(xml_path)
    model = model or chord_units.load_model()
    spec = spec or [dict(mi=0, unit=unit, how=how)]
    return chord_units.judge(tpqn, list(notes.values()), measures, model, spec, single), measures, tpqn


def ha_direct_rows(xml_path, method=HA_DIRECT, model=None, spec=None):
    units, measures, tpqn = ha_direct_units(xml_path, method, model, spec)
    return chord_rows(xml_path, units, measures, tpqn)


def read_ha_xml(path):
    """harmonic_analysis の和音名を付けた MusicXML(最後のパートが和音をまとめた段)-> [(位置(四分音符), 長さ, [和音名])]。
    和音名のない切り口は直前の和音名を引き継ぐ(BCMCL の約束)"""
    part = ET.parse(path).getroot().findall('part')[-1]
    out, pos, div, prev = [], 0.0, 1, []
    for m in part.findall('measure'):
        cur = mx = 0
        for el in m:
            if el.tag == 'attributes' and el.find('divisions') is not None:
                div = int(el.findtext('divisions'))
            elif el.tag == 'backup':
                cur -= int(el.findtext('duration'))
            elif el.tag == 'forward':
                cur += int(el.findtext('duration'))
                mx = max(mx, cur)
            elif el.tag == 'note' and el.find('chord') is None:
                d = int(el.findtext('duration') or 0)
                if el.find('rest') is None and el.find('grace') is None:
                    texts = [(ly.findtext('text') or '').strip() for ly in el.findall('lyric')]
                    labs = [t for t in texts if t and t[0].isalpha() and t[0].isupper()]
                    prev = labs or prev
                    out.append((pos + cur / div, d / div, list(prev)))
                cur += d
                mx = max(mx, cur)
        pos += mx / div
    return out


def ha_rule_e_units(path, xml_path, method=HA_RULE_E):
    """(a) Algorithm E の出力 -> 単位ごとの和音名 [dict(start, end, cls, bass)]。切り口の和音名(2 つあれば 1 つ目)を、
    単位の中で重なる長さの重みで多数決する(単位が slice なら切り口のまま)。低音は単位の頭の最低音(楽譜から)"""
    unit, _ = ha_options(method)
    tpqn, notes, _, measures = musicxml.read(xml_path)
    first = measures[0]['start']
    sl = []
    for q, d, labs in read_ha_xml(path):
        cls = next((c for c in map(chord_dnn.name_to_class, labs) if c), None)
        sl.append(dict(start=first + round(q * tpqn), end=first + round((q + d) * tpqn), cls=cls or 'none'))
    if unit == 'slice':
        units = [(s['start'], s['end'], False) for s in sl]
        cls = [s['cls'] if s['cls'] != 'none' else None for s in sl]
    else:
        units = chord_dnn.score_units(tpqn, measures, unit)
        cls = chord_dnn.vote(sl, [s['cls'] for s in sl], units)
    heads = chord_dnn.pool(chord_dnn.score_slices(tpqn, list(notes.values()), measures), units)
    return [dict(start=a, end=b, cls=c, bass=h['bass'] if h else None) for (a, b, _), c, h in zip(units, cls, heads)], measures, tpqn


def ha_rule_e_rows(path, xml_path, method=HA_RULE_E):
    units, measures, tpqn = ha_rule_e_units(path, xml_path, method)
    return chord_rows(xml_path, units, measures, tpqn)


# 手法ごとの出力 -> 行のリスト。外部の手法を選んで動かしたら、ここに足す
CONVERTERS = {
    'labels': read_labels,
    HA_RULE_E: ha_rule_e_rows,   # (a) Algorithm E の和音名つきの MusicXML(単位は手法名で選ぶので、呼ぶときに method を渡す)
}


def find_result(result, xml_path):
    """--result がフォルダなら、その中の <楽譜名>.*(tsv / csv / txt)か、<楽譜名>_*.xml(harmonic_analysis の出力。1 つだけのとき)"""
    if not os.path.isdir(result):
        return result
    stem = os.path.splitext(os.path.basename(xml_path))[0]
    for ext in ('.tsv', '.csv', '.txt'):
        p = os.path.join(result, stem + ext)
        if os.path.exists(p):
            return p
    xs = glob.glob(os.path.join(glob.escape(result), glob.escape(stem) + '_*.xml'))
    return xs[0] if len(xs) == 1 else None


MISSING = '# 推定しないもの: '


SOURCE, LOADED = '読み込み元', '読み込み日時'   # 結果のファイルを読み込んだ手法の TSV の頭に書く記録(T61)


def to_text(h, method, note, source=None):
    """source: 結果を読み込んだ元のパス(T61)。あれば頭に「# 読み込み元:」と「# 読み込み日時:」を足す"""
    text = harmony.to_text(h)
    head, rest = text.split('\n', 1)
    miss = f"{MISSING}{', '.join(h.missing)}\n" if getattr(h, 'missing', None) else ''
    src = f"# {SOURCE}: {source}\n# {LOADED}: {time.strftime('%Y-%m-%d %H:%M')}\n" if source else ''
    return f'{head}\n# 手法: {method}({note})。手法の比較用(scripts/score/method_tsv.py、compare_methods.py)\n{src}{miss}{rest}'


def write(h, path, method, note, overwrite=False, source=None):
    """書く。自動の出力のまま(auto-sha1 が合う)なら置き換える。人が直したファイルは overwrite のときだけ(.bak を残す)"""
    if os.path.exists(path):
        if harmony.is_edited(path):
            if not overwrite:
                raise files.FileExists(path, f'人が直したファイルなので上書きしません: {path}', suggestion=None)
            files.backup(path)
        overwrite = True
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    return files.write_text(path, to_text(h, method, note, source), overwrite=overwrite)


# ---------------------------------------------------------------- 結果のファイルを読み込む(楽曲分析アプリ。T61)

NAME_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$')
RESULT_EXTS = {'labels': ('.tsv', '.csv', '.txt'), HA_RULE_E: ('.xml', '.musicxml')}
MAX_RESULT_BYTES = 64 * 1024 * 1024   # 結果のファイル 1 つの大きさの上限(フォルダの中のものは数えない)


def reserved_names():
    """自作の手法の名前(外部の結果で上書きできない)。大文字小文字を区別しないファイルシステムでも衝突しないよう casefold で比べる"""
    return {n.casefold() for n in list(BUILTIN) + list(BASELINE) + list(CATALOG)}


def check_import_name(method):
    """読み込みの手法名を確かめる。ValueError(画面に出す言葉)。ha_rule_e[-<単位>] は Algorithm E、そのほかは外部の手法"""
    if not isinstance(method, str) or not NAME_RE.match(method):
        raise ValueError(f'手法の名前が使えません: {str(method)[:40]!r}(英数字・_・- だけ、先頭は英数字、64 字まで)')
    base = method.split('-')[0]
    if base == HA_RULE_E:
        ha_options3(method)
    elif method.casefold() in reserved_names() or base.casefold() in (HA_DIRECT, HA_RULE_E):
        raise ValueError(f'{method} は自作の手法の名前なので、外部の結果で上書きできません。別の名前にしてください')


def check_import(method, result, fmt='labels'):
    """結果のパスと形を確かめて (形, 絶対パス) を返す。ValueError(画面に出す言葉)。読むだけで、ファイルの中身はここでは読まない"""
    check_import_name(method)
    fmt = HA_RULE_E if method.split('-')[0] == HA_RULE_E else (fmt or 'labels')
    if fmt not in CONVERTERS:
        raise ValueError(f'結果の形が読めません: {str(fmt)[:40]}(使えるもの: {", ".join(sorted(CONVERTERS))})')
    if not isinstance(result, str) or not result.strip():
        raise ValueError('結果のパスを指定してください')
    result = result.strip()
    if not os.path.isabs(os.path.expanduser(result)):
        raise ValueError('結果のパスは絶対パスで指定してください(~ から始めてもよい)')
    path = os.path.abspath(os.path.expanduser(result))
    if not os.path.exists(path):
        raise ValueError(f'結果のパスがありません: {path}')
    if os.path.isdir(path):
        if not os.access(path, os.R_OK | os.X_OK):
            raise ValueError(f'結果のフォルダを読めません: {path}')
    elif os.path.isfile(path):
        exts = RESULT_EXTS.get(fmt, ())
        if exts and os.path.splitext(path)[1].lower() not in exts:
            raise ValueError(f'結果のファイルの拡張子が違います(使えるもの: {" ".join(exts)}): {os.path.basename(path)}')
        if not os.access(path, os.R_OK):
            raise ValueError(f'結果のファイルを読めません: {path}')
        if os.path.getsize(path) > MAX_RESULT_BYTES:
            raise ValueError(f'結果のファイルが大きすぎます(上限 {MAX_RESULT_BYTES // 1024 // 1024} MB): {os.path.basename(path)}')
    else:
        raise ValueError(f'結果のパスがファイルでもフォルダでもありません: {path}')
    return fmt, path


def explain(e):
    """結果を読めなかった理由を、ファイルの中身を含めずに短く言う(画面に返すのはこれだけ)"""
    if isinstance(e, KeyError):
        return f'必要な列・項目がありません: {str(e.args[0])[:40] if e.args else ""}'
    if isinstance(e, UnicodeDecodeError):
        return '文字として読めません(UTF-8 の表ではありません)'
    if isinstance(e, ET.ParseError):
        return 'MusicXML(XML)として読めません'
    if isinstance(e, (IndexError, csv.Error)):
        return '表として読めません(空・列の区切りなど)'
    if isinstance(e, PermissionError):
        return '読む権限がありません'
    if isinstance(e, FileNotFoundError):
        return 'ファイルがありません'
    if type(e) is ValueError:   # このリポジトリの検査の言葉(行・列の位置を言う)。長いものは切る
        return str(e)[:120]
    return f'形が読めません({type(e).__name__})'


# ---------------------------------------------------------------- 手法を走らせる(コマンドとアプリで共通)

def check(method, result=None):
    """手法名を確かめる。読めなければ ValueError(コマンドでは使い方の誤り、アプリでは 400)"""
    if is_ha(method):
        ha_options3(method)
    if method not in BUILTIN and method not in BASELINE and method.split('-')[0] != HA_DIRECT and not result:
        raise ValueError(f'{method} は自作の手法ではありません。外部の手法なら --result で結果を渡してください')


def default_note(method, model=None, model_path=None, units=None, fmt='labels'):
    """TSV の頭の「# 手法:」に書く説明(method_tsv.py と同じ)。model: (b') の重み(chord_units.load_model の戻り値)"""
    direct = method.split('-')[0] == HA_DIRECT
    if direct:
        unit, how, single = ha_options3(method)
        meta = model.meta if model is not None else {}
        return (f"(b') 和音名を直接当てる DNN(score_analysis/chord_dnn.py、重み {os.path.basename(chord_dnn.model_path(model_path))}、"
                f"{meta.get('created', '')} に BCMCL 全曲で学習)。単位 {unit}・まとめ方 {how}・1 音の切り口 {single}"
                + ('(単位の指定のファイルがあればそれ)' if units is not None else '') + '。調は自作の自動分析の局所の調')
    if is_ha(method):
        unit, _, _ = ha_options3(method)
        return (f'(a) harmonic_analysis の Algorithm E(voice ごとのパートに分けた楽譜、split_voices.py)。単位 {unit}'
                f'(切り口の和音名の長さの多数決)。調は自作の自動分析の局所の調')
    return (BUILTIN[method][0] if method in BUILTIN else BASELINE[method][0] if method in BASELINE
            else f'外部の手法の結果({fmt})')


def compute(method, xml_path, model=None, units=None, result=None, fmt='labels'):
    """1 つの楽譜で手法を走らせた Harmony。外部の手法・ha_rule_e で結果がなければ None。
    units: (b') の単位の指定のファイルのフォルダ(None なら使わない、'' なら既定の output/score_analysis)"""
    if is_ha(method) and method.split('-')[0] == HA_RULE_E:
        fmt = HA_RULE_E
    if method in BUILTIN:
        return run_builtin(method, xml_path)
    if method.split('-')[0] == HA_DIRECT:
        spec = None
        if units is not None:
            tpqn, _, _, measures = musicxml.read(xml_path)
            spec = chord_units.read_spec(chord_units.spec_path(xml_path, units or None), measures, tpqn)
        return rows_to_harmony(ha_direct_rows(xml_path, method, model, spec), xml_path)
    if fmt == HA_RULE_E:
        res = find_result(result, xml_path)
        return None if res is None else rows_to_harmony(ha_rule_e_rows(res, xml_path, method), xml_path)
    if method in BASELINE and not result:
        return rows_to_harmony(BASELINE[method][1](xml_path), xml_path)
    res = find_result(result, xml_path)
    return None if res is None else rows_to_harmony(CONVERTERS[fmt](res, xml_path), xml_path)


def run(method, paths, out_dir=None, overwrite=False, model=None, model_path=None, units=None, result=None, fmt='labels',
        note='', log=print, progress=None, cancelled=None, source=None):
    """楽譜の並び paths で手法を走らせて書く(同じファイル名の楽譜は最初のものだけ)。
    人が直したファイルは overwrite でなければ書かず log に出す。progress(済んだ数, 全体, 楽譜のパス) は 1 曲ごと、
    cancelled() が真なら次の楽譜の前で止める。result があるときは、結果を読めなかった楽譜は log に理由を出して数え(failed)、続ける。
    source は TSV の頭に書く読み込み元(既定は result の絶対パス。T61)。
    戻り値: dict(n=曲の数, written, edited, missing, failed, stopped, edited_paths)"""
    out_dir = out_dir or DEFAULT_OUT
    if method.split('-')[0] == HA_RULE_E:
        fmt = HA_RULE_E
    if method.split('-')[0] == HA_DIRECT and model is None:
        model = chord_units.load_model(model_path)
    note = note or default_note(method, model, model_path, units, fmt)
    todo, done = [], set()
    for x in paths:
        out = method_path(method, x, out_dir)
        if out in done:   # 同じ名前の楽譜(PEDB の奏者ごとの楽譜)は最初のものだけ(analyze_harmony.py と同じ)
            continue
        done.add(out)
        todo.append((x, out))
    source = source or (os.path.abspath(result) if result else None)
    counts = dict(n=len(todo), written=0, edited=0, missing=0, failed=0, stopped=False, edited_paths=[])
    for k, (x, out) in enumerate(todo):
        if cancelled is not None and cancelled():
            counts['stopped'] = True
            break
        if progress:
            progress(k, len(todo), x)
        try:
            h = compute(method, x, model, units, result, fmt)
        except Exception as e:
            if not result:
                raise
            log(f'{os.path.basename(x)}: 結果を読めませんでした。{explain(e)}')
            counts['failed'] += 1
            continue
        if h is None:
            counts['missing'] += 1
            continue
        try:
            write(h, out, method, note, overwrite, source if result else None)
            counts['written'] += 1
        except files.FileExists as e:
            log(e.message)
            counts['edited'] += 1
            counts['edited_paths'].append(out)
    if progress and not counts['stopped']:
        progress(len(todo), len(todo), None)
    return counts


# ---------------------------------------------------------------- 手法の一覧(楽曲分析アプリの手法のタブ)

def music21_available():
    return importlib.util.find_spec('music21') is not None


def describe(method, model_path=None):
    """手法の説明: dict(name, family, note, estimates [推定するもの], runnable, reason)。
    runnable はこの環境で依存を足さずにアプリから作れるか。作れないなら reason に理由(画面に出す)"""
    base = method.split('-')[0]
    d = dict(name=method, family='', note='', estimates=list(ESTIMATES), runnable=True, importable=False, reason='')
    if method in BUILTIN:
        d.update(family='自作', note=BUILTIN[method][0])
    elif method == 'lbdm':
        d.update(family='物差し', note=BASELINE[method][0], estimates=['句'])
    elif method in ('music21', 'music21-simple'):
        d.update(family='物差し', note=BASELINE[method][0], estimates=['調・和声'])
        if not music21_available():
            d.update(runnable=False, reason='music21 が入っていません(uv sync --locked --all-extras)')
    elif base == HA_DIRECT:
        d.update(family="(b') harmonic_analysis", estimates=['調・和声'])
        try:
            unit, how, single = ha_options3(method)
            d['note'] = (f"(b') 和音名を直接当てる DNN。単位 {chord_units.UNIT_JA[unit]}・まとめ方 {how}・1 音の切り口 {single}。"
                         '調は自作の自動分析の局所の調。終止・句は推定しない')
        except ValueError as e:
            d.update(runnable=False, reason=str(e))
            return d
        if not os.path.exists(chord_dnn.model_path(model_path)):
            d.update(runnable=False, reason=f'重みがありません: {chord_dnn.model_path(model_path)}(docs/score_analysis/harmonic_analysis.md)')
    elif base == HA_RULE_E:
        d.update(family="(a) harmonic_analysis", estimates=['調・和声'], runnable=False,
                 note='(a) harmonic_analysis の Algorithm E の和音名。調は自作の自動分析の局所の調',
                 importable=True,
                 reason='harmonic_analysis(リポジトリの外、別の環境)の出力が要るので、「結果を読み込む」(T61)か、コマンドで: '
                        f'python3 scripts/score/method_tsv.py {method} --result <Algorithm_E の出力のフォルダ>')
    else:
        d.update(family='外部', note='外部の手法の結果', runnable=False, importable=True,
                 reason='外部の手法は別の環境で動かした結果を読むので、「結果を読み込む」(T61)か、コマンドで: '
                        f'python3 scripts/score/method_tsv.py {method} --result <結果のフォルダ>')
    return d


CATALOG = ['auto', 'auto-phrase-cadence', 'lbdm', 'music21', 'music21-simple', HA_DIRECT, HA_RULE_E]


def header(path):
    """TSV の頭の注記 '# 名前: 値' の辞書(最初の値)"""
    out = {}
    with open(path, encoding='utf-8-sig') as f:
        for line in f:
            if not line.startswith('#'):
                break
            if ':' in line and not line.startswith('#  '):
                k, v = line[1:].split(':', 1)
                out.setdefault(k.strip(), v.strip())
    return out


def stem_of(xml_path):
    return os.path.basename(harmony.default_path(xml_path))


def folders(out_dir):
    out_dir = out_dir or DEFAULT_OUT
    if not os.path.isdir(out_dir):
        return []
    return sorted(d for d in os.listdir(out_dir) if os.path.isdir(os.path.join(out_dir, d)) and not d.startswith('.'))


def listing(out_dir, xml_paths, model_path=None, current=None):
    """手法の一覧: 既知の手法(CATALOG)と、out_dir にフォルダのある手法。手法ごとに describe の項目と、
    結果の数(xml_paths の楽譜のうち結果のある数・人が直した数)、作った日時(結果のファイルの更新時刻の最も新しいもの)、
    TSV の頭の説明(最も新しいファイルの「# 手法:」)・推定しないもの、current(楽譜のパス)の結果の有無(''/'auto'/'edited')"""
    out_dir = out_dir or DEFAULT_OUT
    names = list(CATALOG) + [m for m in folders(out_dir) if m not in CATALOG]
    stems = sorted({stem_of(x) for x in xml_paths})
    cur = stem_of(current) if current else None
    rows = []
    for m in names:
        d = describe(m, model_path)
        mdir = os.path.join(out_dir, m)
        have = edited = 0
        newest, newest_path = None, None
        present = set(os.listdir(mdir)) if os.path.isdir(mdir) else set()
        for s in stems:
            if s in present:
                have += 1
        all_files = sorted(p for p in present if p.endswith('.harmony.tsv'))
        for p in all_files:
            full = os.path.join(mdir, p)
            mt = os.path.getmtime(full)
            if newest is None or mt > newest:
                newest, newest_path = mt, full
        for s in stems:
            if s in present and harmony.is_edited(os.path.join(mdir, s)):
                edited += 1
        info = header(newest_path) if newest_path else {}
        miss = [x.strip() for x in info.get('推定しないもの', '').split(',') if x.strip()]
        if newest_path:
            d['estimates'] = [e for e in ESTIMATES if e not in miss]
        state = ''
        if cur and cur in present:
            state = 'edited' if harmony.is_edited(os.path.join(mdir, cur)) else 'auto'
        rows.append(dict(d, folder=os.path.isdir(mdir), files=len(all_files), have=have, total=len(stems), edited=edited,
                         created=newest, created_text=time.strftime('%Y-%m-%d %H:%M', time.localtime(newest)) if newest else '',
                         header_note=info.get('手法', ''), source=info.get(SOURCE, ''), loaded=info.get(LOADED, ''), current=state))
    return rows


def plan_delete(method, xml_paths, out_dir=None):
    """消す対象: (自動の出力のまま [パス], 人が直した [パス])。同じファイル名は 1 つ"""
    seen, auto, edited = set(), [], []
    for x in xml_paths:
        p = method_path(method, x, out_dir)
        if p in seen or not os.path.exists(p):
            continue
        seen.add(p)
        (edited if harmony.is_edited(p) else auto).append(p)
    return auto, edited


def delete(method, xml_paths, out_dir=None, confirm=False):
    """手法の結果を消す。人が直したものがあれば confirm でなければ何も消さずに FileExists(409。extra に edited のパス)。
    confirm なら人が直したものは .bak に残してから消す。手法のフォルダが空になればフォルダも消す。戻り値: dict(deleted, backed_up)"""
    out_dir = out_dir or DEFAULT_OUT
    auto, edited = plan_delete(method, xml_paths, out_dir)
    if edited and not confirm:
        raise files.FileExists(edited[0], f'人が直した結果が {len(edited)} 個あります。消すなら確かめてください(.bak に残します)',
                               suggestion=None, extra=dict(edited=edited, auto=len(auto), kind='delete'))
    bak = []
    for p in edited:
        bak.append(files.backup(p))
        os.remove(p)
    for p in auto:
        os.remove(p)
    mdir = os.path.join(out_dir, method)
    if os.path.isdir(mdir) and not os.listdir(mdir):
        os.rmdir(mdir)
    return dict(deleted=len(auto) + len(edited), backed_up=bak)
