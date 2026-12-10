"""楽譜から IDyOM の流れ(旋律・バス・和声・和音名)を作る(T48)

流れ(stream):
    melody   旋律(コラールはソプラノ)。重音は最高音
    bass     バス(コラールはバスの声部)。重音は最低音
    harmony  4 声の出来事(声部 1〜4)。IDyOM の :texture :harmony で切り口(新しい音が鳴るたびに鳴っている音すべて)にする
    chord_a〜chord_d  BCMCL の和音をまとめた段の和音名(Algorithm A〜D)の並び。和音名を整数にして cpitch に入れる
                      (IDyOM のデータベースに文字の列がないため。T47 の 3.6)。和音名のない切り口は飛ばす
    *_rel            和音名の根音・切り口の音高クラスを、調の主音からの半音数にしたもの(relative_stream。T49)

出来事の形は music_io.idyom(楽譜にも演奏にも使う共通の形)。時刻は四分音符を 1 とする Fraction。
タイはつなぐ(music_io.musicxml.read がつなぐ)、装飾の音(前打音・後打音)は除いて数を記録する。

BCMCL(https://github.com/juyaolongpaul/BCMCL、v1.0、CC BY 4.0。リポジトリの外、直下のリンク BCMCL/):
    Algorithm_A〜D の楽譜は同じで、和音をまとめた段(最後のパート)の歌詞の 5 番(2 つ目の候補は 6 番)の和音名だけが違う。
    パートの並びは曲で違う(器楽のパートが前にあるものが 18 曲)ので、名前が Voice のパート(最後のパートを除く)を上から S・A・T・B とする。
コラールの組分け(交差検証で同じ組の曲を同じ分割に入れる): a/b の版と、ソプラノの音程の列が似ている(difflib の比が 0.7 以上)曲を
同じ組にする。考え方と閾値は scripts/score/harmonic_analysis/train_models.py(T53)と同じ。
"""
import difflib
import os
import re
from fractions import Fraction

from music_io import musicxml
from music_io.idyom import Event, Sequence, harmony_slices

STREAMS = ('melody', 'bass', 'harmony', 'chord_a', 'chord_b', 'chord_c', 'chord_d')
CHORD_ALGORITHMS = 'ABCD'
GROUP_THRESHOLD = 0.7


def piece_name(path):
    """ファイル名からコラールの名前(BWV_10.07a など)"""
    m = re.match(r'(BWV_[0-9]+(?:\.[0-9]+)?[ab]?)', os.path.basename(path))
    return m.group(1) if m else os.path.splitext(os.path.basename(path))[0]


def bcmcl_files(bcmcl_dir, algorithm='D'):
    """BCMCL の Algorithm_<X>/ の MusicXML を曲名の順に {曲名: パス}"""
    d = os.path.join(bcmcl_dir, f'Algorithm_{algorithm}')
    if not os.path.isdir(d):
        raise FileNotFoundError(f'BCMCL のフォルダがない: {d}(リポジトリ直下のリンク BCMCL/ か --bcmcl で指す)')
    out = {piece_name(f): os.path.join(d, f) for f in os.listdir(d) if f.endswith('.xml')}
    return dict(sorted(out.items()))


def voice_parts(path):
    """S・A・T・B のパートの番号(1 から。音符ID の P<番号>)と、和音をまとめた段の番号。
    名前が Voice のパートのうち最後のパート(和音をまとめた段)を除いたものが 4 つであること"""
    names = musicxml.part_names(path)
    chordify = len(names)
    voices = [i for i, (_, n) in enumerate(names[:-1], 1) if n.strip().lower() == 'voice']
    if len(voices) != 4:
        raise ValueError(f'{os.path.basename(path)}: 声のパートが 4 つでない({[n for _, n in names]})')
    return voices, chordify


def _line(notes, part, highest=True):
    """パートの音を単旋律の出来事にする。同じ時刻の重音は最高音(highest=False なら最低音)。装飾の音は除く。
    戻り値: (出来事の list(onset・dur は tick)、除いた装飾の音の数、重音で落とした音の数)"""
    prefix = f'P{part}-'
    ns = [n for i, n in notes.items() if i.startswith(prefix)]
    grace = sum(1 for n in ns if n['kind'] != 'chord')
    by_t = {}
    for n in ns:
        if n['kind'] == 'chord':
            by_t.setdefault(n['stime'], []).append(n)
    out, dropped = [], 0
    for t in sorted(by_t):
        group = sorted(by_t[t], key=lambda n: n['pitch'], reverse=highest)
        dropped += len(group) - 1
        out.append(group[0])
    return out, grace, dropped


