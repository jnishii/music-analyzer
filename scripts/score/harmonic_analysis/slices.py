"""コラールの切り口(onset slice)ごとの特徴量と正解を書き出す(T53 の (b')(c') の学習用)

**専用の環境で動かす**(Python 3.8 + music21 5.1.0)。harmonic_analysis のコードは読み込まない(自作)。
切り口は FB2lyrics.py の lyrics_to_chordify と同じ作り方にする(最後のパートを 1 オクターブ下げてから music21 の chordify)。
こうすると切り口の数と順が Algorithm A〜E の出力の和音名の段とそろう。

入力(作業のフォルダの musicXML_master の中。run_rules.py の extract・align の後):
    <名前>_FB_lyric.xml           数字付き低音を歌詞にした楽譜
    <名前>_FB_lyric_FB_align.xml  切り口ごとに数字を並べた段(最後のパート)
出力: <出力>/<名前>.json(1 曲 1 ファイル)
    slices: 切り口ごとに
        m, beat, bs(拍の強さ), ql(音価、四分音符), den(拍子の分母)
        abs: 鳴っている音高クラス(12)、on: そのうち新しく鳴った音高クラス(12)
        bass: 低音の音高クラス、rel: 低音からの半音数(12。0 は低音が上の声部で重なるとき)、rel_on: 新しく鳴った音の低音からの半音数
        fig: 数字付き低音の数字(元の注釈。なければ [])、fb_rel: 数字が示す音の低音からの半音数(12、学習の正解)
        cand: 半音数 -> その音を数字に書くときの文字列(数字の推定から歌詞を書き戻すため)
        bass_note: 低音のパートの何番目の音にあたるか(書き戻すとき)。その音の頭でなければ null
    soprano: ソプラノの音高(MIDI)の列(同じ旋律の曲をまとめるため)

使い方:
    <専用の環境>/bin/python scripts/score/harmonic_analysis/slices.py --work <作業のフォルダ> --out <出力のフォルダ>
"""

import argparse
import json
import os
import sys
import warnings

warnings.filterwarnings('ignore')
from music21 import converter, interval, key, meter, note  # noqa: E402

ACC = {1: '#', -1: 'b'}


def figure_numbers(fig):
    """数字の文字列のリストから、単音程の数(2〜7、8 と 1 は 1)の集合を作る。臨時記号だけの数字は 3"""
    nums = set()
    for f in fig:
        f = f.replace('_', '').strip()
        digits = ''.join(ch for ch in f if ch.isdigit())
        if digits:
            n = int(digits)
            if n == 9:
                n = 2
            elif n == 8:
                n = 1
            else:
                n = n % 7 or 7
            nums.add(n)
        elif f and all(ch in '#bn♯♭♮+' for ch in f):
            nums.add(3)
    return nums


def accidental_mark(p, ks):
    """調号から外れた音なら、数字に付ける臨時記号('#','b','n')を返す"""
    key_alter = 0
    if ks is not None:
        for kp in ks.alteredPitches:
            if kp.step == p.step:
                key_alter = kp.alter
    alter = p.alter if p.accidental is not None else 0
    if alter == key_alter:
        return ''
    if alter == 0:
        return 'n'
    return '#' if alter > key_alter else 'b'


def chord_notes(c):
    """和音の中の音(music21 5.1 には Chord.notes がない)"""
    return c._notes


def chord_lyrics(c):
    return [ly.text for ly in c.lyrics if ly.text and ly.text.strip()]


