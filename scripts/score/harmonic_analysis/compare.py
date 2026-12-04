"""harmonic_analysis の出力の和音名を比べる(T53)。標準ライブラリだけで動く(リポジトリの .venv でよい)

1. reproduce: 作業のフォルダで動かした Algorithm A〜D の出力が BCMCL v1.0 と一致するか
   - Algorithm_*_all_chords.txt(曲名の行と和音名のリストの行が交互)を曲ごと・切り口ごとに比べる
   - 和音名の付いた MusicXML(Algorithm_*/*.xml)の最後のパート(和音をまとめた段)の歌詞を切り口ごとに比べる
2. methods: 数字付き低音を使わずに出した和音名(Algorithm E の MusicXML、学習したモデルの予測の JSON)を、
   BCMCL の Algorithm D と切り口ごとに比べる。和音名は music21 の書き方(根音 + 種類。B- は変ロ、F#o は減三和音、
   A/o7 は半減七、E-M7 は長七)。異名同音はそろえ、3 つの段階で数える:
     根音: 根音の音高クラスが同じ / 三和音: 根音と三和音の種類(長・短・減・増。七の和音は三和音に落とす)/
     完全: 根音と種類(七の和音の種類まで)
   D に和音名が 2 つある切り口は、どちらかに合えば一致とする。和音名のない切り口は直前の和音名を引き継ぐ(BCMCL の約束)

3. fb: 推定した数字付き低音をバッハの数字と比べる(完全一致と、省ける数字を除いた一致)

使い方:
    python scripts/score/harmonic_analysis/compare.py reproduce --ours <作業>/Bach_chorale_FB/FB_source/musicXML_master/BCMCL --ref <BCMCL>
    python scripts/score/harmonic_analysis/compare.py methods --ref <BCMCL>/Algorithm_D --xml E=<作業>/.../BCMCL/Algorithm_E \\
        --pred b=<予測の JSON のフォルダ> [--train-overlap <曲名の一覧>]
    python scripts/score/harmonic_analysis/compare.py fb --slices <slices.py の出力> --pred <train_models.py の出力>/c_fb
"""

import argparse
import ast
import json
import os
import re
import xml.etree.ElementTree as ET
from collections import defaultdict

