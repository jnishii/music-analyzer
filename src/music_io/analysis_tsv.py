"""楽曲分析の TSV(調・和声・終止・句。和音の表と句の頭の表)の読み書き。推定の規則は含まない

楽曲分析の結果は、楽譜ごとの TSV(<置き場所>/<楽譜のファイル名>.harmony.tsv)でアプリどうしをつなぐ。
推定する側(score_analysis)も、表示する側(採譜 GUI の帯・演奏の分析)も、ここで読み書きする。
列と直し方は HEADER(TSV の頭の説明)を参照。形式 2(T56)では句の頭を和音の区切りと別の表に持つ。
古い形(和音の表の phrase の列)も読む(句の頭のためだけに分けた行は前の和音とつなぐ)。書くのはいつも形式 2。

  Harmony           区間(調・和音・終止・句の頭)の並び。位置は tick(tpqn は四分音符あたり)
  read / write      TSV を Harmony にする / Harmony を TSV に書く(人が直したファイルは上書きしない)
  from_rows         行(列名 -> 文字列)から Harmony を作る(画面での修正に使う)
  to_text           TSV の文字列
  is_edited         自動の出力から変わっているか(auto-sha1 の印)
  roman_ok          ローマ数字の文字列が読める書き方か(画面での修正の検査)
  load_existing     自動推定を走らせずに、楽譜ごとの TSV があれば読む(人が直した > 専門家から作った > 自動の出力)

依存は music_io の中だけ(推定の規則・専門家の注釈の変換は score_analysis に残す)。
"""
import hashlib
import os
import re

import numpy as np

from music_io import files, musicxml

# 既定の置き場所(git の管理外)
DEFAULT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'output', 'score_analysis')

PC_NAMES = ['C', 'C#', 'D', 'Eb', 'E', 'F', 'F#', 'G', 'Ab', 'A', 'Bb', 'B']
KEY_NAMES = {'C': 0, 'C#': 1, 'Db': 1, 'D': 2, 'D#': 3, 'Eb': 3, 'E': 4, 'Fb': 4, 'E#': 5, 'F': 5, 'F#': 6, 'Gb': 6,
             'G': 7, 'G#': 8, 'Ab': 8, 'A': 9, 'A#': 10, 'Bb': 10, 'B': 11, 'Cb': 11, 'B#': 0}
# 調の名前(大文字=長調、小文字=短調)。調号の少ない方の綴り
MAJOR_NAMES = ['C', 'Db', 'D', 'Eb', 'E', 'F', 'F#', 'G', 'Ab', 'A', 'Bb', 'B']
MINOR_NAMES = ['c', 'c#', 'd', 'eb', 'e', 'f', 'f#', 'g', 'g#', 'a', 'bb', 'b']
# 和音記号(ファイルの chord の列。参考)
SYMBOL = {'M': '', 'm': 'm', 'o': 'dim', 'Mm7': '7', 'mm7': 'm7', 'ø7': 'm7b5', 'o7': 'dim7', 'MM7': 'maj7'}
FUNCTION_MAJOR = {0: 'T', 2: 'S', 4: 'T', 5: 'S', 7: 'D', 9: 'T', 11: 'D', 1: 'S', 3: 'T', 8: 'S', 10: 'S', 6: 'D'}
FUNCTION_MINOR = {0: 'T', 2: 'S', 3: 'T', 5: 'S', 7: 'D', 8: 'T', 10: 'D', 11: 'D', 1: 'S', 4: 'T', 6: 'D', 9: 'S'}

