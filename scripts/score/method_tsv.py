#!/usr/bin/env python3
"""和声・調・終止・句の推定の手法ごとの結果を、共通の形(T31 の分析の TSV)に書き出す(比べるため。T34)

使い方:
  python3 scripts/score/method_tsv.py auto [楽譜.xml ...]                 # 自作の自動分析(T31 の終止の選び方。既定)
  python3 scripts/score/method_tsv.py auto-phrase-cadence [楽譜.xml ...]  # 自作で、終止を句の境界で選ぶもの(T32 の試み)
  python3 scripts/score/method_tsv.py lbdm [楽譜.xml ...]                 # 物差し: 句の境界だけ(LBDM。T37、baseline_methods.py)
  python3 scripts/score/method_tsv.py music21 [楽譜.xml ...]              # 物差し: 調・和声だけ(music21。T37)
  python3 scripts/score/method_tsv.py music21-simple [楽譜.xml ...]       # 同上で、拍の頭と長い音だけで和音を決めるもの
  python3 scripts/score/method_tsv.py ha_direct[-<単位>][-<まとめ方>][-<1 音の切り口>] [--units [<フォルダ>]] [楽譜.xml ...]
                                                                       # (b') 和音名を直接当てる DNN(T53、score_analysis/chord_dnn.py・chord_units.py)
  python3 scripts/score/method_tsv.py ha_rule_e[-<単位>] --result <Algorithm_E の出力のフォルダ> [楽譜.xml ...]   # (a) Algorithm E(T53)
  python3 scripts/score/method_tsv.py <手法名> --result <結果のファイルかフォルダ> [楽譜.xml ...]   # 外部の手法の結果
  楽譜を指定しなければ PEDB のすべての楽譜(演奏フォルダの *.xml)。--data で PEDB の場所を変えられる
出力: <out>/<手法名>/<楽譜のファイル名(拡張子なし)>.harmony.tsv(既定の out は output/score_analysis/methods)
  形は harmony.py の TSV と同じ(harmony.read で読める)。頭に「# 手法: …」の行を足す。
  すでにあるファイルは、自動の出力のまま(auto-sha1 が合う)なら書き直す。人が直したものは --overwrite のときだけ(.bak を残す)
  比べるのは scripts/score/compare_methods.py

harmonic_analysis の和音名(T53。docs/score_analysis/harmonic_analysis.md の 5 節):
  単位(<単位>): slice(切り口)/ beat / half(半小節)/ measure(小節。省いたときの既定)。まとめ方(<まとめ方>、(b') だけ):
  prob(切り口ごとの確率 × 長さの和。既定)/ vote(切り口ごとに判定して長さの重みで多数決)/ pool(単位の中の音をまとめて 1 回判定)。例: ha_direct、ha_direct-half、ha_direct-slice、ha_rule_e
  1 音の切り口(<1 音の切り口>、(b') だけ。T55): none1(まとめるときに除き、1 音だけの単位は和音なし。既定)/ carry1(同じく除き、前の和音を引き継ぐ)/
  pool1(同じく除き、1 音だけの単位は中の音をまとめて判定)/ keep1(除かない。T53 の ha_direct と同じ)。--units を付けると、楽曲分析アプリで付けた楽譜ごとの単位の指定(<フォルダ>/<楽譜名>.units.tsv。
  既定のフォルダは output/score_analysis)を使う(ファイルのない楽譜は手法名の単位・まとめ方)。判定は楽曲分析アプリと同じ score_analysis/chord_units.py で、
  同じ指定なら同じ結果になる
  和音名(根音 + 種類)だけを出す手法なので、調は自作の自動分析(harmony.py)の局所の調を単位の頭で借り、ローマ数字はそれと単位の頭の最低音
  (和音の音のときだけ転回形にする)から harmony.roman_numeral で作る。TSV の chord の列は和音名(analysis_tsv.SYMBOL の書き方。
  music21 の B/o7 は Bm7b5、F#o は F#dim、B-M7 は Bbmaj7、C+ は C+)。終止・句は推定しない

外部の手法の結果の入口(--result): 外部の手法は、このリポジトリの環境では動かさない(依存が重い・Python の版が合わない)。
別の環境で動かした結果を、まず次の「ラベルの表」(TSV か CSV、1 行目が列名)にしてから、このスクリプトで読む。
手法ごとの出力(AugmentedNet の *_annotated.csv、ChordGNN・AnalysisGNN の注釈つき MusicXML や CSV など)からこの表への変換は、
手法を選んで動かすときに CONVERTERS に関数を足す(関数は (結果のパス, 楽譜のパス) -> 行のリスト。行は下の列の dict)
  位置: bar と beat(MusicXML の measure の number と、小節の中の位置。四分音符単位で頭が 1)か、
        offset(曲頭からの四分音符の数。music21 の offset と同じ。弱起の小節も含めて曲頭が 0)
  key:      局所の調。C, f#, Bb(大文字=長調、小文字=短調)か、'C major' / 'f# minor' / 'C:' / 'f#:' の形
  roman:    ローマ数字。このリポジトリの書き方(harmony.roman_numeral)に合わせる:
            大文字=長三和音・小文字=短三和音、o=減、ø=半減七、+=増、M=長七(IM7)。転回形は 6 64 7 65 43 42。副次は V7/V, viio7/ii。
            短調の音度は自然短音階から(III=短3度上、VI=短6度上、VII=短7度上)。ただし vii(小文字)は導音の和音。
            半音階の和音は bII, bVI, #IV など。増六の和音(It6 など)は比べられない(根音が決まらないものとして数える)
  cadence:  (任意)PAC / IAC / HC / DC / EC / PC。その位置に到着する終止
  phrase:   (任意)空でなければ、その位置から句が始まる。列がなければ「句の推定なし」として扱う
  同じ key と roman が続く行は 1 行にまとめる(時間の格子ごとに出す手法の結果でもよい)
"""
import argparse
import csv
import glob
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'src'))
from music_io import files, musicxml, pedb  # noqa: E402
from score_analysis import chord_dnn, chord_units, harmony  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import baseline_methods  # noqa: E402

