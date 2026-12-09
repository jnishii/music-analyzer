"""和音の判定の単位の指定と、指定どおりの (b') ha_direct の判定(T55)。楽曲分析アプリと scripts/score/method_tsv.py が共有する

単位の指定(spec): 「区間ごとの単位とまとめ方」の並び。区間は小節の頭から始まり、次の区間の頭(なければ曲の終わり)まで続く。
全曲の指定は 1 区間。区間の境目は小節の頭だけ(拍の途中で区切ると、単位が区間で切れて前後の区間の結果まで変わるため)。
    [dict(mi=小節の添字(musicxml.read の小節の順。0 から), unit=単位, how=まとめ方)]
  単位   measure 小節(既定)/ half 半小節 / beat 拍 / slice 切り口(新しい音ごと。コラールの学習の単位)。
         拍・半小節の決め方は chord_dnn.score_units(拍子は小節ごと、弱起・分けた小節は拍子どおりの小節の中の位置)
  まとめ方 prob 切り口ごとの確率 × 重なる長さの和(既定)/ vote 切り口ごとの判定の長さの多数決 / pool 単位の中の音をまとめて 1 回判定。
         切り口の単位ではまとめ方は使わない
保存: 楽譜ごとの小さな TSV <分析の置き場所>/<楽譜のファイル名>.units.tsv(1 行が 1 区間。人の指定なので自動では書かない。
  書くのは楽曲分析アプリだけで、読み込んだ後に別の所で書かれていれば確かめ(409)、1 世代前を .bak に残す)。ファイルがなければ全曲が小節・prob。

1 音の切り口(鳴っている音高クラスが 1 つの切り口。オクターブの重なりも 1 つ)の扱い(single):
  none   まとめるとき(prob・vote)に除き、単位の中が 1 音の切り口だけなら和音なし(既定。harmonic_analysis.md の 6 節で PEDB の 5 曲を見て決めた)
  carry  同じく除き、1 音の切り口だけの単位は前の単位の和音を引き継ぐ
  pool   同じく除き、1 音の切り口だけの単位は単位の中の音をまとめて 1 回判定する(旋律の輪郭。音高クラスが 1 つだけなら和音なし)
  keep   除かない(T53 の ha_direct と同じ)
  まとめ方 pool は 1 音の切り口の音もまとめる(音の集まりとしては和音の手がかりなので)。単位の中が 1 音の切り口だけのときは上と同じ。
  切り口の単位では、1 音の切り口を carry なら前の切り口の和音、none・pool なら和音なしにする

判定は、楽譜全体の切り口の確率を 1 回求め(前後 1 つの切り口を入力に並べるので区間の境目でも同じ)、区間ごとに単位とまとめ方で集める。
pool は単位の種類ごとに楽譜全体の単位の並びで判定する(前後の単位を入力に並べる。区間で切らない)ので、区間の単位とまとめ方の結果は
ほかの区間の指定に左右されない(ただし single が carry のときの引き継ぎは前の単位の結果による)。
同じ指定なら、楽曲分析アプリ(source 'ha')と method_tsv.py の ha_direct(手法名の単位・まとめ方か --units のファイル)は同じ結果になる。

和音名(根音 + 種類)だけを出すので、調は自作の自動分析(harmony.py)の局所の調を単位の頭で借り、ローマ数字はそれと単位の頭の最低音から作る
(roman_of。T53 と同じ)。終止・句は推定しない。
"""
import functools
import os
import time

from music_io import analysis_tsv, files, musicxml
from score_analysis import chord_dnn, harmony

UNITS = ('measure', 'half', 'beat', 'slice')
HOWS = ('prob', 'vote', 'pool')
SINGLES = ('none', 'carry', 'pool', 'keep')
DEFAULT_UNIT, DEFAULT_HOW, DEFAULT_SINGLE = 'measure', 'prob', 'none'
UNIT_JA = {'measure': '小節', 'half': '半小節', 'beat': '拍', 'slice': '切り口'}
HOW_JA = {'prob': '確率の和', 'vote': '多数決', 'pool': 'まとめて判定'}
SINGLE_JA = {'pool': '1 音の切り口は除き、それだけの単位は単位の中の音をまとめて判定(音高クラスが 1 つなら和音なし)',
             'carry': '1 音の切り口は除き、それだけの単位は前の和音を引き継ぐ', 'none': '1 音の切り口は除き、それだけの単位は和音なし',
             'keep': '1 音の切り口も含める(T53)'}