def _mode(fifths, bass):
    """調号とバスの音から長調(0)・短調(9)を仮に決める。BCMCL の MusicXML に mode がないため。
    1) 終わりのバスの音が長調・短調の主音のどちらか、2) 初めのバスの音、3) バスでの長さの合計が長い方(T47 の 1・2 に 3 を足した)。
    bass: [(音高, 長さ)]。戻り値: (mode, 決め方)"""
    major = (fifths * 7) % 12
    minor = (major + 9) % 12
    for where, p in (('終わりのバス', bass[-1][0] if bass else None), ('初めのバス', bass[0][0] if bass else None)):
        if p is None:
            continue
        if p % 12 == major:
            return 0, where
        if p % 12 == minor:
            return 9, where
    a = sum(d for p, d in bass if p % 12 == major)
    b = sum(d for p, d in bass if p % 12 == minor)
    return (9, 'バスの長さ') if b > a else (0, 'バスの長さ')


def _phrases(line, fermata):
    """句の印: フェルマータの音を句の終わり(-1)、その次の音と最初の音を句の頭(+1)。kern の IDyOM の取り込みと同じ"""
    marks = [0] * len(line)
    if line:
        marks[0] = 1
    for k, n in enumerate(line):
        if fermata(n):
            marks[k] = -1
            if k + 1 < len(line):
                marks[k + 1] = 1
    return marks


def phrase_marks(onsets, melody):
    """旋律の句の印を、ほかの流れ(切り口・和音名)の出来事の時刻に写す。旋律の句の終わり(フェルマータ)の音が鳴り始める時刻の出来事を -1、
    その音が終わった後の最初の出来事と、最初の出来事を +1。onsets は時刻の昇順"""
    ends = [(e.onset, e.onset + e.dur) for e in melody.events if e.phrase == -1]
    marks = [0] * len(onsets)
    if onsets:
        marks[0] = 1
    for t0, t1 in ends:
        for k, t in enumerate(onsets):
            if t == t0:
                marks[k] = -1
            if t >= t1:
                if k > 0 and onsets[k - 1] < t1:
                    marks[k] = 1
                break
    return marks


def _has_fermata(n):
    return 'Fer' in (n.get('ornament') or '')


def chorale(path, chord_paths=None):
    """BCMCL の 1 曲から流れごとの Sequence を作る。chord_paths: {'A': Algorithm_A の同じ曲のパス, ...}(なければ和音名の流れは作らない)。
    戻り値: dict(streams={流れ: Sequence}, info=記録(装飾の音・重音・調・切り口の照合))"""
    tpqn, notes, _, measures = musicxml.read(path)
    voices, chordify = voice_parts(path)
    m0 = measures[0]
    fifths, beats, beat_type = m0['fifths'], m0['beats'], m0['beat_type']
    bar = Fraction(beats * 4, beat_type)                       # 四分音符の数
    first_len = Fraction(m0['length'], tpqn)
    offset = bar - first_len if 0 < first_len < bar else Fraction(0)   # 弱起: 1 小節目の頭が小節の長さの倍数になるよう前に空白
    q = lambda t: Fraction(t, tpqn) + offset                  # noqa: E731
    lines, info = {}, dict(parts=voices, chordify_part=chordify, grace=0, dropped=0, pickup=float(offset))
    for k, part in enumerate(voices, 1):
        line, grace, dropped = _line(notes, part, highest=(k != 4))
        lines[k] = line
        info['grace'] += grace
        info['dropped'] += dropped
    mode, how = _mode(fifths, [(n['pitch'], n['dur_ticks']) for n in lines[4]])
    info.update(fifths=fifths, mode=mode, mode_rule=how, barlength=float(bar))

    def seq(name, events):
        return Sequence(name=name, events=events, keysig=fifths, mode=mode, barlength=bar, pulses=beats)

    def events(line, voice=1):
        marks = _phrases(line, _has_fermata)
        return [Event(onset=q(n['stime']), dur=Fraction(n['dur_ticks'], tpqn), pitch=n['pitch'], note_ids=(n['note_id'],),
                      voice=voice, phrase=ph) for n, ph in zip(line, marks)]

    name = piece_name(path)
    streams = dict(melody=seq(name, events(lines[1])), bass=seq(name, events(lines[4])),
                   harmony=seq(name, [e for k in (1, 2, 3, 4) for e in events(lines[k], voice=k)]))
    info['melody_fermatas'] = sum(1 for n in lines[1] if _has_fermata(n))
    # 和音をまとめた段の切り口と、P1〜P4 から作った切り口の照合
    _, elements = musicxml.note_elements(path)
    cslices = _chordify_slices(elements, chordify, q)
    mine = harmony_slices(streams['harmony'])
    info['slices'] = len(mine)
    info['chordify_slices'] = len(cslices)
    a = [(s.onset, frozenset(p % 12 for p in s.pitches)) for s in mine]
    b = [(t, pcs) for t, pcs in cslices]
    info['slices_same_onsets'] = [x[0] for x in a] == [x[0] for x in b]
    info['slices_same'] = a == b
    info['slices_diff'] = _first_diff(a, b)
    # 和音をまとめた段は、器楽・通奏低音を含むすべてのパートの切り口(BCMCL の全 123 曲で確かめた)
    others = [n for i, n in notes.items() if n['kind'] == 'chord' and int(i.split('-')[0][1:]) < chordify]
    ons = sorted({n['stime'] for n in others})
    allp = [(q(t), frozenset(n['pitch'] % 12 for n in others if n['stime'] <= t < n['stime'] + n['dur_ticks'])) for t in ons]
    info['slices_all_parts_same'] = allp == b
    for alg in CHORD_ALGORITHMS:
        p = (chord_paths or {}).get(alg)
        if p:
            evs = chord_events(p, chordify, q)
            for e, ph in zip(evs, phrase_marks([e.onset for e in evs], streams['melody'])):
                e.phrase = ph
            streams[f'chord_{alg.lower()}'] = seq(name, evs)
    return dict(streams=streams, info=info, tpqn=tpqn, measures=measures, offset=offset)