DEFAULT_OUT = os.path.join(harmony.DEFAULT_DIR, 'methods')

# 自作の手法: 名前 -> (説明, harmony.P に上書きする値)
BUILTIN = {
    'auto': ('自作の自動分析(score_analysis/harmony.py、phrase.py。終止は T31 の選び方)', {}),
    'auto-phrase-cadence': ('自作の自動分析で、終止を句の境界で選ぶもの(T32 の試み、cad_phrase=True)', {'cad_phrase': True}),
}


# 依存を増やさない物差しの手法(T37、baseline_methods.py): 名前 -> (説明, 楽譜のパス -> ラベルの表の行)。
# 句だけ・調と和声だけの手法なので、TSV には推定したものだけが入る(compare_methods.py では推定しないものは「-」か 0)
BASELINE = {
    'lbdm': ('LBDM(Cambouropoulos 2001)の句の頭だけ。旋律は phrase.melody。'
             f'k={baseline_methods.LBDM_P["k"]}、最小の間隔 {baseline_methods.LBDM_P["min_gap"]} 小節', baseline_methods.lbdm_rows),
    'music21': (f'music21 の floatingKey(windowSize={baseline_methods.M21_P["window"]})と、拍ごとの chordify + '
                'romanNumeralFromChord(拍の中のすべての音)。終止・句はなし', baseline_methods.music21_rows),
    'music21-simple': (f'music21 の floatingKey(windowSize={baseline_methods.M21_P["window"]})と、拍ごとの chordify + '
                       'romanNumeralFromChord(拍の頭で鳴る音と拍の半分以上鳴る音だけ)。終止・句はなし',
                       lambda x: baseline_methods.music21_rows(x, simple=True)),
}


def method_path(method, xml_path, out_dir=None):
    return harmony.default_path(xml_path, os.path.join(out_dir or DEFAULT_OUT, method))


def run_builtin(method, xml_path):
    tpqn, notes, _, measures = musicxml.read(xml_path)
    return harmony.analyze_score(tpqn, list(notes.values()), measures, dict(harmony.P, **BUILTIN[method][1]))


# ---------------------------------------------------------------- 外部の手法の結果の読み込み

_key = chord_units.parse_key_text   # 調の文字列(T55 で score_analysis/chord_units.py に移した)


def read_labels(path, xml_path=None):
    """ラベルの表(TSV か CSV)を行のリストにする(列は上の説明)"""
    text = open(path, encoding='utf-8-sig').read()
    lines = [x for x in text.splitlines() if x.strip() and not x.startswith('#')]
    delim = '\t' if '\t' in lines[0] else ','
    return [{k.strip(): (v or '').strip() for k, v in r.items() if k} for r in csv.DictReader(lines, delimiter=delim)]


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
    import xml.etree.ElementTree as ET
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


def to_text(h, method, note):
    text = harmony.to_text(h)
    head, rest = text.split('\n', 1)
    miss = f"{MISSING}{', '.join(h.missing)}\n" if getattr(h, 'missing', None) else ''
    return f'{head}\n# 手法: {method}({note})。手法の比較用(scripts/score/method_tsv.py、compare_methods.py)\n{miss}{rest}'


def write(h, path, method, note, overwrite=False):
    """書く。自動の出力のまま(auto-sha1 が合う)なら置き換える。人が直したファイルは overwrite のときだけ(.bak を残す)"""
    if os.path.exists(path):
        if harmony.is_edited(path):
            if not overwrite:
                raise files.FileExists(path, f'人が直したファイルなので上書きしません: {path}', suggestion=None)
            files.backup(path)
        overwrite = True
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    return files.write_text(path, to_text(h, method, note), overwrite=overwrite)


