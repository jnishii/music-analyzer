#!/usr/bin/env python3
"""調・和声・終止の自動分析(score_analysis/harmony.py)を、DCML の人手の注釈と比べる

使い方: python3 scripts/score/eval_harmony.py --dcml <DCML のリポジトリを置いたフォルダ> [--data PEDBのフォルダ] [--verbose 曲名]
  --dcml の下に mozart_piano_sonatas/ beethoven_piano_sonatas/ chopin_mazurkas/ の harmonies/*.harmonies.tsv を置く
  (https://github.com/DCMLab の各リポジトリ。CC BY-NC-SA 4.0。リポジトリには入れない)

比べ方(楽譜の八分音符の格子の各点で、その時点の両方のラベルを比べ、時間の割合で数える)
  調:         主音と長短が一致
  根音:       和音の根音の音高クラスが一致(調は問わない)
  ローマ数字: 調と根音と三和音の型(長・短・減・増。七の音と転回形は問わない)が一致
  完全:       ローマ数字に加えて、和音の型(七の和音の種類まで)と最低音が一致
  DCML の終止の 6-4(V(64))は I64 として比べる(この分析は I64 と書くため)
終止: DCML の cadence(PAC IAC HC DC EC PC)と、位置の差が 1.5 拍(四分音符)以内なら一致。適合率・再現率と、一致したものの種類の一致率
句の頭: DCML の phraseend の { と }{ の位置と、一対一の対応で 1 拍以内(付点四分・二分の拍子はその長さ)なら一致。1 小節以内も出す。
  曲の最初の音から 1 拍以内と、最後の音の始まりより後の句の頭は数えない
--phrase-cadence を付けると、終止を句の境界を使って選ぶ(T32 の試み。既定は T31 の決め方。句の頭の数字は同じ)
調整に使ったのは DEV の曲だけ。TEST の数字は調整に使っていない(T32 の手順は docs/score_analysis_evaluation.md)
"""
import argparse
import csv
import glob
import os
import sys
from fractions import Fraction

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'src'))
from music_io import musicxml, pedb  # noqa: E402
from score_analysis import harmony  # noqa: E402


def k331_unfold(bar):
    """K.331 第1楽章の主題(PEDB は繰り返しを展開して 36 小節): PEDB の小節 -> DCML の小節"""
    return bar if bar <= 8 else bar - 8 if bar <= 26 else bar - 18


# PEDB の曲: (演奏フォルダ/楽譜, DCML のリポジトリ, DCML のファイル名, 小節の対応)
PIECES = {
    'bet-snt008-2': ('bet-snt008-2-h-p2/bet-snt008-2-h-p2.xml', 'beethoven_piano_sonatas', '08-2', None),
    'moz-snt331-1': ('moz-snt331-1-p-p1/moz-snt331-1-p_rep.xml', 'mozart_piano_sonatas', 'K331-1', k331_unfold),
    'bet-snt008-1': ('bet-snt008-1-s-p1/bet-snt008-1-henle.xml', 'beethoven_piano_sonatas', '08-1', None),
    'bet-snt008-3': ('bet-snt008-3-s-p2/bet-snt008-3-p2.xml', 'beethoven_piano_sonatas', '08-3', None),
    'chp-mzr013': ('chp-mzr013-s-p1/chp-mzr013_p1.xml', 'chopin_mazurkas', 'BI77-4op17-4', None),
    'chp-mzr019': ('chp-mzr019-s-p1/chp-mzr019.xml', 'chopin_mazurkas', 'BI105-2op30-2', None),
}
DEV = ['bet-snt008-2']

DEG_MAJOR = {'I': 0, 'II': 2, 'III': 4, 'IV': 5, 'V': 7, 'VI': 9, 'VII': 11}
DEG_MINOR = {'I': 0, 'II': 2, 'III': 3, 'IV': 5, 'V': 7, 'VI': 8, 'VII': 10}
QUAL = {'M': 'M', 'm': 'm', 'o': 'o', '+': '+', 'Mm7': 'M', 'MM7': 'M', 'mm7': 'm', 'mM7': 'm', '%7': 'o', 'o7': 'o',
        '+7': '+', '+M7': '+', 'ø7': 'o'}