def _first_diff(a, b):
    for k, (x, y) in enumerate(zip(a, b)):
        if x != y:
            return f'{k} 番目: 声部から {float(x[0])} {sorted(x[1])} / まとめた段 {float(y[0])} {sorted(y[1])}'
    if len(a) != len(b):
        return f'数が違う({len(a)} と {len(b)})'
    return ''


def _chordify_slices(elements, part, q):
    """和音をまとめた段の切り口: [(時刻, 音高クラスの集合)]。タイで続く音も含める(切り口の音として書かれているため)"""
    out = {}
    for e in elements:
        if e['part'] == part and not e['grace']:
            out.setdefault(q(e['stime']), set()).add(e['pitch'] % 12)
    return [(t, frozenset(v)) for t, v in sorted(out.items())]


def chord_events(path, chordify, q):
    """和音をまとめた段の和音名(歌詞の 5 番。2 つ目の候補(6 番)は使わない)の出来事。和音名のない切り口は飛ばす。
    pitch は 0(chord_codes で符号にする)、label に和音名、note_ids にその切り口の(歌詞の付いた)音符ID。
    長さは次の和音名の切り口まで(最後は四分音符 1 つ。IDyOM の予測には使わない)"""
    tpqn, els = musicxml.note_elements(path)
    rows = sorted((e['stime'], e['note_id'], e['lyrics'].get('5', '')) for e in els if e['part'] == chordify and e['lyrics'])
    rows = [(t, i, lab) for t, i, lab in rows if lab]
    out = []
    for k, (t, i, lab) in enumerate(rows):
        nxt = rows[k + 1][0] if k + 1 < len(rows) else None
        dur = Fraction(nxt - t, tpqn) if nxt is not None else Fraction(1)
        out.append(Event(onset=q(t), dur=dur, pitch=0, note_ids=(i,), label=lab))
    return out


