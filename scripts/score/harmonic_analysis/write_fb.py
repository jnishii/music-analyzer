"""推定した数字付き低音を、歌詞の楽譜(*_FB_lyric.xml)の低音の歌詞として書き戻す(T53 の (c'))。標準ライブラリだけで動く

FB2lyrics.py の extract_FB_as_lyrics が作るのと同じ形にする: 低音の音ごとに、段(数字の重なり)ごとの歌詞を 1 つ、
その音の下の切り口ごとに「数字+長さ」をカンマでつなぐ(長さは 四分音符の数 × 拍子の分母 / 4)。
元の数字(バッハの注釈)は消す。書いたフォルダを run_rules.py --input に渡すと、推定した数字から Algorithm A〜D の和音名が付く。

数字の書き方(slices.py の cand): 低音からの単音程の数。調号から外れた音は臨時記号を前に付け、3 度は臨時記号だけ
(調号どおりなら 3)。2 度は 4 度と一緒なら 2、そうでなければ 9。数の大きい順に並べる。

使い方:
    python scripts/score/harmonic_analysis/write_fb.py --work <作業のフォルダ> --slices <slices.py の出力> --pred <train_models.py の出力>/c_fb \\
        --out <作業のフォルダ>/pred_fb/musicXML_master
"""

import argparse
import json
import os
import xml.etree.ElementTree as ET


def figures_for(sl, bits):
    figs = []
    gens = set()
    for r, b in enumerate(bits):
        if b and str(r) in sl['cand']:
            gens.add(sl['cand'][str(r)][0])
    for r, b in enumerate(bits):
        if not b or str(r) not in sl['cand']:
            continue
        gen, txt = sl['cand'][str(r)]
        if gen == 2 and 4 not in gens:
            txt = txt[:-1] + '9'
            gen = 9
        figs.append((gen, txt))
    return [t for _, t in sorted(figs, key=lambda x: -x[0])]


def fmt_dur(sl):
    return repr(float(sl['ql']) * sl['den'] / 4)


def bass_note_elements(part):
    """低音のパートの音(休符と和音の 2 番目以降を除く)の要素を順に"""
    out = []
    for meas in part.findall('measure'):
        for n in meas.findall('note'):
            if n.find('chord') is not None or n.find('rest') is not None:
                continue
            out.append(n)
    return out


def main():
    ap = argparse.ArgumentParser(description='推定した数字付き低音を歌詞の楽譜に書き戻す')
    ap.add_argument('--work', required=True)
    ap.add_argument('--slices', required=True)
    ap.add_argument('--pred', required=True)
    ap.add_argument('--out', required=True)
    args = ap.parse_args()
    mx = os.path.join(os.path.abspath(args.work), 'Bach_chorale_FB', 'FB_source', 'musicXML_master')
    os.makedirs(args.out, exist_ok=True)
    n_ok = n_bad = 0
    for fn in sorted(os.listdir(args.pred)):
        if not fn.endswith('.json'):
            continue
        name = fn[:-5]
        with open(os.path.join(args.pred, fn)) as f:
            pred = json.load(f)['fb_rel']
        with open(os.path.join(args.slices, name + '.json')) as f:
            d = json.load(f)
        tree = ET.parse(os.path.join(mx, name + '_FB_lyric.xml'))
        part = tree.getroot().findall('part')[-1]
        notes = bass_note_elements(part)
        if len(notes) != len(d['bass_notes']):
            print(f'{name}: 低音の音の数が合わない({len(notes)} と {len(d["bass_notes"])})。飛ばす')
            n_bad += 1
            continue
        for n in notes:
            for ly in n.findall('lyric'):
                n.remove(ly)
        # 元の数字付き低音の要素(figured-bass)も消す(music21 5.1 は読まないが、数字を使っていないことをはっきりさせるため)
        for p in tree.getroot().findall('part'):
            for meas in p.findall('measure'):
                for fb in meas.findall('figured-bass'):
                    meas.remove(fb)
        # 低音の音ごとに、その音の頭から次の音の頭までの切り口をまとめる
        per_note = {}
        cur = None
        for sl, bits in zip(d['slices'], pred):
            if sl['bass_note'] is not None:
                cur = sl['bass_note']
            if cur is None:
                continue
            per_note.setdefault(cur, []).append((sl, figures_for(sl, bits)))
        for k, items in per_note.items():
            if not any(f for _, f in items):
                continue
            layers = max(len(f) for _, f in items)
            for L in range(layers):
                parts = []
                for j, (sl, f) in enumerate(items):
                    if L == 0:
                        parts.append((f[0] if f else '') + '+' + fmt_dur(sl))
                    else:
                        parts.append(f[L] if L < len(f) else '')
                ly = ET.SubElement(notes[k], 'lyric', {'number': str(L + 1)})
                ET.SubElement(ly, 'text').text = ','.join(parts)
        tree.write(os.path.join(args.out, name + '_FB_lyric.xml'), encoding='unicode')
        n_ok += 1
    print(f'書き戻した曲 {n_ok}、飛ばした曲 {n_bad}: {args.out}')


if __name__ == '__main__':
    main()