TYPE = {'%7': 'ø7', '+7': 'Mm7', 'mM7': 'mm7', '+M7': 'MM7'}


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


def load_dcml(path, measures, tpqn, barmap):
    """DCML の和音のラベルを PEDB の楽譜の位置(tick)に置いたリスト"""
    by_num = {str(m['number']): m for m in measures}
    full = {str(m['number']): m['beats'] * tpqn * 4 // m['beat_type'] for m in measures}
    out, phrases = [], set()
    for r in csv.DictReader(open(path, encoding='utf-8'), delimiter='\t'):
        mn = int(r['mn'])
        bars = [b for b in by_num if (barmap(int(b)) if barmap and b.isdigit() else int(b) if b.lstrip('-').isdigit() else None) == mn]
        offs = [(by_num[b], Fraction(r['mn_onset']) * 4 * tpqn - max(0, full[b] - by_num[b]['length'])) for b in bars]
        if '{' in (r.get('phraseend') or ''):   # 句の頭({ と }{)
            phrases |= {m['start'] + int(off) for m, off in offs if off >= 0}
        if not r.get('chord') or r['chord'] == '@none' or not r.get('root'):
            continue
        g = r['globalkey']
        gk = (harmony.KEY_NAMES[g[0].upper() + g[1:]], g[0].islower())
        lk = rel_key(r['localkey'], *gk)
        for m, off in offs:
            b = str(m['number'])
            if off < 0:
                continue
            root = (lk[0] + 7 * int(r['root'])) % 12
            bass = (lk[0] + 7 * int(float(r['bass_note']))) % 12 if r.get('bass_note') not in (None, '') else None
            ct = r['chord_type']
            if r['numeral'] == 'V' and r.get('changes') == '64' and not r.get('relativeroot'):
                root, ct = lk[0], ('m' if lk[1] else 'M')   # 終止の 6-4 は I64 として
            out.append(dict(start=m['start'] + int(off), key=lk, root=root, qual=QUAL.get(ct, ct), type=TYPE.get(ct, ct),
                            bass=bass, cadence=r.get('cadence') or '', label=r['chord'], bar=b))
    out.sort(key=lambda x: x['start'])
    return out, sorted(phrases)


def match_points(pred, gold, tol):
    """位置の一対一の対応(差の小さい組から貪欲に)。tol: 位置ごとの許容(tick)の関数。戻り値: [(予測の番号, 正解の番号)]"""
    pairs = sorted((abs(p - g), i, j) for i, p in enumerate(pred) for j, g in enumerate(gold) if abs(p - g) <= tol(g))
    ui, uj, out = set(), set(), []
    for _, i, j in pairs:
        if i not in ui and j not in uj:
            ui.add(i)
            uj.add(j)
            out.append((i, j))
    return out


def evaluate(name, xml, dcml_path, barmap, verbose=False, p=harmony.P):
    tpqn, notes, _, measures = musicxml.read(xml)
    h = harmony.analyze_score(tpqn, list(notes.values()), measures, p)
    ref, gold_ph = load_dcml(dcml_path, measures, tpqn, barmap)
    starts = np.array([r['start'] for r in ref])
    end = measures[-1]['start'] + measures[-1]['length']
    step = tpqn // 2
    cnt = dict(n=0, key=0, root=0, roman=0, full=0, bass=0)
    confusion = {}
    for t in range(ref[0]['start'], end, step):
        r = ref[int(np.searchsorted(starts, t, 'right')) - 1]
        s = h.at(t / tpqn)
        cnt['n'] += 1
        if s['chord'] is None:
            continue
        root, q = s['chord']
        qual = QUAL[q] if q in QUAL else q[0]
        kk = s['key'] == r['key']
        cnt['key'] += kk
        cnt['root'] += root == r['root']
        rom = kk and root == r['root'] and qual == r['qual']
        cnt['roman'] += rom
        cnt['full'] += rom and q == r['type'] and s['bass'] == r['bass']
        cnt['bass'] += s['bass'] == r['bass']
        if not kk:
            a = 'mode' if s['key'][0] == r['key'][0] else 'relative' if (s['key'][0] - r['key'][0]) % 12 in (3, 9) and s['key'][1] != r['key'][1] \
                else 'fifth' if (s['key'][0] - r['key'][0]) % 12 in (5, 7) and s['key'][1] == r['key'][1] else 'other'
            confusion[a] = confusion.get(a, 0) + 1
    # 終止
    tol = 1.5 * tpqn
    gold = [(r['start'], r['cadence']) for r in ref if r['cadence'] in ('PAC', 'IAC', 'HC', 'DC', 'EC', 'PC')]
    pred = [(round(t * tpqn), k) for t, k in h.cadences()]
    used, hits, same = set(), 0, 0
    pairs = []
    for t, k in pred:
        best = min((abs(t - g[0]), i) for i, g in enumerate(gold) if i not in used) if len(used) < len(gold) else None
        if best and best[0] <= tol:
            used.add(best[1])
            hits += 1
            same += gold[best[1]][1] == k
            pairs.append((t, k, gold[best[1]][1]))
        else:
            pairs.append((t, k, None))
    # 句の頭: 曲の最初の音から 1 拍以内と、最後の音の始まりより後は数えない。許容は 1 拍(付点四分・二分の拍子はその長さ)と 1 小節
    onsets = sorted(n['stime'] for n in notes.values() if n['kind'] == 'chord')
    mst = np.array([m['start'] for m in measures])

    def meas(t):
        return measures[max(0, int(np.searchsorted(mst, t, 'right')) - 1)]

    def beat(t):
        m = meas(t)
        return tpqn * 3 // 2 if m['beat_type'] >= 8 and m['beats'] % 3 == 0 else tpqn * 4 // m['beat_type']

    def inside(t):
        return t - onsets[0] > beat(onsets[0]) and t <= onsets[-1]
    gph = [t for t in gold_ph if inside(t)]
    pph = [round(t * tpqn) for t in h.phrase_starts() if inside(round(t * tpqn))]
    ph_hit = match_points(pph, gph, beat)
    ph_bar = match_points(pph, gph, lambda g: meas(g)['beats'] * tpqn * 4 // meas(g)['beat_type'])
    if verbose:
        def where(t):
            m = meas(t)
            return f"{m['number']}:{(t - m['start']) / tpqn + 1:g}"
        print('  予測した終止:', ', '.join(f'{where(t)} {k}' + (f'(正解 {g})' if g else '(誤り)') for t, k, g in pairs))
        print('  見落とした終止:', ', '.join(f'{where(g[0])} {g[1]}' for i, g in enumerate(gold) if i not in used))
        hit_p, hit_g = {i for i, _ in ph_hit}, {j for _, j in ph_hit}
        print('  予測した句の頭:', ', '.join(where(t) + ('' if i in hit_p else '(誤り)') for i, t in enumerate(pph)))
        print('  見落とした句の頭:', ', '.join(where(t) for j, t in enumerate(gph) if j not in hit_g))
    return cnt, confusion, dict(gold=len(gold), pred=len(pred), hits=hits, same=same,
                                gold_by=_count(k for _, k in gold), hit_by=_count(gold[i][1] for i in used),
                                ph_gold=len(gph), ph_pred=len(pph), ph_hits=len(ph_hit), ph_bar=len(ph_bar))


def _count(xs):
    d = {}
    for x in xs:
        d[x] = d.get(x, 0) + 1
    return d


def report(title, rows):
    n = sum(c['n'] for c, _, _ in rows)
    s = {k: sum(c[k] for c, _, _ in rows) for k in ('key', 'root', 'roman', 'full', 'bass')}
    cad = {k: sum(x[k] for _, _, x in rows) for k in ('gold', 'pred', 'hits', 'same')}
    conf = {}
    for _, c, _ in rows:
        for k, v in c.items():
            conf[k] = conf.get(k, 0) + v
    prec = cad['hits'] / cad['pred'] if cad['pred'] else float('nan')
    rec = cad['hits'] / cad['gold'] if cad['gold'] else float('nan')
    print(f"{title}: 調 {s['key'] / n:.1%}  根音 {s['root'] / n:.1%}  ローマ数字 {s['roman'] / n:.1%}  完全 {s['full'] / n:.1%}  "
          f"最低音 {s['bass'] / n:.1%}  | 終止 正解 {cad['gold']} 予測 {cad['pred']} 一致 {cad['hits']} "
          f"(適合率 {prec:.0%} 再現率 {rec:.0%}、種類の一致 {cad['same']}/{cad['hits']})")
    ph = {k: sum(x[k] for _, _, x in rows) for k in ('ph_gold', 'ph_pred', 'ph_hits', 'ph_bar')}

    def pr(h):
        return f"適合率 {h / ph['ph_pred'] if ph['ph_pred'] else float('nan'):.0%} 再現率 {h / ph['ph_gold'] if ph['ph_gold'] else float('nan'):.0%}"
    print(f"   句の頭: 正解 {ph['ph_gold']} 予測 {ph['ph_pred']} 一致(1 拍以内) {ph['ph_hits']}({pr(ph['ph_hits'])})"
          f"  1 小節以内 {ph['ph_bar']}({pr(ph['ph_bar'])})")
    if conf:
        tot = sum(conf.values())
        print('   調の誤りの内訳: ' + ', '.join(f'{k} {v / tot:.0%}' for k, v in sorted(conf.items(), key=lambda x: -x[1])))


ap = argparse.ArgumentParser()
ap.add_argument('--dcml', required=True, help='DCML のリポジトリを置いたフォルダ')
ap.add_argument('--data', help='PEDBのフォルダ(既定: 環境変数 PEDB_DIR か リポジトリ直下の data)')
ap.add_argument('--verbose', nargs='*', default=[], help='終止の一つ一つを出す曲')
ap.add_argument('--only', nargs='*', help='この曲だけ(調整のときは DEV だけを見る)')
ap.add_argument('--phrase-cadence', action='store_true', help='終止を句の境界を使って選ぶ(T32 の試み。既定は T31 の決め方)')
a = ap.parse_args()
params = dict(harmony.P, cad_phrase=a.phrase_cadence)
root = pedb.data_dir(a.data)
res = {}
for name, (xml, repo, f, barmap) in PIECES.items():
    if a.only and name not in a.only:
        continue
    path = glob.glob(os.path.join(a.dcml, repo, 'harmonies', f + '*.tsv'))
    if not path:
        print(name, ': DCML の注釈がありません')
        continue
    res[name] = evaluate(name, os.path.join(root, xml), path[0], barmap, name in a.verbose, params)
    report(f'{name:13s}' + (' (DEV)' if name in DEV else ''), [res[name]])
print()
if any(k in DEV for k in res):
    report('DEV  合計', [v for k, v in res.items() if k in DEV])
if any(k not in DEV for k in res):
    report('TEST 合計', [v for k, v in res.items() if k not in DEV])
gb, hb = {}, {}
for k, v in res.items():
    if k not in DEV:
        for t, c in v[2]['gold_by'].items():
            gb[t] = gb.get(t, 0) + c
        for t, c in v[2]['hit_by'].items():
            hb[t] = hb.get(t, 0) + c
if gb:
    print('TEST の終止の種類ごとの再現率: ' + ', '.join(f'{t} {hb.get(t, 0)}/{c}' for t, c in sorted(gb.items())))