SPEC_COLUMNS = ['bar', 'beat', 'pos', 'unit', 'how']
SUFFIX = '.units.tsv'

# 楽曲分析アプリの推定の名前((b') を単位の指定どおりに判定したもの。分析の TSV の頭の「元にした推定」もこれで始まる)
HA_LABEL = "(b') ha_direct"


def default_spec():
    return [dict(mi=0, unit=DEFAULT_UNIT, how=DEFAULT_HOW)]


def spec_path(xml_path, analysis_dir=None):
    stem = os.path.splitext(os.path.basename(xml_path))[0]
    return os.path.normpath(os.path.join(analysis_dir or analysis_tsv.DEFAULT_DIR, stem + SUFFIX))


def check_range(unit, how):
    if unit not in UNITS:
        raise ValueError(f'単位「{unit}」が読めません({" / ".join(UNITS)})')
    if how not in HOWS:
        raise ValueError(f'まとめ方「{how}」が読めません({" / ".join(HOWS)})')


def normalize(spec, n_measures):
    """区間の並びを整える: 小節の添字で並べ、同じ小節は後のものを使い、最初の区間を曲の頭に、続く同じ指定はつなぐ。
    切り口の単位のまとめ方は意味がないので prob にそろえる(同じ指定を同じ形にするため)"""
    by = {}
    for r in spec:
        mi = int(r['mi'])
        if not 0 <= mi < n_measures:
            raise ValueError(f'区間の頭の小節(添字 {mi})が楽譜の外です')
        check_range(r['unit'], r['how'])
        by[mi] = dict(mi=mi, unit=r['unit'], how='prob' if r['unit'] == 'slice' else r['how'])
    out = [by[k] for k in sorted(by)]
    if not out:
        return default_spec()
    if out[0]['mi'] != 0:
        out[0] = dict(out[0], mi=0)
    merged = []
    for r in out:
        if merged and (merged[-1]['unit'], merged[-1]['how']) == (r['unit'], r['how']):
            continue
        merged.append(r)
    return merged


def apply_range(spec, a, b, unit, how, n_measures):
    """spec の小節の添字 [a, b)(b は含まない)を unit・how にした新しい spec"""
    if not 0 <= a < b <= n_measures:
        raise ValueError(f'範囲(小節の添字 {a}〜{b})が楽譜の外です')
    spec = normalize(spec, n_measures)

    def at(mi):
        return next(r for r in reversed(spec) if r['mi'] <= mi)
    out = [r for r in spec if r['mi'] < a or r['mi'] >= b]
    out.append(dict(mi=a, unit=unit, how=how))
    if b < n_measures and not any(r['mi'] == b for r in out):
        after = at(b)
        out.append(dict(mi=b, unit=after['unit'], how=after['how']))
    return normalize(out, n_measures)


def ranges(spec, measures):
    """spec -> [(開始の小節の添字, 終わりの小節の添字(含まない), unit, how)]"""
    out = []
    for k, r in enumerate(spec):
        end = spec[k + 1]['mi'] if k + 1 < len(spec) else len(measures)
        out.append((r['mi'], end, r['unit'], r['how']))
    return out


def label(spec, measures):
    """指定の短い説明(推定の名前に付ける): 「小節・確率の和」か「小節・確率の和ほか 2 区間」"""
    r = spec[0]
    head = UNIT_JA[r['unit']] + ('' if r['unit'] == 'slice' else '・' + r['how'])
    return head if len(spec) == 1 else f'{head} ほか {len(spec) - 1} 区間'