COLUMNS = ['bar', 'beat', 'pos', 'key', 'roman', 'function', 'cadence', 'phrase', 'chord', 'bass']   # 古い形(形式 1)の列
CHORD_COLUMNS = ['bar', 'beat', 'pos', 'key', 'roman', 'function', 'cadence', 'chord', 'bass']   # 和音の表(形式 2)
PHRASE_COLUMNS = ['bar', 'beat', 'pos', 'phrase']   # 句の頭の表(形式 2)
FORMAT = 2
HEADER = """\
# 楽譜分析(調・和声・終止・句)。句の頭の表(1 行が 1 つの句の頭)と、和音の表(1 行が 1 つの和音で、次の行の位置まで続く)
# 自動分析(score_analysis/harmony.py)の結果。このファイルがあれば、自動分析より優先して使う
# 形式: 2(句の頭は和音と別の表。和音の区切りとは関係なく置ける。T56)
# 和音の表の列
#   bar      小節番号(MusicXML の measure の number)
#   beat     小節の中の位置(四分音符単位、小節の頭が 1。6/8 拍子の 2 拍目は 2.5)
#   pos      曲頭からの位置(四分音符、参考。読み込みでは bar と beat を使い、bar が空のときだけ pos を使う)
#   key      局所の調(大文字=長調 C F# Bb、小文字=短調 a c# eb)。空なら前の行と同じ
#   roman    ローマ数字(V7, ii6, V65/V, viio7, bII6 など。N は和音なし)。空なら前の行と同じ
#   function 機能(T / S / D)。空なら roman と key から決め直す(roman を直したら、ここを空にするとよい)
#   cadence  この位置に到着する終止(PAC 完全終止 / IAC 不完全終止 / HC 半終止 / DC 偽終止 / 空。
#            専門家の注釈には EC 回避された終止 / PC 変格終止 もある)
#   chord, bass  和音と最低音の音名(参考。読み込みでは使わない)
# 句の頭の表: 「bar beat pos phrase」の見出しの行から、和音の表の見出しの行まで。1 行が 1 つの句の頭(bar・beat か pos。
#   phrase は { の印)。句の頭を足す・消すときは、この表の行を足す・消す(和音の表は変えなくてよい)。
#   表がなければ句は分からない(自動分析で補う)。ファイルの終わりに足した行は和音の表に入る
# 古い形(形式 1): 和音の表に phrase の列があり、{ の行から句が始まる。句の頭のためだけに分けた行(前の行と調・和音・機能が同じで
#   終止のない行)は、読むときに前の和音とつなぐ。書くときは形式 2 にする
# 直し方: 値を書き換える・行を足す・行を消す。行の順は問わない(位置で並べ直す)。
# 下の auto-sha1 は自動の出力のままかを見分ける印(消してもよい。消すと「人が直したファイル」とみなし、自動では上書きしない)
"""


def key_name(tonic, minor):
    return (MINOR_NAMES if minor else MAJOR_NAMES)[tonic % 12]


def parse_key(s):
    """'C', 'f#', 'Bb' -> (主音の音高クラス, 短調か)。読めなければ None"""
    s = (s or '').strip()
    if not s or s[0].upper() not in 'ABCDEFG':
        return None
    name = s[0].upper() + s[1:].replace('♯', '#').replace('♭', 'b')
    if name not in KEY_NAMES:
        return None
    return KEY_NAMES[name], s[0].islower()




def function_of(roman, tonic, minor):
    """ローマ数字の文字列から機能を決める(人が roman を直したとき用)。読めなければ ''"""
    s = (roman or '').strip()
    if not s or s == 'N':
        return ''
    if '/' in s:
        return 'D'
    acc = 0
    while s and s[0] in 'b#':
        acc += -1 if s[0] == 'b' else 1
        s = s[1:]
    for name in ('VII', 'VI', 'IV', 'V', 'III', 'II', 'I'):
        if s.upper().startswith(name):
            base = {'I': 0, 'II': 2, 'III': 4, 'IV': 5, 'V': 7, 'VI': 9, 'VII': 11}[name]
            if minor and name in ('III', 'VI', 'VII') and acc == 0:
                base -= 1
                if name == 'VII' and s.startswith('vii'):
                    base += 1   # 短調の vii(導音の和音)
            d = (base + acc) % 12
            return (FUNCTION_MINOR if minor else FUNCTION_MAJOR).get(d, '')
    return ''



# ローマ数字の書き方(roman の列。人が入れた値の検査用): 変化記号 b # + 度数(大文字=長三和音系、小文字=短三和音系)+
# 和音の型(o 減 / ø 半減 / + 増 / M 長七)+ 転回(7 6 64 65 43 42 2)+ /調(V/V、V65/ii、viio7/V など。重ねてもよい)。
# 増六の和音(It Fr Ger + 転回)と N(和音なし)も読む。自動分析と専門家の注釈から作った分析の書き方はすべて読める
_DEGREE = r'(?:VII|VI|V|IV|III|II|I|vii|vi|v|iv|iii|ii|i)'
_SECONDARY = rf'(?:/[b#]*{_DEGREE})*'
ROMAN_RE = re.compile(rf'[b#]*{_DEGREE}[o+øM]?(?:7|65|64|6|43|42|2)?{_SECONDARY}|(?:It|Fr|Ger)(?:7|65|6|43|42)?{_SECONDARY}|N')


