"""ピアノの楽譜(1 パート 2 段)を、voice ごとのパートに分けた MusicXML にする(T53 の手順 3 の (a) Algorithm E の入力)

harmonic_analysis の規則(Algorithm A〜E)は「1 パート = 1 声部、最後のパートが低音」を前提にする
(get_pitch_class_for_four_voice はパートごとに切り口の拍の位置の音を探す)。PEDB のバッハの楽譜は 1 パート 2 段で、
voice の番号が曲ごとに違う(inv002 の下段は voice 3、voice 2 は全休符だけ)ので、中身で決める:
  - 音のある voice だけを使い、平均の音高の高い順に並べる(低音が最後)
  - 和音(1 つの voice に同時に 2 音以上)は 1 音だけ残す(低音の voice は最低音、ほかは最高音)。消した数を数える
  - 装飾音(grace)は消す(長さがなく、規則の拍の探し方に合わない)
  - 音のない所は休符で埋める(各パートの小節が拍子どおりにそろうように)
  - 段・符尾・連桁・歌詞は消す。音部記号は、最後のパートをヘ音記号、ほかをト音記号にする
標準ライブラリと music_io だけで動く(リポジトリの .venv)。楽譜は読むだけで、書くのは --out のフォルダ(リポジトリの外か output/ の下)。

出力: <out>/<楽譜名>_lyric.xml(harmonic_analysis の lyrics_to_chordify はファイル名に lyric を含むものを読む)と、
      <out>/split_voices.json(曲ごとの voice の並び・消した音・声部の交差の数)

使い方:
    python scripts/score/harmonic_analysis/split_voices.py --out <フォルダ> <楽譜.xml> ...
    <規則の環境>/bin/python scripts/score/harmonic_analysis/run_rules.py --work <作業> --input <フォルダ> --steps E
"""

import argparse
import copy
import json
import os
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', 'src'))
from music_io import musicxml  # noqa: E402

DROP = ('staff', 'stem', 'beam', 'lyric', 'voice', 'chord')


def _notes_by_voice(part):
    """小節ごとに [(voice, 位置(divisions), 長さ, note 要素)] と、小節の長さ・属性"""
    out = []
    div = 1
    for m in part.findall('measure'):
        cur = mx = 0
        items, attrs = [], []
        last = 0
        for el in m:
            if el.tag == 'attributes':
                attrs.append(el)
                if el.find('divisions') is not None:
                    div = int(el.findtext('divisions'))
            elif el.tag == 'backup':
                cur -= int(el.findtext('duration'))
            elif el.tag == 'forward':
                cur += int(el.findtext('duration'))
                mx = max(mx, cur)
            elif el.tag == 'note':
                d = int(el.findtext('duration') or 0)
                grace = el.find('grace') is not None
                chord = el.find('chord') is not None
                pos = last if chord else cur
                if not chord and not grace:
                    last = cur
                    cur += d
                    mx = max(mx, cur)
                items.append((el.findtext('voice') or '1', pos, d, el, grace, chord))
        out.append(dict(m=m, items=items, attrs=attrs, length=mx, div=div))
    return out


def _midi(el):
    p = el.find('pitch')
    if p is None:
        return None
    return musicxml._midi(p.findtext('step'), int(round(float(p.findtext('alter') or 0))), int(p.findtext('octave')))


def _rest(d):
    n = ET.Element('note')
    ET.SubElement(n, 'rest')
    ET.SubElement(n, 'duration').text = str(d)
    ET.SubElement(n, 'voice').text = '1'
    return n