def changed(old, new, measures):
    """2 つの spec で単位かまとめ方の違う小節の範囲 [(a, b)](小節の添字、b は含まない)"""
    n = len(measures)

    def per(spec):
        v = [None] * n
        for a, b, u, h in ranges(normalize(spec, n), measures):
            for i in range(a, b):
                v[i] = (u, h)
        return v
    x, y = per(old), per(new)
    out = []
    for i in range(n):
        if x[i] != y[i]:
            if out and out[-1][1] == i:
                out[-1] = (out[-1][0], i + 1)
            else:
                out.append((i, i + 1))
    return out


# ---------------------------------------------------------------- ファイル

HEADER = """\
# 和音の判定の単位の指定(楽曲分析アプリの (a) 和声のタブ、T55)。(b') ha_direct をこの指定どおりに判定する
# 人の指定なので、自動では書き換えない(楽曲分析アプリで変えると、前のものを .bak に残す)
# 1 行が 1 つの区間で、次の行の位置(なければ曲の終わり)まで続く。区間の頭は小節の頭(beat は 1)。全曲の指定は 1 行
# 列
#   bar   小節番号(MusicXML の measure の number)。小節番号が重複する楽譜では空にして pos を使う
#   beat  1(小節の頭)
#   pos   曲頭からの位置(四分音符、参考。bar が空のときだけ使う)
#   unit  measure 小節 / half 半小節 / beat 拍 / slice 切り口(新しい音ごと)
#   how   prob 切り口ごとの確率 × 長さの和 / vote 切り口ごとの判定の多数決 / pool 単位の中の音をまとめて 1 回判定(切り口の単位では使わない)
"""


def _fmt(x):
    return f'{x:.6f}'.rstrip('0').rstrip('.')


def spec_text(spec, measures, tpqn, notes=()):
    count = {}
    for m in measures:
        count[str(m['number'])] = count.get(str(m['number']), 0) + 1
    lines = ['\t'.join(SPEC_COLUMNS)]
    for r in spec:
        m = measures[r['mi']]
        uniq = count[str(m['number'])] == 1
        lines.append('\t'.join([str(m['number']) if uniq else '', '1' if uniq else '', _fmt(m['start'] / tpqn), r['unit'], r['how']]))
    return HEADER + ''.join(f'# {x}\n' for x in notes) + '\n'.join(lines) + '\n'


def read_spec(path, measures, tpqn):
    """単位の指定のファイル -> spec(なければ None)。読めなければ ValueError(何行目の何か)"""
    if not path or not os.path.exists(path):
        return None
    by_num, by_pos = {}, {}
    for i, m in enumerate(measures):
        by_num.setdefault(str(m['number']), i)
        by_pos[round(m['start'] / tpqn, 6)] = i
    head, out = None, []
    for k, line in enumerate(open(path, encoding='utf-8-sig').read().splitlines(), 1):
        if not line.strip() or line.startswith('#'):
            continue
        cells = [x.strip() for x in line.split('\t')]
        if head is None:
            head = cells
            if 'unit' not in head:
                raise ValueError(f'{path}: 見出しの行(bar beat pos unit how)がありません')
            continue
        c = dict(zip(head, cells))
        if c.get('bar'):
            if c['bar'] not in by_num:
                raise ValueError(f'{path} の {k} 行目: 小節 {c["bar"]} がありません')
            if (c.get('beat') or '1') not in ('1', '1.0'):
                raise ValueError(f'{path} の {k} 行目: 区間の頭は小節の頭(beat 1)だけです')
            mi = by_num[c['bar']]
        else:
            try:
                mi = by_pos[round(float(c.get('pos', '')), 6)]
            except (ValueError, KeyError):
                raise ValueError(f'{path} の {k} 行目: 位置(bar か、小節の頭の pos)が読めません')
        unit, how = c.get('unit', ''), c.get('how') or DEFAULT_HOW
        try:
            check_range(unit, how)
        except ValueError as e:
            raise ValueError(f'{path} の {k} 行目: {e}')
        out.append(dict(mi=mi, unit=unit, how=how))
    return normalize(out, len(measures))