def roman_ok(roman):
    """ローマ数字の文字列が上の書き方で読めるか(N は和音なし)"""
    return bool(ROMAN_RE.fullmatch((roman or '').strip()))


class Harmony:
    """区間(seg)のリスト。seg: dict(start, end(tick), bar, beat, key(主音, 短調か), roman, function, cadence, chord, bass)
    phrases: 句の頭の位置(tick)の並び(分からなければ None)
    source は 'auto'(自動分析) / 'file'(自動の出力のままのファイル) / 'edited'(人が直したファイル) /
    'expert'(専門家の注釈。score_analysis/expert.py。注釈から作ったままの TSV も)。
    expert: 専門家の注釈から作ったなら、どの注釈か(TSV の頭に書く。人が直したファイルでも元の注釈を残す)
    句の頭は和音の区切りとは別に持つ(T56。句の頭が和音の途中にあっても和音は分けない)。
    measures: 小節(start・number。tick は tpqn と同じ単位)。TSV の句の頭の行の小節・拍を書くのに使う(なければ和音の行から求める)"""

    def __init__(self, tpqn, segs, source='auto', path=None, phrases=None, measures=None):
        self.tpqn, self.segs, self.source, self.path = tpqn, segs, source, path
        self.measures = measures
        self.expert = None
        self.phrases = sorted(phrases) if phrases is not None else None
        self.phrase_source = source if phrases is not None else None   # 句をどこから得たか(古い TSV では 'auto')
        self._starts = np.array([s['start'] for s in segs])
        self._cad = sorted((s['start'], s['cadence']) for s in segs if s.get('cadence'))

    def at(self, q):
        """位置 q(四分音符)を含む区間(q より前に区間がなければ最初の区間)"""
        if not self.segs:
            return None
        i = int(np.searchsorted(self._starts, q * self.tpqn + 1e-6, 'right')) - 1
        return self.segs[max(i, 0)]

    def cadences(self):
        """[(位置(四分音符), 種類)]"""
        return [(t / self.tpqn, k) for t, k in self._cad]

    def phrase_starts(self):
        """句の頭の位置(四分音符)のリスト(分からなければ None)"""
        return None if self.phrases is None else [t / self.tpqn for t in self.phrases]

    def phrase_at(self, q):
        """位置 q(四分音符)を含む句: (番号(1 から), 頭(tick), 次の句の頭か曲の終わり(tick))。句が分からなければ None。
        最初の句の頭より前の位置は、最初の句に含める"""
        if not self.phrases or not self.segs:
            return None
        t = q * self.tpqn
        i = max(0, int(np.searchsorted(self.phrases, t + 1e-6, 'right')) - 1)
        start = self.phrases[i] if i > 0 else min(self.phrases[0], self.segs[0]['start'])
        end = self.phrases[i + 1] if i + 1 < len(self.phrases) else max(self.segs[-1]['end'], t)
        return i + 1, start, end

    def note_columns(self, q):
        """位置 q(四分音符)に始まる音の列: key, roman, function, cadence, beats_to_cadence, next_cadence,
        phrase, phrase_pos, beats_from_phrase_start, beats_to_phrase_end"""
        s = self.at(q)
        r = dict(key='', roman='', function='', cadence='', beats_to_cadence=None, next_cadence='',
                 phrase=None, phrase_pos=None, beats_from_phrase_start=None, beats_to_phrase_end=None)
        if s is None:
            return r
        r.update(key=key_name(*s['key']) if s['key'] else '', roman=s['roman'], function=s['function'])
        t = q * self.tpqn
        for c, k in self._cad:
            if c >= t - 1e-6:
                r.update(beats_to_cadence=(c - t) / self.tpqn, next_cadence=k)
                if abs(c - t) < 1e-6:
                    r['cadence'] = k
                break
        ph = self.phrase_at(q)
        if ph is not None:
            k, a, b = ph
            r.update(phrase=k, phrase_pos=min(1.0, max(0.0, (t - a) / (b - a))) if b > a else 0.0,
                     beats_from_phrase_start=max(0.0, t - a) / self.tpqn, beats_to_phrase_end=max(0.0, b - t) / self.tpqn)
        return r


