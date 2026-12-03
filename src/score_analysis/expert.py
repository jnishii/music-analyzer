"""専門家の和声の注釈(まず DCML の harmonies TSV)を、楽譜(MusicXML)の位置に対応させて分析(harmony.Harmony)にする

注釈の置き場所: 引数 > 環境変数 HARMONY_EXPERT_DIR > <リポジトリ>/expert(git の管理外。シンボリックリンクでもよい)
  <置き場所>/dcml/<DCML のリポジトリ名>/harmonies/<曲>.harmonies.tsv
  (https://github.com/DCMLab の mozart_piano_sonatas・beethoven_piano_sonatas・chopin_mazurkas。CC BY-NC-SA 4.0。
   リポジトリにもコミットにも入れない)
どの楽譜にどの注釈を使うかは CATALOG(PEDB の曲名 -> 注釈のファイル)。楽譜の曲名は、楽譜のあるフォルダの名前
(PEDB の演奏フォルダ・annotator のプロジェクトのフォルダ)か、楽譜のファイル名の頭で決める

変換(load_dcml、to_harmony)
- 位置: DCML の mn(小節番号)と mn_onset(小節の中の位置、全音符単位)を、楽譜の measure の number と位置に置く。
  弱起の小節(楽譜の小節が拍子より短い)は、DCML の mn_onset が拍子の長さで数えるので、足りない分を引く。
  曲ごとの小節の対応(K.331 の主題は PEDB では繰り返しを展開している)は CATALOG の barmap
- 繰り返しの括弧(volta): 同じ mn に 1 番括弧と 2 番括弧があるとき、その mn に対応する楽譜の小節の 1 つ目に 1 番、
  2 つ目に 2 番を置く(繰り返しを展開した楽譜)。楽譜の小節が 1 つだけなら 1 番括弧だけを使う(PEDB の悲愴第1楽章は 1 番括弧で終わる)
- 調: globalkey と localkey(I, vi, bIII, V/V など)から局所の調
- ローマ数字: DCML の numeral + form + figbass + /relativeroot。この分析の書き方に合わせて、半減七の % は ø、
  短調の導音の和音 #vii は vii(harmony.py は短調の導音の和音を vii と書く)、終止の 6-4 の V(64) は I64(i64)にする。
  和声外音などの印(括弧の中の changes、例 V7(b9))は書かない。増六の和音は Ger6 / It6 / Fr6(/x)のまま
- 機能: 終止の 6-4 は D、増六は S、副次和音(/x)は V と vii が D、ほかはその調の中での機能。それ以外は harmony.function_of
- 終止: DCML の cadence(PAC IAC HC DC EC PC)をそのまま。和音のない行の終止の印は、その位置で前の和音を区切って付ける
- 句: phraseend の { と }{ の位置を句の頭にする
"""
import copy
import csv
import functools
import glob
import os
import re
from fractions import Fraction

from music_io import musicxml

# 既定の置き場所(git の管理外)
DEFAULT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'expert')
LICENSE = 'DCML(https://github.com/DCMLab)の注釈。CC BY-NC-SA 4.0'


def expert_dir(arg=None):
    """注釈の場所: 引数 > 環境変数 HARMONY_EXPERT_DIR > 既定値"""
    return os.path.expanduser(arg or os.environ.get('HARMONY_EXPERT_DIR') or DEFAULT_DIR)


def k331_unfold(bar):
    """K.331 第1楽章の主題(PEDB は繰り返しを展開して 36 小節): 楽譜の小節 -> DCML の小節"""
    return bar if bar <= 8 else bar - 8 if bar <= 26 else bar - 18