def write_spec(path, spec, measures, tpqn, base_mtime=None, overwrite=False, notes=()):
    """単位の指定を書く。すでにあって、読み込んだ時刻(base_mtime)と更新時刻が違えば確かめる(files.FileExists、サーバーは 409)。
    書くたびに 1 世代前を .bak に残す。返すのは書いた後の更新時刻"""
    if os.path.exists(path) and not overwrite:
        if base_mtime is None or abs(float(base_mtime) - os.path.getmtime(path)) > 1e-6:
            raise files.FileExists(path, '単位の指定が、読み込んだ後に別の所で書かれています。上書きしますか(前のものは .bak に残します)',
                                   suggestion=None)
    files.backup(path)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    files.write_text(path, spec_text(spec, measures, tpqn, notes), overwrite=True)
    return os.path.getmtime(path)


# ---------------------------------------------------------------- 判定

@functools.lru_cache(maxsize=4)
def _model(path, mtime):
    return chord_dnn.Model.load(path)


def load_model(path=None):
    """(b') の重み(chord_dnn.model_path の順に探す)。なければ FileNotFoundError(分かる言葉で)"""
    p = os.path.abspath(chord_dnn.model_path(path))
    if not os.path.exists(p):
        raise FileNotFoundError(f"(b') ha_direct の重みがありません: {p}(学習の環境で scripts/score/harmonic_analysis/export_model.py で作り、"
                                'models/ に置くか、環境変数 CHORD_DNN_MODEL で場所を指定します)')
    return _model(p, os.path.getmtime(p))


def is_single(sl):
    """1 音の切り口(鳴っている音高クラスが 1 つ)"""
    return sum(sl['abs']) == 1


def judge(tpqn, notes, measures, model, spec=None, single=DEFAULT_SINGLE):
    """楽譜の和音名を spec どおりに判定する。返すのは単位ごとの
    [dict(start, end(tick), cls(クラス名か None), bass(単位の頭の最低音の音高クラス), unit, how,
          only1(1 音の切り口だけの単位で、single の扱いで決めたか))]"""
    if single not in SINGLES:
        raise ValueError(f'1 音の切り口の扱い「{single}」が読めません({" / ".join(SINGLES)})')
    spec = normalize(spec or default_spec(), len(measures))
    slices = chord_dnn.score_slices(tpqn, notes, measures)
    P = model.proba(chord_dnn.windowed([chord_dnn.feature(sl) for sl in slices])) if slices else None
    labels = [model.classes[j] for j in P.argmax(axis=1)] if slices else []
    probs = [dict(zip(model.classes, row)) for row in P] if slices else []
    multi = [i for i, sl in enumerate(slices) if not is_single(sl)]
    grids, pooled_pred = {}, {}

    def grid(unit):
        if unit not in grids:
            grids[unit] = [(sl['start'], sl['end'], sl['down']) for sl in slices] if unit == 'slice' else \
                chord_dnn.score_units(tpqn, measures, unit)
        return grids[unit]

    def pool_pred(unit):
        if unit not in pooled_pred:
            pooled_pred[unit] = chord_dnn.predict_units(model, slices, grid(unit), 'pool')
        return pooled_pred[unit]

    out = []
    for a, b, unit, how in ranges(spec, measures):
        t0 = measures[a]['start']
        t1 = measures[b]['start'] if b < len(measures) else measures[-1]['start'] + measures[-1]['length']
        idx = [k for k, u in enumerate(grid(unit)) if t0 <= u[0] < t1]
        units = [grid(unit)[k] for k in idx]
        if unit == 'slice':
            cls = [labels[k] if labels[k] != 'none' else None for k in idx]
            kinds = ['single' if is_single(slices[k]) else 'multi' for k in idx]
        else:
            if how == 'pool':
                allp = pool_pred(unit)
                cls = [allp[k] for k in idx]
            elif single == 'keep':
                cls = chord_dnn.vote(slices, labels, units, probs=probs if how == 'prob' else None)
            else:
                ms = [slices[i] for i in multi]
                cls = chord_dnn.vote(ms, [labels[i] for i in multi], units,
                                     probs=[probs[i] for i in multi] if how == 'prob' else None)
            kinds = _kinds(slices, units)
        heads = chord_dnn.pool(slices, units)
        for k, (s, e, _), c, kd, h in zip(idx, units, cls, kinds, heads):
            only1 = single != 'keep' and kd == 'single'
            if only1:
                if single == 'carry':
                    c = out[-1]['cls'] if out else None
                elif single == 'pool' and h and sum(h['abs']) >= 2 and unit != 'slice':
                    c = pool_pred(unit)[k]
                else:
                    c = None
            out.append(dict(start=s, end=e, cls=c, bass=h['bass'] if h else None, unit=unit, how=how, only1=only1))
    return out