def default_path(xml_path, out_dir=None):
    """既定の置き場所: <out_dir>/<楽譜のファイル名(拡張子なし)>.harmony.tsv"""
    stem = os.path.splitext(os.path.basename(xml_path))[0]
    return os.path.join(out_dir or DEFAULT_DIR, stem + '.harmony.tsv')


def _fmt_num(x):
    return f'{x:.3f}'.rstrip('0').rstrip('.')


def _measure_map(h):
    """小節の (開始 tick, 小節番号) の並びと、番号ごとに 1 つの小節にしか使われていないか(番号 -> bool)。
    h.measures があればそれから、なければ和音の行(start・bar・beat)から求める"""
    if h.measures:
        ms = [(m['start'], str(m['number'])) for m in h.measures]
    else:
        ms = {(s['start'] - round((float(s['beat']) - 1) * h.tpqn), str(s['bar'])) for s in h.segs}
    starts = {}
    for t, n in ms:
        starts.setdefault(n, set()).add(t)
    return sorted(ms), {n: len(v) == 1 for n, v in starts.items()}


def _body(h):
    """和音の表と句の頭の表(形式 2)。句が分からなければ(h.phrases が None)句の頭の表を書かない。
    小節番号が重複する楽譜では、その小節の行の bar・beat を空にする(読み込みでは pos を使う)"""
    ms, uniq = _measure_map(h)
    lines = []
    if h.phrases is not None:   # 句の頭の表を先に(行の少ない方。ファイルの終わりに足した行は和音の表に入る)
        lines.append('\t'.join(PHRASE_COLUMNS))
        for t in h.phrases:
            m = max((x for x in ms if x[0] <= t), default=None)
            bar, beat = (m[1], _fmt_num((t - m[0]) / h.tpqn + 1)) if m is not None and uniq.get(m[1]) else ('', '')
            lines.append('\t'.join([bar, beat, _fmt_num(t / h.tpqn), '{']))
    lines.append('\t'.join(CHORD_COLUMNS))
    for s in h.segs:
        chord = '' if s.get('chord') is None else PC_NAMES[s['chord'][0]] + SYMBOL.get(s['chord'][1], s['chord'][1])
        bar, beat = (str(s['bar']), _fmt_num(s['beat'])) if uniq.get(str(s['bar']), True) else ('', '')
        lines.append('\t'.join([bar, beat, _fmt_num(s['start'] / h.tpqn),
                                key_name(*s['key']) if s['key'] else '', s['roman'], s['function'], s['cadence'],
                                chord, PC_NAMES[s['bass']] if s.get('bass') is not None else '']))
    return '\n'.join(lines) + '\n'


def _sha1(body):
    return hashlib.sha1(body.encode('utf-8')).hexdigest()


AUTO_LINE = '# 自動分析(score_analysis/harmony.py)の結果。このファイルがあれば、自動分析より優先して使う\n'
EDITED_LINE = '# 人が直したファイル(auto-sha1 の印を付けないので、自動分析では上書きしない)。このファイルがあれば、自動分析より優先して使う\n'


def to_text(h, edited=False, notes=()):
    """TSV の文字列。edited なら「人が直したファイル」として書く(auto-sha1 の印を付けないので is_edited が真になり、
    自動では上書きされない)。notes は頭に足す注記の行(# は付けなくてよい。例: どの推定を元に直したか)"""
    body = _body(h)
    head = HEADER.replace(AUTO_LINE, EDITED_LINE) if edited else HEADER
    if getattr(h, 'expert', None):   # 専門家の注釈から作った分析(人が直しても、元の注釈の名前は残す。T35)
        if not edited:
            head = head.replace('# 自動分析(score_analysis/harmony.py)の結果。',
                                '# 専門家の注釈から作った分析(score_analysis/expert.py)。')
        head += f'# expert: {h.expert}\n'
    head += ''.join(f'# {x}\n' for x in notes)
    return head + ('' if edited else f'# auto-sha1: {_sha1(body)}\n') + body