def extract(lyric_path, align_path):
    s = converter.parse(lyric_path)
    for n in s.parts[-1].recurse().notes:
        n.transpose(interval.Interval('P-8'), inPlace=True)
    bass_part = s.parts[-1]
    bass_notes = list(bass_part.recurse().notes)
    # 低音のパートの音の頭の位置(全体の拍)-> 番号
    bass_starts = {}
    for k, bn in enumerate(bass_notes):
        if bn.isNote:
            bass_starts[float(bn.getOffsetInHierarchy(s))] = k
    sChords = s.chordify()
    chords = list(sChords.recurse().getElementsByClass('Chord'))
    al = converter.parse(align_path)
    al_chords = list(al.parts[-1].recurse().getElementsByClass('Chord'))
    if len(al_chords) != len(chords):
        raise ValueError(f'切り口の数が合わない: {len(chords)} と {len(al_chords)}')
    ts = s.recurse().getElementsByClass(meter.TimeSignature)
    den = ts[0].denominator if ts else 4
    out = []
    for i, c in enumerate(chords):
        pitches = list(c.pitches)
        if not pitches:
            continue
        bass = min(pitches, key=lambda p: p.ps)
        abs_pc = [0] * 12
        on_pc = [0] * 12
        rel = [0] * 12
        rel_on = [0] * 12
        n_bass_pc = 0
        for n in chord_notes(c):
            pc = n.pitch.pitchClass
            abs_pc[pc] = 1
            new = n.tie is None or n.tie.type == 'start'
            if new:
                on_pc[pc] = 1
            r = (pc - bass.pitchClass) % 12
            if r == 0:
                n_bass_pc += 1
            else:
                rel[r] = 1
                if new:
                    rel_on[r] = 1
        if n_bass_pc > 1:
            rel[0] = 1
        fig = chord_lyrics(al_chords[i])
        nums = figure_numbers(fig)
        try:
            ks = c.getContextByClass(key.KeySignature)
        except Exception:
            ks = None
        fb_rel = [0] * 12
        cand = {}
        for n in chord_notes(c):
            p = n.pitch
            if p is bass or p.ps == bass.ps:
                continue
            gen = interval.Interval(noteStart=note.Note(bass), noteEnd=note.Note(p)).generic.simpleUndirected
            r = (p.pitchClass - bass.pitchClass) % 12
            if gen in nums:
                fb_rel[r] = 1
            if gen == 1:
                continue  # 8 度は書かない
            mark = accidental_mark(p, ks)
            if gen == 3:
                txt = mark if mark else '3'
            else:
                txt = mark + str(gen)
            cand.setdefault(str(r), [gen, txt])
        off = float(c.getOffsetInHierarchy(sChords))
        out.append({
            'i': i, 'm': c.measureNumber, 'beat': float(c.beat), 'bs': float(c.beatStrength),
            'ql': float(c.duration.quarterLength), 'den': den,
            'abs': abs_pc, 'on': on_pc, 'bass': bass.pitchClass, 'rel': rel, 'rel_on': rel_on,
            'fig': fig, 'fb_rel': fb_rel, 'cand': cand,
            'off': off, 'bass_note': bass_starts.get(off),
        })
    soprano = [int(n.pitch.midi) for n in s.parts[0].recurse().notes if n.isNote]
    return {'n_chords': len(chords), 'slices': out, 'soprano': soprano,
            'bass_notes': [bn.nameWithOctave if bn.isNote else None for bn in bass_notes]}


def main():
    ap = argparse.ArgumentParser(description='切り口ごとの特徴量と数字付き低音の正解を書き出す')
    ap.add_argument('--work', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--only', default=None, help='この文字列を含む曲だけ(確認用)')
    args = ap.parse_args()
    mx = os.path.join(os.path.abspath(args.work), 'Bach_chorale_FB', 'FB_source', 'musicXML_master')
    os.makedirs(args.out, exist_ok=True)
    names = sorted(f[:-len('_FB_lyric_FB_align.xml')] for f in os.listdir(mx) if f.endswith('_FB_lyric_FB_align.xml'))
    for name in names:
        if args.only and args.only not in name:
            continue
        try:
            d = extract(os.path.join(mx, name + '_FB_lyric.xml'), os.path.join(mx, name + '_FB_lyric_FB_align.xml'))
        except Exception as e:  # 読めない曲は飛ばして記録する
            print(f'{name}: 飛ばした({e})', file=sys.stderr)
            continue
        d['name'] = name
        with open(os.path.join(args.out, name + '.json'), 'w') as f:
            json.dump(d, f)
        print(name, len(d['slices']), flush=True)


if __name__ == '__main__':
    main()