# PEDB の曲 -> 注釈。barmap は楽譜の小節番号 -> DCML の小節番号(bars の小節数の楽譜にだけ使う。ほかは同じ番号)
CATALOG = {
    'bet-snt008-1': dict(repo='beethoven_piano_sonatas', file='08-1', title='Beethoven ピアノ・ソナタ第8番 第1楽章'),
    'bet-snt008-2': dict(repo='beethoven_piano_sonatas', file='08-2', title='Beethoven ピアノ・ソナタ第8番 第2楽章'),
    'bet-snt008-3': dict(repo='beethoven_piano_sonatas', file='08-3', title='Beethoven ピアノ・ソナタ第8番 第3楽章'),
    'moz-snt331-1': dict(repo='mozart_piano_sonatas', file='K331-1', title='Mozart ピアノ・ソナタ K.331 第1楽章',
                         barmap=k331_unfold, bars=36),
    'chp-mzr013': dict(repo='chopin_mazurkas', file='BI77-4op17-4', title='Chopin マズルカ Op.17-4'),
    'chp-mzr019': dict(repo='chopin_mazurkas', file='BI105-2op30-2', title='Chopin マズルカ Op.30-2'),
}

DEG_MAJOR = {'I': 0, 'II': 2, 'III': 4, 'IV': 5, 'V': 7, 'VI': 9, 'VII': 11}
DEG_MINOR = {'I': 0, 'II': 2, 'III': 3, 'IV': 5, 'V': 7, 'VI': 8, 'VII': 10}
# DCML の chord_type -> 三和音の型(長・短・減・増)と、harmony.py の和音の型
QUAL = {'M': 'M', 'm': 'm', 'o': 'o', '+': '+', 'Mm7': 'M', 'MM7': 'M', 'mm7': 'm', 'mM7': 'm', '%7': 'o', 'o7': 'o',
        '+7': '+', '+M7': '+', 'ø7': 'o'}
TYPE = {'%7': 'ø7', '+7': 'Mm7', 'mM7': 'mm7', '+M7': 'MM7'}
AUG6 = ('Ger', 'It', 'Fr')
CADENCES = ('PAC', 'IAC', 'HC', 'DC', 'EC', 'PC')


def piece_of(xml_path):
    """楽譜の曲名(CATALOG の名前)。フォルダの名前(PEDB の演奏名 moz-snt331-1-p-p1 など)か、ファイル名の頭で決める"""
    names = [os.path.basename(os.path.dirname(os.path.abspath(xml_path))), os.path.splitext(os.path.basename(xml_path))[0]]
    for name in names:
        for k in sorted(CATALOG, key=len, reverse=True):
            if name == k or name.startswith(k) and not name[len(k)].isdigit():
                return k
    return None


def find(xml_path, root=None):
    """楽譜に使える注釈: dict(piece, path(注釈のファイル), rel(置き場所からの相対パス), barmap, title)。なければ None"""
    piece = piece_of(xml_path)
    if piece is None:
        return None
    e = CATALOG[piece]
    d = expert_dir(root)
    path = sorted(glob.glob(os.path.join(d, 'dcml', e['repo'], 'harmonies', e['file'] + '.harmonies.tsv')) +
                  glob.glob(os.path.join(d, 'dcml', e['repo'], 'harmonies', e['file'] + '.tsv')))
    if not path:
        return None
    return dict(piece=piece, path=path[0], rel=os.path.relpath(path[0], d), title=e['title'],
                barmap=e.get('barmap'), bars=e.get('bars'))


def rel_key(numeral, tonic, minor):
    """DCML の localkey(I, vi, bIII, V/V など)を (主音, 短調か) にする"""
    for part in reversed(numeral.split('/')):
        acc = 0
        while part and part[0] in 'b#':
            acc += -1 if part[0] == 'b' else 1
            part = part[1:]
        d = (DEG_MINOR if minor else DEG_MAJOR)[part.upper()]
        tonic, minor = (tonic + d + acc) % 12, part.islower()
    return tonic, minor


def _function_of(roman, tonic, minor):
    from score_analysis import harmony   # harmony が expert を使うので、ここで読む
    return harmony.function_of(roman, tonic, minor)