def write(h, path, overwrite=False):
    """TSV に書く。path があれば、自動の出力のまま(人が直していない)ときだけ置き換える。人が直したファイルは
    overwrite=True のときだけ置き換え、元を .bak に残す。置き換えなかったら files.FileExists"""
    if os.path.exists(path):
        if h.source == 'auto' and not overwrite and not is_edited(path) and _expert_of(path):
            raise files.FileExists(path, f'専門家の注釈から作ったファイルなので、自動分析では上書きしません: {path}', suggestion=None)
        if is_edited(path):
            if not overwrite:
                raise files.FileExists(path, f'人が直したファイルなので上書きしません: {path}', suggestion=None)
            files.backup(path)
        overwrite = True
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    return files.write_text(path, to_text(h), overwrite=overwrite)


def _split(path):
    text = open(path, encoding='utf-8-sig').read()
    mark, body = None, []
    for line in text.splitlines():
        if line.startswith('#'):
            if line.startswith('# auto-sha1:'):
                mark = line.split(':', 1)[1].strip()
            continue
        if line.strip():
            body.append(line)
    return mark, '\n'.join(body) + '\n'


def _expert_of(path):
    """TSV の頭の「# expert:」(専門家の注釈から作ったファイルなら、どの注釈か)。なければ None"""
    for line in open(path, encoding='utf-8-sig'):
        if not line.startswith('#'):
            break
        if line.startswith('# expert:'):
            return line.split(':', 1)[1].strip()
    return None


def is_edited(path):
    """自動の出力から変わっているか(auto-sha1 の印がない・合わない)"""
    mark, body = _split(path)
    return mark != _sha1(body)


_KNOWN = set(COLUMNS) | {'label'}


def _tables(body):
    """本文(注記を除いた行)を表に分ける: [(見出し, [行の dict(_line は本文の行番号)])]。
    見出しの行は、すべてのセルが列名で bar か pos を含む行(和音の表と句の頭の表)"""
    tables = []
    for k, line in enumerate(body.splitlines(), 1):
        cells = [x.strip() for x in line.split('\t')]
        named = {x for x in cells if x}
        if named <= _KNOWN and ('bar' in named or 'pos' in named):
            tables.append((cells, []))
        elif tables:
            tables[-1][1].append(dict(zip(tables[-1][0], cells), _line=k))
        else:
            raise ValueError(f'見出しの行(bar beat pos ...)がありません({k} 行目)')
    return tables


def read(path, tpqn, measures):
    """TSV を読んで Harmony にする。measures: musicxml.read の小節(bar・beat を位置にするため)。
    形式 2(和音の表 + 句の頭の表)と、古い形(和音の表の phrase の列)のどちらも読む"""
    mark, body = _split(path)
    tables = _tables(body)
    if not tables:
        raise ValueError(f'見出しの行がありません: {path}')
    chords = [t for t in tables if 'key' in t[0] or 'roman' in t[0]]
    phrase_tabs = [t for t in tables if not ('key' in t[0] or 'roman' in t[0])]
    if len(chords) != 1:
        raise ValueError(f'和音の表(key と roman の列)が 1 つではありません: {path}')
    origin = _expert_of(path)
    source = 'edited' if mark != _sha1(body) else 'expert' if origin else 'file'
    head, rows = chords[0]
    phrase_rows = [r for _, rs in phrase_tabs for r in rs] if phrase_tabs else None
    h = from_rows(rows, tpqn, measures, source=source, path=path, columns=head, phrase_rows=phrase_rows)
    h.expert = origin
    return h


def _position(c, k, where, by_num, tpqn):
    """行の位置(tick): bar・beat があればそれ、bar が空なら pos"""
    bar = c.get('bar', '')
    try:
        if bar:
            if bar not in by_num:
                raise ValueError(f'小節 {bar} がありません')
            return by_num[bar]['start'] + round((float(c.get('beat') or 1) - 1) * tpqn), bar
        return round(float(c['pos']) * tpqn), bar
    except (ValueError, KeyError) as e:
        raise ValueError(f'{where} の {k} 行目の位置が読めません: {e}')