def _kinds(slices, units):
    """単位ごとに、中で鳴る切り口が 'multi'(2 音以上のものがある)/ 'single'(1 音のものだけ)/ 'rest'(鳴っていない)"""
    out, i0 = [], 0
    for a, b, _ in units:
        while i0 < len(slices) and slices[i0]['end'] <= a:
            i0 += 1
        kd, i = 'rest', i0
        while i < len(slices) and slices[i]['start'] < b:
            if slices[i]['end'] > a:
                if not is_single(slices[i]):
                    kd = 'multi'
                    break
                kd = 'single'
            i += 1
        out.append(kd)
    return out


# ---------------------------------------------------------------- Harmony にする(method_tsv.py と共有)

def roman_of(cls, bass, key):
    """クラス名(chord_dnn)と最低音の音高クラスと調 -> ローマ数字。最低音が和音の音でなければ基本形とみなす"""
    p = chord_dnn.parse_class(cls)
    if p is None or key is None:
        return 'N'
    r, q = p
    t = chord_dnn.QUALITY[q]
    base = 'M' if t == '+' else t
    pcs = {(r + i) % 12 for i in harmony.CHORD_TYPES[base]}
    rn, _ = harmony.roman_numeral(r, base, bass if bass in pcs else None, *key)
    if t == '+':   # 増三和音: 長三和音の数字に + を付ける(III6 -> III+6)
        i = len(rn) - len(rn.lstrip('b#'))
        while i < len(rn) and rn[i] in 'IViv':
            i += 1
        rn = rn[:i] + '+' + rn[i:]
    return rn


def chord_rows(xml_path, units, measures, tpqn):
    """単位ごとの和音名 [dict(start, end, cls, bass)](tick は musicxml.read の値)-> ラベルの表の行(method_tsv.py の形)。
    調は自作の自動分析(harmony.analyze)の、単位の頭の局所の調"""
    auto = harmony.analyze(xml_path)
    first = measures[0]['start']
    rows = []
    for u in units:
        seg = auto.at(u['start'] / tpqn)
        key = seg['key'] if seg else None
        p = chord_dnn.parse_class(u['cls'])
        rows.append(dict(offset=str((u['start'] - first) / tpqn), key=harmony.key_name(*key) if key else '',
                         roman=roman_of(u['cls'], u.get('bass'), key) if p else 'N',
                         _chord=(p[0], chord_dnn.QUALITY[p[1]]) if p else None, _bass=u.get('bass') if p else None))
    return rows


def parse_key_text(s):
    """'C', 'f#', 'C major', 'f# minor', 'C:', 'f#:' -> (主音, 短調か)。読めなければ None"""
    s = (s or '').strip().rstrip(':').strip()
    parts = s.split()
    if len(parts) == 2 and parts[1].lower() in ('major', 'minor'):
        name = parts[0]
        s = name[0].lower() + name[1:] if parts[1].lower() == 'minor' else name[0].upper() + name[1:]
    s = s.replace('-', 'b') if len(s) > 1 and s[1] == '-' else s   # music21 の綴り(B- = Bb)
    return harmony.parse_key(s)