def roman_of(r, minor):
    """DCML の行 -> (ローマ数字, 機能)。この分析(harmony.py)の書き方に合わせる(モジュールの説明)"""
    num, form, fig, rel, ct = r['numeral'], r.get('form') or '', r.get('figbass') or '', r.get('relativeroot') or '', r['chord_type']
    tail = '/' + rel if rel else ''
    if ct in AUG6:
        return re.sub(r'\([^)]*\)', '', r['chord']), 'S'
    if num == 'V' and r.get('changes') == '64' and not rel:
        return ('i64' if minor else 'I64'), 'D'   # 終止の 6-4
    rel_minor = rel.split('/')[0][-1:].islower() if rel else minor
    if (rel_minor if rel else minor) and num.lower() == '#vii':
        num = num[1:]
    fig = '42' if fig == '2' else fig   # harmony.py は第3転回形を 42 と書く
    roman = num + form.replace('%', 'ø') + fig + tail
    if rel:
        fn = 'D' if num.upper() in ('V', 'VII') else _function_of(num + form + fig, 0, rel_minor)
    else:
        fn = _function_of(roman, 0, minor)
    return roman, fn


def load_dcml(path, measures, tpqn, barmap=None):
    """DCML の和音のラベルを楽譜の位置(tick)に置いたリストと、句の頭の位置(tick)のリスト。
    ラベル: dict(start, key(主音, 短調か), root, qual, type, bass, cadence, label, bar, roman, function, volta)。
    root・bass は音高クラス、qual は三和音の型(QUAL)、type は harmony.py の和音の型(TYPE で直したもの)。
    和音のない行の終止の印は、その位置で前の和音を写した行にする"""
    by_num = {str(m['number']): m for m in measures}
    full = {str(m['number']): m['beats'] * tpqn * 4 // m['beat_type'] for m in measures}

    def dcml_bar(b):
        if barmap and b.isdigit():
            return barmap(int(b))
        return int(b) if b.lstrip('-').isdigit() else None
    bars_of = {}
    for b in by_num:   # DCML の小節 -> 楽譜の小節(楽譜の順。繰り返しを展開した楽譜では複数)
        bars_of.setdefault(dcml_bar(b), []).append(b)
    out, phrases, cads = [], set(), []
    for r in csv.DictReader(open(path, encoding='utf-8'), delimiter='\t'):
        bars = bars_of.get(int(r['mn']), [])
        volta = int(r['volta']) if (r.get('volta') or '').isdigit() else None
        if volta is not None:   # 1 番括弧は 1 つ目、2 番括弧は 2 つ目の小節に(なければ使わない)
            bars = bars[volta - 1:volta]
        offs = [(by_num[b], Fraction(r['mn_onset']) * 4 * tpqn - max(0, full[b] - by_num[b]['length'])) for b in bars]
        offs = [(m, off) for m, off in offs if off >= 0]
        if '{' in (r.get('phraseend') or ''):   # 句の頭({ と }{)
            phrases |= {m['start'] + int(off) for m, off in offs}
        cad = r.get('cadence') or ''
        if not r.get('chord') or r['chord'] == '@none' or not r.get('root'):
            if cad:
                cads += [(m['start'] + int(off), cad) for m, off in offs]
            continue
        g = r['globalkey']
        gk = ({'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}[g[0].upper()] + g[1:].count('#') - g[1:].count('b')) % 12, \
            g[0].islower()
        lk = rel_key(r['localkey'], *gk)
        root = (lk[0] + 7 * int(r['root'])) % 12
        bass = (lk[0] + 7 * int(float(r['bass_note']))) % 12 if r.get('bass_note') not in (None, '') else None
        ct = r['chord_type']
        if r['numeral'] == 'V' and r.get('changes') == '64' and not r.get('relativeroot'):
            root, ct = lk[0], ('m' if lk[1] else 'M')   # 終止の 6-4 は I64 として
        roman, fn = roman_of(r, lk[1])
        for m, off in offs:
            out.append(dict(start=m['start'] + int(off), key=lk, root=root, qual=QUAL.get(ct, ct), type=TYPE.get(ct, ct),
                            bass=bass, cadence=cad, label=r['chord'], bar=str(m['number']), roman=roman, function=fn,
                            volta=volta))
    out.sort(key=lambda x: x['start'])
    for t, cad in cads:   # 和音のない行の終止の印
        prev = [x for x in out if x['start'] <= t]
        if not prev:
            continue
        if prev[-1]['start'] == t:
            prev[-1]['cadence'] = cad
        else:
            out.append(dict(prev[-1], start=t, cadence=cad))
    out.sort(key=lambda x: x['start'])
    return out, sorted(phrases)


def barmap_for(info, measures):
    """CATALOG の小節の対応を、この楽譜に使うか(bars の小節数の楽譜だけ)"""
    if info.get('barmap') and (info.get('bars') is None or len(measures) == info['bars']):
        return info['barmap']
    return None


def to_harmony(tpqn, measures, labels, phrases, origin=None):
    """load_dcml の結果を harmony.Harmony(source='expert')にする。origin: どの注釈から作ったか(TSV の頭に書く)"""
    from score_analysis import harmony
    uniq = {}
    for x in labels:   # 同じ位置のラベルは後のもの
        uniq[x['start']] = x
    labels = [uniq[t] for t in sorted(uniq)]
    end = measures[-1]['start'] + measures[-1]['length']
    by_num = {str(m['number']): m for m in measures}
    segs = []
    for i, x in enumerate(labels):
        m = by_num[x['bar']]
        segs.append(dict(start=x['start'], end=labels[i + 1]['start'] if i + 1 < len(labels) else end, bar=m['number'],
                         beat=(x['start'] - m['start']) / tpqn + 1, key=x['key'], roman=x['roman'], function=x['function'],
                         cadence=x['cadence'], chord=(x['root'], x['type']), bass=x['bass'], label=x['label']))
    bounds = sorted(phrases)
    segs = harmony._split_at_phrases(segs, bounds, measures, tpqn)
    h = harmony.Harmony(tpqn, segs, source='expert', phrases=bounds or None)
    h.expert = origin
    return h


def _read_score(xml_path):
    tpqn, _, _, measures = musicxml.read(xml_path)
    if tpqn % 2:   # 八分音符の位置を整数の tick で表せるように(harmony.analyze_score と同じ)
        measures = [dict(m, start=m['start'] * 2, length=m['length'] * 2) for m in measures]
        tpqn *= 2
    return tpqn, measures


@functools.lru_cache(maxsize=32)
def _cached(xml_path, xml_mtime, path, mtime, rel, barmap, bars):
    tpqn, measures = _read_score(xml_path)
    labels, phrases = load_dcml(path, measures, tpqn, barmap_for(dict(barmap=barmap, bars=bars), measures))
    return to_harmony(tpqn, measures, labels, phrases, origin=f'{rel}({LICENSE})')


def harmony_for(xml_path, root=None):
    """楽譜に専門家の注釈があれば、それから作った Harmony(source='expert')。なければ None"""
    info = find(xml_path, root)
    if info is None:
        return None
    xml_path = os.path.abspath(xml_path)
    h = _cached(xml_path, os.path.getmtime(xml_path), info['path'], os.path.getmtime(info['path']), info['rel'],
                info['barmap'], info['bars'])
    return copy.copy(h)   # 覚えておいたものを呼び出し側が書き換えないように


def from_file(xml_path, dcml_path, barmap=None):
    """注釈のファイルを直接指定して Harmony にする(評価・検査用)"""
    tpqn, measures = _read_score(xml_path)
    labels, phrases = load_dcml(dcml_path, measures, tpqn, barmap)
    return to_harmony(tpqn, measures, labels, phrases, origin=f'{os.path.basename(dcml_path)}({LICENSE})')