def from_rows(rows, tpqn, measures, source='edited', path=None, columns=None, phrase_rows=None):
    """行(列名 -> 文字列の dict。TSV の 1 行と同じ列: bar, beat, pos, key, roman, function, cadence)から
    Harmony を作る。read と、画面での修正(楽曲分析アプリ)が使う。
    phrase_rows: 句の頭の行(bar・beat か pos。形式 2 の句の頭の表)。None で columns に phrase があれば古い形
    (phrase の列が空でない行が句の頭。句の頭のためだけに分けた行 = 前の行と調・和音・機能が同じで終止のない行は、前の和音とつなぐ)。
    どちらもなければ句は None(句の分からないファイル。load_or_analyze が補う)。
    columns: 列名の並び(省くと行の列名の和)。行の _line は誤りの知らせに出す行番号(省くと 1 からの並びの番号)"""
    if tpqn % 2:   # 八分音符の位置を整数の tick で表せるように(analyze_score と同じ)
        measures = [dict(m, start=m['start'] * 2, length=m['length'] * 2) for m in measures]
        tpqn *= 2
    where = path or '修正'
    head = list(columns) if columns is not None else sorted({k for r in rows for k in r if k != '_line'})
    if 'key' not in head or 'roman' not in head:
        raise ValueError(f'列 key と roman が必要です: {where}')
    by_num = {}
    for m in measures:
        by_num.setdefault(str(m['number']), m)
    end_all = measures[-1]['start'] + measures[-1]['length']
    parsed = []
    for i, c in enumerate(rows):
        k = c.get('_line', i + 1)
        c = {a: '' if b is None else str(b).strip() for a, b in c.items() if a != '_line'}
        start, bar = _position(c, k, where, by_num, tpqn)
        parsed.append((start, k, c, bar))
    parsed.sort(key=lambda r: (r[0], r[1]))
    legacy = phrase_rows is None and 'phrase' in head
    segs, key, roman, legacy_ph = [], None, '', set()
    for i, (start, k, c, bar) in enumerate(parsed):
        if c.get('key'):
            key = parse_key(c['key'])
            if key is None:
                raise ValueError(f'{where} の {k} 行目の調が読めません: {c["key"]}')
        if c.get('roman'):
            roman = c['roman']
        fn = c.get('function') or (function_of(roman, *key) if key else '')
        cad = c.get('cadence', '').upper()
        end = parsed[i + 1][0] if i + 1 < len(parsed) else end_all
        if legacy and c.get('phrase'):
            legacy_ph.add(start)
            prev = segs[-1] if segs else None
            if prev is not None and not cad and prev['end'] == start and \
                    (prev['key'], prev['roman'], prev['function']) == (key, roman, fn):
                prev['end'] = end   # 古い形で句の頭のためだけに分けた行: 前の和音とつなぐ
                continue
        m = by_num.get(bar) or max((x for x in measures if x['start'] <= start), key=lambda x: x['start'],
                                   default=measures[0])
        segs.append(dict(start=start, end=end, bar=m['number'], beat=(start - m['start']) / tpqn + 1, key=key,
                         roman=roman, function=fn, cadence=cad, chord=None, bass=None))
    if phrase_rows is not None:
        phrases = set()
        for i, c in enumerate(phrase_rows):
            k = c.get('_line', i + 1)
            c = {a: '' if b is None else str(b).strip() for a, b in c.items() if a != '_line'}
            if 'phrase' in c and not c['phrase']:
                continue   # 印の空の行は句の頭ではない
            t, _ = _position(c, k, where, by_num, tpqn)
            if not 0 <= t < end_all:
                raise ValueError(f'{where} の {k} 行目の句の頭が楽譜の外です')
            phrases.add(t)
        phrases = sorted(phrases)
    else:
        phrases = sorted(legacy_ph) if legacy else None
    return Harmony(tpqn, segs, source=source, path=path, phrases=phrases, measures=measures)


def load_existing(xml_path, path=None, out_dir=None, tpqn=None, measures=None):
    """楽譜ごとの TSV(既定は default_path)があれば Harmony に読む。なければ None。自動推定は走らせない。
    TSV は 1 つの楽譜に 1 つなので、人が直した・専門家の注釈から作った・自動の出力のどれかは中身で決まる(h.source。
    人が直した > 専門家 > 自動の順に使うのは、その場で作り直せる score_analysis.harmony.load_or_analyze の側)。
    句の頭の表も phrase の列もない TSV は h.phrases が None のまま(補うには自動分析が要る)。
    tpqn・measures(musicxml.read の値)を渡すと楽譜を読み直さない"""
    path = path or default_path(xml_path, out_dir)
    if not os.path.exists(path):
        return None
    if measures is None:
        tpqn, _, _, measures = musicxml.read(xml_path)
    return read(path, tpqn, measures)