def split(path):
    tree = ET.parse(path) if not open(path, 'rb').read(2) == b'PK' else None
    root = tree.getroot() if tree is not None else ET.fromstring(musicxml.extract_mxl(open(path, 'rb').read()))
    parts = root.findall('part')
    if len(parts) != 1:
        raise ValueError(f'1 パートの楽譜だけ扱う({len(parts)} パート)')
    meas = _notes_by_voice(parts[0])
    stat = dict(dropped_chord=0, dropped_grace=0)
    pitches = {}
    for mm in meas:
        for v, pos, d, el, grace, chord in mm['items']:
            if grace:
                continue
            mp = _midi(el)
            if mp is not None:
                pitches.setdefault(v, []).append(mp)
    voices = sorted(pitches, key=lambda v: -sum(pitches[v]) / len(pitches[v]))
    stat['voices'] = [dict(voice=v, notes=len(pitches[v]), mean_pitch=round(sum(pitches[v]) / len(pitches[v]), 1)) for v in voices]
    # 新しい楽譜: part-list と、voice ごとの part
    new = ET.Element('score-partwise', root.attrib)
    for tag in ('work', 'movement-title', 'identification', 'defaults'):
        el = root.find(tag)
        if el is not None:
            new.append(copy.deepcopy(el))
    pl = ET.SubElement(new, 'part-list')
    for k, v in enumerate(voices, 1):
        sp = ET.SubElement(pl, 'score-part', id=f'P{k}')
        ET.SubElement(sp, 'part-name').text = f'voice {v}'
    for k, v in enumerate(voices, 1):
        lowest = k == len(voices)
        part = ET.SubElement(new, 'part', id=f'P{k}')
        for mi, mm in enumerate(meas):
            m = ET.SubElement(part, 'measure', number=mm['m'].get('number', str(mi + 1)))
            if mm['m'].get('implicit'):
                m.set('implicit', mm['m'].get('implicit'))
            for a in mm['attrs']:
                a2 = copy.deepcopy(a)
                for st in a2.findall('staves'):
                    a2.remove(st)
                for cl in a2.findall('clef'):
                    a2.remove(cl)
                if mi == 0:
                    cl = ET.SubElement(a2, 'clef')
                    ET.SubElement(cl, 'sign').text = 'F' if lowest else 'G'
                    ET.SubElement(cl, 'line').text = '4' if lowest else '2'
                if len(a2):
                    m.append(a2)
            # この voice の音(和音は 1 音だけ)
            chosen = {}
            for vv, pos, d, el, grace, chord in mm['items']:
                if vv != v:
                    continue
                if grace:
                    stat['dropped_grace'] += 1
                    continue
                if el.find('rest') is not None:
                    continue
                mp = _midi(el)
                if pos in chosen:
                    stat['dropped_chord'] += 1
                    keep = chosen[pos]
                    if (lowest and mp < keep[2]) or (not lowest and mp > keep[2]):
                        chosen[pos] = (d, el, mp)
                    continue
                chosen[pos] = (d, el, mp)
            cur = 0
            for pos in sorted(chosen):
                d, el, mp = chosen[pos]
                if pos < cur:   # 同じ voice の中で重なる(まれ)。後の音を詰める
                    d -= cur - pos
                    if d <= 0:
                        continue
                    pos = cur
                if pos > cur:
                    m.append(_rest(pos - cur))
                n = copy.deepcopy(el)
                for tag in DROP:
                    for x in n.findall(tag):
                        n.remove(x)
                n.find('duration').text = str(d)
                vo = ET.Element('voice')
                vo.text = '1'
                n.insert(list(n).index(n.find('duration')) + 1, vo)
                m.append(n)
                cur = pos + d
            if cur < mm['length']:
                m.append(_rest(mm['length'] - cur))
    return ET.ElementTree(new), stat


def crossings(path):
    """声部の交差: 音の頭の時刻のうち、最後の voice(低音)の鳴っている音が、ほかの voice の鳴っている音より高い時刻の数"""
    tpqn, notes, _, _ = musicxml.read(path)
    ns = [n for n in notes.values() if n['kind'] == 'chord']
    by = {}
    for n in ns:
        by.setdefault(n['voice'], []).append(n)
    if len(by) < 2:
        return 0, 0
    order = sorted(by, key=lambda v: -sum(n['pitch'] for n in by[v]) / len(by[v]))
    low = order[-1]
    times = sorted({n['stime'] for n in ns})
    cnt = 0
    for t in times:
        snd = {v: [n['pitch'] for n in by[v] if n['stime'] <= t < n['stime'] + n['dur_ticks']] for v in order}
        if snd[low] and any(snd[v] and min(snd[v]) < max(snd[low]) for v in order[:-1]):
            cnt += 1
    return cnt, len(times)


def main():
    ap = argparse.ArgumentParser(description='ピアノの楽譜を voice ごとのパートに分けた MusicXML にする')
    ap.add_argument('xml', nargs='+')
    ap.add_argument('--out', required=True)
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    stats = {}
    for x in args.xml:
        stem = os.path.splitext(os.path.basename(x))[0]
        tree, stat = split(x)
        stat['crossings'], stat['onsets'] = crossings(x)
        out = os.path.join(args.out, stem + '_lyric.xml')
        tree.write(out, encoding='UTF-8', xml_declaration=True)
        stats[stem] = stat
        print(f"{stem}: voice {[v['voice'] for v in stat['voices']]}(高い順)、消した和音の音 {stat['dropped_chord']}・装飾音 {stat['dropped_grace']}、"
              f"声部の交差 {stat['crossings']}/{stat['onsets']} 時刻 -> {out}")
    with open(os.path.join(args.out, 'split_voices.json'), 'w') as f:
        json.dump(stats, f, ensure_ascii=False, indent=1)


if __name__ == '__main__':
    main()