def rows_to_harmony(rows, xml_path):
    """行のリスト(位置・key・roman・cadence・phrase)を Harmony にする(harmony.read と同じ規則。method_tsv.py の説明の列)"""
    tpqn, _, _, measures = musicxml.read(xml_path)
    if tpqn % 2:   # harmony.read と同じ(八分音符の位置を整数の tick で表す)
        measures = [dict(m, start=m['start'] * 2, length=m['length'] * 2) for m in measures]
        tpqn *= 2
    by_num = {}
    for m in measures:
        by_num.setdefault(str(m['number']), m)
    first = measures[0]['start']
    pts = []
    has_phrase = any('phrase' in r for r in rows)
    for k, r in enumerate(rows):
        if r.get('bar'):
            if r['bar'] not in by_num:
                raise ValueError(f'{k + 2} 行目: 小節 {r["bar"]} がありません')
            start = by_num[r['bar']]['start'] + round((float(r.get('beat') or 1) - 1) * tpqn)
        elif r.get('offset') not in (None, ''):
            start = first + round(float(r['offset']) * tpqn)
        else:
            raise ValueError(f'{k + 2} 行目: 位置(bar と beat か offset)がありません')
        key = parse_key_text(r['key']) if r.get('key') else None
        if r.get('key') and key is None:
            raise ValueError(f'{k + 2} 行目: 調が読めません: {r["key"]}')
        # _chord・_bass は harmonic_analysis の手法だけが渡す(和音名と最低音。TSV の chord・bass の列。T53)
        pts.append((start, k, key, r.get('roman', ''), (r.get('cadence') or '').upper(), bool(r.get('phrase')),
                    r.get('_chord'), r.get('_bass')))
    pts.sort(key=lambda x: x[:2])
    segs, phrases, key, roman = [], set(), None, ''
    end_all = measures[-1]['start'] + measures[-1]['length']
    for start, _, k, rn, cad, ph, ch, bs in pts:
        key, roman = k or key, rn or roman
        if ph:
            phrases.add(start)
        if segs and segs[-1]['start'] == start:   # 同じ位置は後の行で上書き(終止・句は残す)
            segs[-1].update(key=key, roman=roman, function=harmony.function_of(roman, *key) if key else '',
                            cadence=cad or segs[-1]['cadence'], chord=ch, bass=bs)
            continue
        if segs and not cad and not ph and segs[-1]['key'] == key and segs[-1]['roman'] == roman and segs[-1]['chord'] == ch:
            continue
        m = max((x for x in measures if x['start'] <= start), key=lambda x: x['start'], default=measures[0])
        segs.append(dict(start=start, end=end_all, bar=m['number'], beat=(start - m['start']) / tpqn + 1, key=key, roman=roman,
                         function=harmony.function_of(roman, *key) if key else '', cadence=cad, chord=ch, bass=bs))
    for a, b in zip(segs, segs[1:]):
        a['end'] = b['start']
    h = harmony.Harmony(tpqn, segs, source='file', phrases=sorted(phrases) if has_phrase else None)
    # 手法が推定しないもの(TSV の頭に書き、compare_methods.py で「-」にする)
    h.missing = [name for name, gone in (('調・和声', not any(r.get('key') for r in rows)),
                                         ('終止', not any('cadence' in r for r in rows)), ('句', not has_phrase)) if gone]
    return h


def harmony_of(xml_path, spec=None, model=None, single=DEFAULT_SINGLE):
    """楽譜を spec どおりに判定した Harmony(和音・調・ローマ数字。終止・句は推定しない: h.missing)と、単位ごとの結果"""
    tpqn, notes, _, measures = musicxml.read(xml_path)
    model = model or load_model()
    units = judge(tpqn, list(notes.values()), measures, model, spec, single)
    return rows_to_harmony(chord_rows(xml_path, units, measures, tpqn), xml_path), units


def spec_notes(xml_path):
    return [f'楽譜: {os.path.basename(xml_path)}', f'楽曲分析アプリで指定: {time.strftime("%Y-%m-%d %H:%M:%S")}']