def main(argv=None):
    ap = argparse.ArgumentParser(description='手法ごとの和声・調・終止・句の推定を、共通の TSV に書き出す')
    ap.add_argument('method', help='手法の名前(auto、auto-phrase-cadence、lbdm、music21、music21-simple、または外部の手法の名前)')
    ap.add_argument('xml', nargs='*', help='楽譜(MusicXML / .mxl)。省略すると PEDB のすべての楽譜')
    ap.add_argument('--result', help='外部の手法の結果(1 曲ならファイル、複数ならフォルダの中の <楽譜名>.tsv / .csv)')
    ap.add_argument('--format', default='labels', choices=sorted(CONVERTERS), help='外部の手法の結果の形(既定: labels)')
    ap.add_argument('--note', default='', help='TSV の頭に書く手法の説明(版・設定など)')
    ap.add_argument('--data', help='PEDBのフォルダ(既定: 環境変数 PEDB_DIR か リポジトリ直下の data)')
    ap.add_argument('--out', default=DEFAULT_OUT, help='出力フォルダ(既定: output/score_analysis/methods)')
    ap.add_argument('--overwrite', action='store_true', help='人が直したファイルも書き直す(元は .bak に残す)')
    ap.add_argument('--model', help="(b') ha_direct の重み(既定: 環境変数 CHORD_DNN_MODEL か models/ha_direct_bcmcl.npz)")
    ap.add_argument('--units', nargs='?', const='', default=None,
                    help="(b') ha_direct の単位の指定(T55)を楽譜ごとのファイル <フォルダ>/<楽譜名>.units.tsv から読む(楽曲分析アプリで付けたもの。"
                         'フォルダを省くと output/score_analysis)。ファイルのない楽譜は手法名の単位・まとめ方')
    a = ap.parse_args(argv)
    direct = a.method.split('-')[0] == HA_DIRECT
    if a.method.split('-')[0] == HA_RULE_E:
        a.format = HA_RULE_E
    if is_ha(a.method):
        try:
            unit, how, single = ha_options3(a.method)
        except ValueError as e:
            ap.error(str(e))
    if a.method not in BUILTIN and a.method not in BASELINE and not direct and not a.result:
        ap.error(f'{a.method} は自作の手法ではありません。外部の手法なら --result で結果を渡してください')
    paths = a.xml or sorted(glob.glob(os.path.join(pedb.data_dir(a.data), '*-p[0-9]', '*.xml')))
    model = None
    if direct:
        try:
            model = chord_units.load_model(a.model)
        except FileNotFoundError as e:
            ap.error(str(e))
        meta = model.meta
        note = a.note or (f"(b') 和音名を直接当てる DNN(score_analysis/chord_dnn.py、重み {os.path.basename(chord_dnn.model_path(a.model))}、"
                          f"{meta.get('created', '')} に BCMCL 全曲で学習)。単位 {unit}・まとめ方 {how}・1 音の切り口 {single}"
                          + ('(単位の指定のファイルがあればそれ)' if a.units is not None else '') + '。調は自作の自動分析の局所の調')
    elif is_ha(a.method):
        note = a.note or (f'(a) harmonic_analysis の Algorithm E(voice ごとのパートに分けた楽譜、split_voices.py)。単位 {unit}'
                          f'(切り口の和音名の長さの多数決)。調は自作の自動分析の局所の調')
    else:
        note = a.note or (BUILTIN[a.method][0] if a.method in BUILTIN else BASELINE[a.method][0] if a.method in BASELINE
                          else f'外部の手法の結果({a.format})')
    done, counts = set(), dict(written=0, edited=0, missing=0)
    for x in paths:
        out = method_path(a.method, x, a.out)
        if out in done:   # 同じ名前の楽譜(PEDB の奏者ごとの楽譜)は最初のものだけ(analyze_harmony.py と同じ)
            continue
        done.add(out)
        if a.method in BUILTIN:
            h = run_builtin(a.method, x)
        elif direct:
            spec = None
            if a.units is not None:
                tpqn, _, _, measures = musicxml.read(x)
                spec = chord_units.read_spec(chord_units.spec_path(x, a.units or None), measures, tpqn)
            h = rows_to_harmony(ha_direct_rows(x, a.method, model, spec), x)
        elif a.format == HA_RULE_E:
            res = find_result(a.result, x)
            if res is None:
                counts['missing'] += 1
                continue
            h = rows_to_harmony(ha_rule_e_rows(res, x, a.method), x)
        elif a.method in BASELINE and not a.result:
            h = rows_to_harmony(BASELINE[a.method][1](x), x)
        else:
            res = find_result(a.result, x)
            if res is None:
                counts['missing'] += 1
                continue
            h = rows_to_harmony(CONVERTERS[a.format](res, x), x)
        try:
            write(h, out, a.method, note, a.overwrite)
            counts['written'] += 1
        except files.FileExists as e:
            print(e.message)
            counts['edited'] += 1
    print(f"{a.method}: {len(done)} 曲、書いた {counts['written']}、人が直したので書かなかった {counts['edited']}"
          + (f"、結果がない {counts['missing']}" if counts['missing'] else '') + f" -> {os.path.join(a.out, a.method)}")


if __name__ == '__main__':
    main()