NOTE_PC = {'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}


def tonic_pc(fifths, mode):
    """調号と長短(0 長調・9 短調)から主音の音高クラス"""
    return ((fifths * 7) % 12 + (9 if mode == 9 else 0)) % 12


def relative_chord(label, tonic):
    """music21 の和音名(F#m7・B-・A/o7 など)の根音を主音からの半音数にした名前(例: 主音 G で D7 -> 7:7)。
    根音が読めなければ元の名前のまま"""
    m = re.match(r'([A-G])([#-]*)(.*)$', label)
    if not m:
        return label
    pc = (NOTE_PC[m.group(1)] + m.group(2).count('#') - m.group(2).count('-')) % 12
    return f'{(pc - tonic) % 12}:{m.group(3)}'


def relative_stream(seq, kind):
    """主音からの相対にした流れ(調を移しても同じ符号になる)。kind: 'chord'(和音名の根音)か 'pcset'(label が '0-4-7' の集合)"""
    t = tonic_pc(seq.keysig, seq.mode)
    evs = []
    for e in seq.events:
        if kind == 'chord':
            lab = relative_chord(e.label, t)
        else:
            lab = '-'.join(map(str, sorted((int(x) - t) % 12 for x in e.label.split('-'))))
        evs.append(Event(onset=e.onset, dur=e.dur, pitch=0, note_ids=e.note_ids, voice=e.voice, phrase=e.phrase, label=lab))
    return Sequence(name=seq.name, events=evs, keysig=seq.keysig, mode=seq.mode, barlength=seq.barlength, pulses=seq.pulses,
                    info=dict(seq.info))


def chord_codes(seqs):
    """和音名の流れの label を整数(1 から、名前の順)にして pitch に入れる。戻り値: {和音名: 整数}"""
    labels = sorted({e.label for s in seqs for e in s.events})
    code = {lab: k for k, lab in enumerate(labels, 1)}
    for s in seqs:
        for e in s.events:
            e.pitch = code[e.label]
    return code


def soprano_intervals(pitches):
    """同じ音の繰り返しを除いた音程の列(T53 の train_models.soprano_intervals と同じ)"""
    return [b - a for a, b in zip(pitches, pitches[1:]) if a != b]


def make_groups(sopranos, threshold=GROUP_THRESHOLD):
    """同じ旋律・a/b の版を 1 つの組にする(union-find)。sopranos: {曲名: ソプラノの音高の列}。
    T53(scripts/score/harmonic_analysis/train_models.py の make_groups)と同じ規則。戻り値: 組の list(曲名の list、名前の順)"""
    names = sorted(sopranos)
    parent = {n: n for n in names}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    seqs = {n: soprano_intervals(sopranos[n]) for n in names}
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            if a.rstrip('ab') == b.rstrip('ab') or \
                    difflib.SequenceMatcher(None, seqs[a], seqs[b], autojunk=False).ratio() >= threshold:
                parent[find(a)] = find(b)
    groups = {}
    for n in names:
        groups.setdefault(find(n), []).append(n)
    return sorted(groups.values())


def group_folds(names, groups, k=10):
    """組を守った k 分割(scikit-learn の GroupKFold と同じ決め方: 大きい組から、いま最も曲の少ない分割に入れる)。
    戻り値: 分割ごとの曲の番号(names の中の位置、0 から)の list"""
    pos = {n: i for i, n in enumerate(names)}
    order = sorted(groups, key=lambda g: (-len(g), g[0]))
    folds = [[] for _ in range(k)]
    for g in order:
        f = min(range(k), key=lambda j: (len(folds[j]), j))
        folds[f] += [pos[n] for n in g]
    return [sorted(f) for f in folds]


def random_folds(n, k=10, seed=0):
    """組を守らない k 分割(比べるため)。曲の番号を乱数で並べ替えて順に配る"""
    import random
    idx = list(range(n))
    random.Random(seed).shuffle(idx)
    return [sorted(idx[j::k]) for j in range(k)]


# ---------------------------------------------------------------- PEDB のバッハの曲(T54)
#
# 1 パート 2 段のピアノの楽譜から、旋律・バス・和声の流れを作る。旋律・バスの取り出し方(LINE_METHODS):
#   voice    MusicXML の voice ごとの線(音のある voice のうち平均の音高が最も高いものを旋律、最も低いものをバス)。
#            インヴェンションの 2 声はほぼこのまま旋律の線。voice の中の重音は旋律で最高音・バスで最低音
#   staff    今の暫定(score_analysis/melody.py の top_voice と同じ考え): 上段の同じ時刻の最高音を旋律、下段の最低音をバス
#   extreme  鳴っている音の外側: 新しく鳴った音のうち最も高い音が、そのとき鳴っている(前から伸びている)音より高ければ旋律の音、
#            最も低い音が伸びている音より低ければバスの音(分散和音の前奏曲で、保持された音の上・下の線)
# 和声: harmony_pcset_rel(すべての音の切り口(IDyOM の :texture :harmony と同じ)の音高クラスの集合、主音からの相対)と、
#       chord_d_rel((b') ha_direct の和音名の並び。chord_units の単位の指定どおり。BCMCL の chord_d_rel と同じ符号)
# 出来事の new_ids(その時刻・単位で鳴り始めた音符 ID)は、和声の流れでは Event の属性 new_ids に入れる(なければ note_ids)
LINE_METHODS = ('voice', 'staff', 'extreme')
MODE_OF = {'major': 0, 'minor': 9}


def score_key(path):
    """MusicXML の最初の調号と mode -> (fifths, mode(0 長調・9 短調。書いてなければ None), 決め方)"""
    root = musicxml._root(path)
    k = root.find('.//attributes/key')
    if k is None:
        return 0, None, 'なし'
    fifths = int(k.findtext('fifths') or 0)
    mode = MODE_OF.get((k.findtext('mode') or '').strip().lower())
    return fifths, mode, ('MusicXML の key の mode' if mode is not None else 'なし')


def _chord_notes(notes):
    """装飾の音(前打音・後打音)を除いた音。戻り値: (音の list, 除いた数)"""
    ns = [n for n in notes.values() if n.get('pitch') is not None]
    keep = [n for n in ns if n['kind'] == 'chord' and n['dur_ticks'] > 0]
    return keep, len(ns) - len(keep)


def _monophonic(ns, highest):
    """同じ時刻の重音を 1 音(最高音か最低音)にした線。戻り値: (音の list(時刻の順)、落とした数)"""
    by_t = {}
    for n in ns:
        by_t.setdefault(n['stime'], []).append(n)
    out, dropped = [], 0
    for t in sorted(by_t):
        g = sorted(by_t[t], key=lambda n: n['pitch'], reverse=highest)
        out.append(g[0])
        dropped += len(g) - 1
    return out, dropped


def score_lines(notes, method):
    """楽譜の音(musicxml.read の音符の辞書)から旋律とバスの線。戻り値: dict(melody=[音], bass=[音], info)"""
    ns, grace = _chord_notes(notes)
    info = dict(method=method, grace=grace)
    if method == 'voice':
        by_v = {}
        for n in ns:
            by_v.setdefault(n['voice'], []).append(n)
        mean = {v: sum(n['pitch'] for n in g) / len(g) for v, g in by_v.items()}
        order = sorted(mean, key=lambda v: -mean[v])
        info.update(voices={str(v + 1): dict(notes=len(by_v[v]), mean_pitch=round(mean[v], 2)) for v in order},
                    melody_voice=order[0] + 1, bass_voice=order[-1] + 1)
        mel, d1 = _monophonic(by_v[order[0]], True)
        bas, d2 = _monophonic(by_v[order[-1]], False)
    elif method == 'staff':
        mel, d1 = _monophonic([n for n in ns if n['staff'] == 1], True)
        bas, d2 = _monophonic([n for n in ns if n['staff'] != 1], False)
    elif method == 'extreme':
        by_t = {}
        for n in ns:
            by_t.setdefault(n['stime'], []).append(n)
        mel, bas, d1, d2 = [], [], 0, 0
        for t in sorted(by_t):
            new = by_t[t]
            held = [n['pitch'] for n in ns if n['stime'] < t < n['stime'] + n['dur_ticks']]
            hi = max(new, key=lambda n: n['pitch'])
            lo = min(new, key=lambda n: n['pitch'])
            if not held or hi['pitch'] > max(held):
                mel.append(hi)
            if not held or lo['pitch'] < min(held):
                bas.append(lo)
    else:
        raise ValueError(f'旋律・バスの取り出し方「{method}」が読めません({" / ".join(LINE_METHODS)})')
    info.update(melody=len(mel), bass=len(bas), dropped=d1 + d2)
    return dict(melody=mel, bass=bas, info=info)


def mark_phrases(onsets, durs, heads=(), cadences=()):
    """句の印を出来事に付ける: 最初の出来事と、句の頭(位置)以降の最初の出来事を +1、終止の位置で鳴っている出来事
    (なければその後の最初の出来事)を -1(-1 を優先)。onsets は昇順、位置は onsets と同じ単位"""
    marks = [0] * len(onsets)
    if not onsets:
        return marks

    def first_at(t):
        return next((k for k, o in enumerate(onsets) if o >= t), None)

    marks[0] = 1
    for h in heads or ():
        k = first_at(h)
        if k is not None:
            marks[k] = 1
    for c in cadences or ():
        k = next((k for k, (o, d) in enumerate(zip(onsets, durs)) if o <= c < o + d), None)
        k = first_at(c) if k is None else k
        if k is not None:
            marks[k] = -1
    return marks


def score_streams(path, line_method='voice', units=None, tonic=None, heads=(), cadences=()):
    """PEDB のピアノの楽譜から流れごとの Sequence(T54)。
    units: chord_units.judge の結果(単位ごとの和音名。None なら chord_d_rel を作らない)。
    tonic: 主音の音高クラス(None なら曲の調 = 調号と mode。mode がなければ _mode の規則)。
    heads・cadences: 句の頭・終止の位置(四分音符の Fraction、楽譜の頭が 0)。phrase の印にする(IDyOM の予測には使わない)。
    流れ: melody・bass(単旋律)、harmony_pcset_rel(すべての音の切り口の音高クラスの集合を主音からの相対にした名前を label に)、
    chord_d_rel(和音名の根音を主音からの相対にした名前を label に)。和声の 2 つは chord_codes で整数にしてから IDyOM に渡す。
    戻り値: dict(streams, info, offset(弱起の空白), tpqn, measures)"""
    tpqn, notes, _, measures = musicxml.read(path)
    fifths, mode, how = score_key(path)
    lines = score_lines(notes, line_method)
    if mode is None:
        mode, how = _mode(fifths, [(n['pitch'], n['dur_ticks']) for n in lines['bass']])
    m0 = measures[0]
    bar = Fraction(m0['beats'] * 4, m0['beat_type'])
    first_len = Fraction(m0['length'], tpqn)
    offset = bar - first_len if 0 < first_len < bar else Fraction(0)
    q = lambda t: Fraction(t, tpqn) + offset                  # noqa: E731
    t0 = tonic_pc(fifths, mode) if tonic is None else tonic
    info = dict(lines=lines['info'], fifths=fifths, mode=mode, mode_rule=how, tonic=t0, barlength=float(bar),
                pickup=float(offset))
    name = os.path.splitext(os.path.basename(path))[0]

    def seq(events):
        return Sequence(name=name, events=events, keysig=fifths, mode=mode, barlength=bar, pulses=m0['beats'])

    sh = [Fraction(x) + offset for x in (heads or ())]
    sc = [Fraction(x) + offset for x in (cadences or ())]

    def marked(evs):
        for e, ph in zip(evs, mark_phrases([e.onset for e in evs], [e.dur for e in evs], sh, sc)):
            e.phrase = ph
        return evs

    def line_events(line):
        return marked([Event(onset=q(n['stime']), dur=Fraction(n['dur_ticks'], tpqn), pitch=n['pitch'],
                             note_ids=(n['note_id'],)) for n in line])

    streams = dict(melody=seq(line_events(lines['melody'])), bass=seq(line_events(lines['bass'])))
    # すべての音の切り口(IDyOM の :texture :harmony と同じ規則。前から伸びている音を含む)
    ns, _ = _chord_notes(notes)
    ns.sort(key=lambda n: (n['stime'], n['pitch']))
    allev = seq([Event(onset=q(n['stime']), dur=Fraction(n['dur_ticks'], tpqn), pitch=n['pitch'], note_ids=(n['note_id'],))
                 for n in ns])
    evs = []
    for s in harmony_slices(allev):
        e = Event(onset=s.onset, dur=s.dur, pitch=0, note_ids=s.note_ids,
                  label='-'.join(map(str, sorted({(p - t0) % 12 for p in s.pitches}))))
        e.new_ids = s.new_ids
        evs.append(e)
    streams['harmony_pcset_rel'] = seq(marked(evs))
    info['slices'] = len(evs)
    info['single_pc_slices'] = sum(1 for e in evs if '-' not in e.label)
    if units is not None:
        from score_analysis import chord_dnn
        evs = []
        for u in units:
            if not u.get('cls'):
                continue
            e = Event(onset=q(u['start']), dur=Fraction(u['end'] - u['start'], tpqn), pitch=0,
                      note_ids=tuple(n['note_id'] for n in ns if n['stime'] < u['end'] and n['stime'] + n['dur_ticks'] > u['start']),
                      label=relative_chord(chord_dnn.label_name(u['cls']), t0))
            e.new_ids = tuple(n['note_id'] for n in ns if u['start'] <= n['stime'] < u['end'])
            e.chord = chord_dnn.label_name(u['cls'])
            evs.append(e)
        streams['chord_d_rel'] = seq(marked(evs))
        info['units'] = len(units)
        info['units_without_chord'] = sum(1 for u in units if not u.get('cls'))
    return dict(streams=streams, info=info, offset=offset, tpqn=tpqn, measures=measures)