STEP_PC = {'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}
TRIAD = {'': 'M', 'M': 'M', '7': 'M', 'M7': 'M', 'm': 'm', 'm7': 'm', 'o': 'o', 'o7': 'o', '/o7': 'o', '+': '+'}
LABEL_RE = re.compile(r'^([A-G])([#-]*)(.*)$')


def piece_name(fn):
    """ファイル名から曲名(BWV_10.07a など)を取り出す"""
    m = re.match(r'(BWV_[0-9]+(?:\.[0-9]+)?[ab]?)', os.path.basename(fn))
    return m.group(1) if m else os.path.basename(fn)


def parse_label(label):
    """和音名 -> (根音の音高クラス, 種類)。読めなければ None"""
    m = LABEL_RE.match(label.strip())
    if not m:
        return None
    pc = (STEP_PC[m.group(1)] + m.group(2).count('#') - m.group(2).count('-')) % 12
    q = m.group(3).replace('?', '').replace('!', '').strip()
    return pc, q


def match_level(a, b):
    """2 つの和音名がどの段階まで合うか: 3 完全 / 2 三和音 / 1 根音 / 0 違う"""
    pa, pb = parse_label(a), parse_label(b)
    if pa is None or pb is None or pa[0] != pb[0]:
        return 0
    if pa[1] == pb[1]:
        return 3
    if TRIAD.get(pa[1], pa[1]) == TRIAD.get(pb[1], pb[1]):
        return 2
    return 1


def best_level(cands, refs):
    return max((match_level(a, b) for a in cands for b in refs), default=0)


def xml_slices(path):
    """和音名の付いた MusicXML の最後のパートから、切り口ごとの歌詞の文字列のリストを返す(休符・和音の 2 番目以降の音は除く)"""
    root = ET.parse(path).getroot()
    parts = root.findall('part')
    out = []
    for meas in parts[-1].findall('measure'):
        for n in meas.findall('note'):
            if n.find('chord') is not None or n.find('rest') is not None:
                continue
            texts = []
            for ly in n.findall('lyric'):
                t = ly.findtext('text')
                if t is not None and t.strip():
                    texts.append(t.strip())
            out.append(texts)
    return out


def labels_of(texts):
    """歌詞のうち和音名(大文字で始まる)だけ"""
    return [t for t in texts if t[0].isalpha() and t[0].isupper()]


def carried(slices):
    """和音名のない切り口に直前の和音名を引き継ぐ"""
    out, prev = [], []
    for texts in slices:
        lab = labels_of(texts)
        if lab:
            prev = lab
        out.append(lab or prev)
    return out


def read_all_chords(path):
    """Algorithm_*_all_chords.txt -> {曲名: [[和音名, ...], ...]}"""
    res = {}
    with open(path) as f:
        lines = [ln.rstrip('\n') for ln in f if ln.strip()]
    for i in range(0, len(lines) - 1, 2):
        res[piece_name(lines[i])] = ast.literal_eval(lines[i + 1])
    return res


def xml_dir(d):
    return {piece_name(fn): os.path.join(d, fn) for fn in os.listdir(d) if fn.endswith('.xml')}


def cmd_reproduce(args):
    print('# 再現: 作業のフォルダの出力 と BCMCL v1.0')
    for alg in 'ABCD':
        ours = read_all_chords(os.path.join(args.ours, f'Algorithm_{alg}_all_chords.txt'))
        ref = read_all_chords(os.path.join(args.ref, f'Algorithm_{alg}_all_chords.txt'))
        common = sorted(set(ours) & set(ref))
        same_piece = sum(ours[p] == ref[p] for p in common)
        n_sl = n_same = n_len = 0
        for p in common:
            if len(ours[p]) != len(ref[p]):
                n_len += 1
            for a, b in zip(ours[p], ref[p]):
                n_sl += 1
                n_same += a == b
        print(f'Algorithm {alg} のテキスト: 曲 {len(ours)} / BCMCL {len(ref)}(共通 {len(common)})、'
              f'すべて同じ曲 {same_piece}、切り口の数が違う曲 {n_len}、'
              f'切り口の一致 {n_same}/{n_sl}({100 * n_same / max(n_sl, 1):.2f}%)')
        diff = [p for p in common if ours[p] != ref[p]]
        if diff:
            print('  違う曲:', ' '.join(diff[:20]) + (' …' if len(diff) > 20 else ''))
        # MusicXML の歌詞(数字・食い違い・和音名)を切り口ごとに
        xo = xml_dir(os.path.join(args.ours, f'Algorithm_{alg}'))
        xr = xml_dir(os.path.join(args.ref, f'Algorithm_{alg}'))
        common = sorted(set(xo) & set(xr))
        n_sl = n_lab = n_all = n_cnt = 0
        for p in common:
            so, sr = xml_slices(xo[p]), xml_slices(xr[p])
            if len(so) != len(sr):
                n_cnt += 1
            for a, b in zip(so, sr):
                n_sl += 1
                n_lab += labels_of(a) == labels_of(b)
                n_all += a == b
        print(f'Algorithm {alg} の MusicXML: 曲 {len(xo)} / BCMCL {len(xr)}(共通 {len(common)})、切り口の数が違う曲 {n_cnt}、'
              f'和音名の一致 {n_lab}/{n_sl}({100 * n_lab / max(n_sl, 1):.2f}%)、歌詞すべての一致 {n_all}/{n_sl}')


def load_pred_dir(d):
    """学習したモデルの予測: <曲名>.json の {"labels": [[和音名, ...], ...]}(切り口ごと)"""
    res = {}
    for fn in os.listdir(d):
        if fn.endswith('.json'):
            with open(os.path.join(d, fn)) as f:
                res[piece_name(fn)] = json.load(f)['labels']
    return res


def score(cands, refs, subset=None):
    tot = 0
    lv = [0, 0, 0, 0]
    n_cnt = 0
    for p, ref in refs.items():
        if subset is not None and p not in subset:
            continue
        if p not in cands:
            continue
        c = cands[p]
        if len(c) != len(ref):
            n_cnt += 1
        for a, b in zip(c, ref):
            if not b:
                continue
            tot += 1
            lv[best_level(a, b) if a else 0] += 1
    return tot, lv, n_cnt


def cmd_methods(args):
    refs = {p: carried(xml_slices(path)) for p, path in xml_dir(args.ref).items()}
    methods = {}
    for spec in args.xml or []:
        name, d = spec.split('=', 1)
        methods[name] = {p: carried(xml_slices(path)) for p, path in xml_dir(d).items()}
    for spec in args.pred or []:
        name, d = spec.split('=', 1)
        methods[name] = load_pred_dir(d)
    subsets = [('全曲', None)]
    if args.train_overlap:
        with open(args.train_overlap) as f:
            ov = {ln.split()[0] for ln in f if ln.strip() and not ln.startswith('#')}
        subsets += [('学習と重なる曲', ov), ('重ならない曲', set(refs) - ov)]
    print('| 手法 | 曲 | 切り口 | 根音 | 三和音 | 完全 |')
    print('|---|---|---|---|---|---|')
    for name, cands in methods.items():
        for sname, sub in subsets:
            tot, lv, n_cnt = score(cands, refs, sub)
            n_p = len([p for p in refs if p in cands and (sub is None or p in sub)])
            if tot == 0:
                continue
            r1 = lv[1] + lv[2] + lv[3]
            r2 = lv[2] + lv[3]
            print(f'| {name}({sname}) | {n_p} | {tot} | {100 * r1 / tot:.1f}% | {100 * r2 / tot:.1f}% | {100 * lv[3] / tot:.1f}% |'
                  + (f'(切り口の数が違う曲 {n_cnt})' if n_cnt else ''))


def fig_set(sl, bits):
    """半音数のビット -> (単音程の数, 臨時記号) の集合(slices.py の cand から)"""
    out = set()
    for r, b in enumerate(bits):
        if b and str(r) in sl['cand']:
            gen, txt = sl['cand'][str(r)]
            acc = ''.join(ch for ch in txt if not ch.isdigit())
            out.add((gen, acc))
    return out


def reduce_equiv(figs):
    """ISMIR 2020 の 3.2.2 節の「同じ意味の数字」をおおよそまねて、省ける数字を除く:
    3 は 4 がなく臨時記号もなければ省く。5 は 6 がなく臨時記号もなければ省く。6 は 4 と 3、4 と 2 と一緒なら省く。
    (論文の 5 の「6-5 の解決」、8 の規則は切り口 1 つでは判断できないので入れていない。8 は数字にしていない)"""
    gens = {g for g, _ in figs}
    out = set()
    for g, acc in figs:
        if g == 3 and not acc and 4 not in gens:
            continue
        if g == 5 and not acc and 6 not in gens:
            continue
        if g == 6 and not acc and 4 in gens and (3 in gens or 2 in gens):
            continue
        out.add((g, acc))
    return out


def cmd_fb(args):
    """推定した数字付き低音(train_models.py の c_fb)をバッハの数字(slices.py の fb_rel)と比べる"""
    tot = exact = equiv = 0
    tot_fig = exact_fig = equiv_fig = 0
    for fn in sorted(os.listdir(args.pred)):
        if not fn.endswith('.json'):
            continue
        with open(os.path.join(args.pred, fn)) as f:
            pred = json.load(f)['fb_rel']
        with open(os.path.join(args.slices, fn)) as f:
            sls = json.load(f)['slices']
        for sl, bits in zip(sls, pred):
            g, p = fig_set(sl, sl['fb_rel']), fig_set(sl, bits)
            e = p == g
            q = reduce_equiv(p) == reduce_equiv(g)
            tot += 1
            exact += e
            equiv += q
            if any(sl['fb_rel']):
                tot_fig += 1
                exact_fig += e
                equiv_fig += q
    print(f'数字付き低音の切り口ごとの一致: 完全 {100 * exact / tot:.1f}%、省ける数字を除いて {100 * equiv / tot:.1f}%(切り口 {tot})')
    print(f'  バッハが数字を付けた切り口だけ: 完全 {100 * exact_fig / tot_fig:.1f}%、省ける数字を除いて {100 * equiv_fig / tot_fig:.1f}%(切り口 {tot_fig})')


def main():
    ap = argparse.ArgumentParser(description='harmonic_analysis の和音名を比べる')
    sub = ap.add_subparsers(dest='cmd', required=True)
    a = sub.add_parser('reproduce')
    a.add_argument('--ours', required=True, help='作業のフォルダの musicXML_master/BCMCL')
    a.add_argument('--ref', required=True, help='BCMCL v1.0 の clone')
    b = sub.add_parser('methods')
    b.add_argument('--ref', required=True, help='正解にする和音名の MusicXML のフォルダ(BCMCL/Algorithm_D)')
    b.add_argument('--xml', action='append', help='名前=和音名の付いた MusicXML のフォルダ')
    b.add_argument('--pred', action='append', help='名前=予測の JSON のフォルダ')
    b.add_argument('--train-overlap', default=None, help='学習に入っていた曲名の一覧(1 行 1 曲)')
    c = sub.add_parser('fb')
    c.add_argument('--slices', required=True, help='slices.py の出力')
    c.add_argument('--pred', required=True, help='train_models.py の出力の c_fb')
    args = ap.parse_args()
    {'reproduce': cmd_reproduce, 'methods': cmd_methods, 'fb': cmd_fb}[args.cmd](args)


if __name__ == '__main__':
    main()
