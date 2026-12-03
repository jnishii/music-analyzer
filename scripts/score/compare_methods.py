#!/usr/bin/env python3
"""和声・調・終止・句の推定の手法を、同じ注釈(DCML)・同じ基準で並べて評価する(T34)

使い方: python3 scripts/score/compare_methods.py [--methods auto auto-phrase-cadence ...] [--dir output/score_analysis/methods]
                                               [--dcml expert/dcml] [--data PEDBのフォルダ] [--only 曲名 ...] [--tsv 結果.tsv]
  手法ごとの結果は <dir>/<手法>/<楽譜名>.harmony.tsv(T31 の TSV の形。scripts/score/method_tsv.py で書き出す)。
  --methods を省略すると <dir> の下のすべての手法。結果のない曲は「-」
  --dcml の下に mozart_piano_sonatas/ beethoven_piano_sonatas/ chopin_mazurkas/ の harmonies/*.harmonies.tsv を置く
  (https://github.com/DCMLab の各リポジトリ。CC BY-NC-SA 4.0。リポジトリには入れない。既定は <リポジトリ>/expert/dcml)

比べ方(eval_harmony.py と同じ。楽譜の八分音符の格子の各点で両方のラベルを比べ、時間の割合で数える)
  調:         主音と長短が一致
  根音:       和音の根音の音高クラス(調は問わない)
  ローマ数字: 調と根音と三和音の型(長・短・減・増)が一致(七の音と転回形は問わない)。DCML の V(64) は I64 として比べる
  終止:       DCML の cadence(PAC IAC HC DC EC PC)と位置の差が 1.5 拍以内なら一致。適合率・再現率・種類の一致
  句の頭:     DCML の phraseend の { と }{ と、一対一の対応で 1 拍以内なら一致(句の推定のない手法は「-」)
  eval_harmony.py との違い: 根音と和音の型を TSV のローマ数字と調から求める(手法の内部の和音を使わない。外部の手法と同じ条件にするため)。
  そのため「完全」(七の和音の種類と最低音)は出さない
DEV / TEST の分け方は eval_harmony.py と同じ。手法の調整には DEV だけを使い、TEST を見て調整しないこと。
注意: 外部の学習済みの手法は、DCML の注釈(モーツァルトのソナタ、ベートーヴェンのソナタの第 1 楽章 = BPS など)で学習していることがある。
  TEST の曲がその学習データに入っていれば、その手法の数字は高く出る(docs/score_analysis_methods.md)
"""
import argparse
import csv
import glob
import os
import sys
from fractions import Fraction

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'src'))
from music_io import files, musicxml, pedb  # noqa: E402
from score_analysis import harmony  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..')
DEFAULT_DIR = os.path.join(harmony.DEFAULT_DIR, 'methods')
DEFAULT_DCML = os.path.join(ROOT, 'expert', 'dcml')


# ---------------------------------------------------------------- DCML の注釈の読み込み
# eval_harmony.py から写したもの。T35 で score_analysis/expert.py に移るので、そのときは expert.py の関数に置き換える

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
    """DCML の和音のラベルを PEDB の楽譜の位置(tick)に置いたリストと、句の頭の位置"""
    by_num = {str(m['number']): m for m in measures}
    full = {str(m['number']): m['beats'] * tpqn * 4 // m['beat_type'] for m in measures}
    out, phrases = [], set()
    for r in csv.DictReader(open(path, encoding='utf-8'), delimiter='\t'):
        mn = int(r['mn'])
        bars = [b for b in by_num if (barmap(int(b)) if barmap and b.isdigit() else int(b) if b.lstrip('-').isdigit() else None) == mn]
        offs = [(by_num[b], Fraction(r['mn_onset']) * 4 * tpqn - max(0, full[b] - by_num[b]['length'])) for b in bars]
        if '{' in (r.get('phraseend') or ''):
            phrases |= {m['start'] + int(off) for m, off in offs if off >= 0}
        if not r.get('chord') or r['chord'] == '@none' or not r.get('root'):
            continue
        g = r['globalkey']
        gk = (harmony.KEY_NAMES[g[0].upper() + g[1:]], g[0].islower())
        lk = rel_key(r['localkey'], *gk)
        for m, off in offs:
            if off < 0:
                continue
            root = (lk[0] + 7 * int(r['root'])) % 12
            ct = r['chord_type']
            if r['numeral'] == 'V' and r.get('changes') == '64' and not r.get('relativeroot'):
                root, ct = lk[0], ('m' if lk[1] else 'M')   # 終止の 6-4 は I64 として
            out.append(dict(start=m['start'] + int(off), key=lk, root=root, qual=QUAL.get(ct, ct),
                            cadence=r.get('cadence') or '', label=r['chord'], bar=str(m['number'])))
    out.sort(key=lambda x: x['start'])
    return out, sorted(phrases)


# ---------------------------------------------------------------- TSV のローマ数字 -> 根音と三和音の型

NUMERALS = ('VII', 'VI', 'IV', 'V', 'III', 'II', 'I')
BASE = {'I': 0, 'II': 2, 'III': 4, 'IV': 5, 'V': 7, 'VI': 9, 'VII': 11}


def _degree(s, tonic, minor):
    """'bVI', 'vii', '#iv' などの頭の部分 -> (根音の音高クラス, 三和音の型, 残りの文字列)。読めなければ None。
    音度は harmony.roman_numeral と同じ(短調は自然短音階から。ただし小文字の vii は導音)。
    roman_numeral の書き方では、短調の vii(小文字)と VII(大文字)は和音の型によって導音の上か下の主音の上かが決まらないことがある
    (減三和音の bVII を viio、長七の和音の導音を VIIM7 と書く)。ここでは小文字の vii を導音、大文字の VII を下主音とする"""
    acc = 0
    while s and s[0] in 'b#':
        acc += -1 if s[0] == 'b' else 1
        s = s[1:]
    name = next((n for n in NUMERALS if s.upper().startswith(n)), None)
    if name is None:
        return None
    word, rest = s[:len(name)], s[len(name):]
    if not (word.isupper() or word.islower()) or (rest and rest[0] not in 'o°ø%+M0123456789'):
        return None   # It6 Ger65 Cad64 など(根音が決まらない)
    base = BASE[name]
    if minor and name in ('III', 'VI', 'VII'):   # 短調は自然短音階の音度から(#VI = 長6度上。harmony.CHROMATIC_MINOR)
        base -= 1
        if name == 'VII' and word.islower() and acc == 0:
            base += 1   # 短調の vii(導音の和音)
    if rest[:1] in ('o', '°'):
        qual = 'o'
    elif rest[:1] in ('ø', '%'):
        qual = 'o'
    elif rest[:1] == '+':
        qual = '+'
    else:
        qual = 'm' if word.islower() else 'M'
    return (tonic + base + acc) % 12, qual, rest


def parse_roman(roman, key):
    """ローマ数字と調 -> (根音の音高クラス, 三和音の型 M/m/o/+)。和音なし(N)・読めないものは None。
    副次(V7/V, viio7/ii, V/V/V)は、/ の後の音度を主音(小文字なら短調)とする調で読む"""
    s = (roman or '').strip()
    if not s or s == 'N' or key is None:
        return None
    parts = s.split('/')
    tonic, minor = key
    for p in reversed(parts[1:]):
        d = _degree(p, tonic, minor)
        if d is None:
            return None
        tonic, minor = d[0], d[1] in ('m', 'o')
    d = _degree(parts[0], tonic, minor)
    return None if d is None else d[:2]


# ---------------------------------------------------------------- 評価

def match_points(pred, gold, tol):
    """位置の一対一の対応(差の小さい組から貪欲に)。tol: 位置ごとの許容(tick)の関数"""
    pairs = sorted((abs(p - g), i, j) for i, p in enumerate(pred) for j, g in enumerate(gold) if abs(p - g) <= tol(g))
    ui, uj, out = set(), set(), []
    for _, i, j in pairs:
        if i not in ui and j not in uj:
            ui.add(i)
            uj.add(j)
            out.append((i, j))
    return out


def evaluate(h, tpqn, notes, measures, ref, gold_ph):
    """Harmony(手法の結果)を DCML の注釈と比べた数。ref, gold_ph: load_dcml の戻り値"""
    starts = np.array([r['start'] for r in ref])
    end = measures[-1]['start'] + measures[-1]['length']
    cnt = dict(n=0, key=0, root=0, roman=0)
    parsed = {}
    for t in range(ref[0]['start'], end, tpqn // 2):
        r = ref[int(np.searchsorted(starts, t, 'right')) - 1]
        s = h.at(t / tpqn)
        cnt['n'] += 1
        if s is None:
            continue
        kk = s['key'] == r['key']
        cnt['key'] += kk
        if (s['roman'], s['key']) not in parsed:
            parsed[s['roman'], s['key']] = parse_roman(s['roman'], s['key'])
        rq = parsed[s['roman'], s['key']]
        if rq is None:
            continue
        cnt['root'] += rq[0] == r['root']
        cnt['roman'] += kk and rq[0] == r['root'] and rq[1] == r['qual']
    # 終止(eval_harmony.py と同じ数え方: 予測の順に、残っている正解のうち最も近いものと 1.5 拍以内なら一致)
    tol = 1.5 * tpqn
    gold = [(r['start'], r['cadence']) for r in ref if r['cadence'] in ('PAC', 'IAC', 'HC', 'DC', 'EC', 'PC')]
    pred = [(round(t * tpqn), k) for t, k in h.cadences()]
    used, hits, same = set(), 0, 0
    for t, k in pred:
        best = min((abs(t - g[0]), i) for i, g in enumerate(gold) if i not in used) if len(used) < len(gold) else None
        if best and best[0] <= tol:
            used.add(best[1])
            hits += 1
            same += gold[best[1]][1] == k
    cad = dict(gold=len(gold), pred=len(pred), hits=hits, same=same)
    # 句の頭(曲の最初の音から 1 拍以内と、最後の音の始まりより後は数えない)
    ph = None
    if h.phrase_starts() is not None:
        onsets = sorted(n['stime'] for n in notes if n['kind'] == 'chord')
        mst = np.array([m['start'] for m in measures])

        def beat(t):
            m = measures[max(0, int(np.searchsorted(mst, t, 'right')) - 1)]
            return tpqn * 3 // 2 if m['beat_type'] >= 8 and m['beats'] % 3 == 0 else tpqn * 4 // m['beat_type']

        def inside(t):
            return t - onsets[0] > beat(onsets[0]) and t <= onsets[-1]
        gph = [t for t in gold_ph if inside(t)]
        pph = [round(t * tpqn) for t in h.phrase_starts() if inside(round(t * tpqn))]
        ph = dict(gold=len(gph), pred=len(pph), hits=len(match_points(pph, gph, beat)))
    return dict(cnt=cnt, cad=cad, ph=ph)


def evaluate_file(path, xml, dcml_path, barmap):
    """手法の TSV と DCML の注釈を比べる"""
    tpqn, notes, _, measures = musicxml.read(xml)
    h = harmony.read(path, tpqn, measures)
    ref, gold_ph = load_dcml(dcml_path, measures, tpqn, barmap)
    return evaluate(h, tpqn, list(notes.values()), measures, ref, gold_ph)


def total(results):
    """曲ごとの結果を合計する(調などは時間で重み付け、終止・句は数を足す)"""
    if not results:
        return None
    cnt = {k: sum(r['cnt'][k] for r in results) for k in results[0]['cnt']}
    cad = {k: sum(r['cad'][k] for r in results) for k in results[0]['cad']}
    phs = [r['ph'] for r in results if r['ph'] is not None]
    ph = {k: sum(p[k] for p in phs) for k in ('gold', 'pred', 'hits')} if len(phs) == len(results) else None
    return dict(cnt=cnt, cad=cad, ph=ph)


def _pct(a, b):
    return f'{a / b:.1%}' if b else '-'


def row(method, piece, r):
    """表の 1 行(文字列のリスト)"""
    if r is None:
        return [method, piece] + ['-'] * 7
    c, k, p = r['cnt'], r['cad'], r['ph']
    return [method, piece, _pct(c['key'], c['n']), _pct(c['root'], c['n']), _pct(c['roman'], c['n']),
            f"{k['gold']}/{k['pred']}/{k['hits']}", f"{_pct(k['hits'], k['pred'])} / {_pct(k['hits'], k['gold'])}",
            f"{k['same']}/{k['hits']}",
            '-' if p is None else f"{p['gold']}/{p['pred']}/{p['hits']}  {_pct(p['hits'], p['pred'])} / {_pct(p['hits'], p['gold'])}"]


HEAD = ['手法', '曲', '調', '根音', 'ローマ数字', '終止 正解/予測/一致', '終止 適合率 / 再現率', '終止の種類', '句の頭 正解/予測/一致 適合率 / 再現率']


def print_table(rows):
    w = [max(len(str(r[i])) for r in [HEAD] + rows) for i in range(len(HEAD))]
    for r in [HEAD] + rows:
        print('  '.join(str(x).ljust(w[i]) for i, x in enumerate(r)))


def main(argv=None):
    ap = argparse.ArgumentParser(description='和声・調・終止・句の推定の手法を、DCML の注釈で並べて評価する')
    ap.add_argument('--methods', nargs='*', help='比べる手法(<dir> の下のフォルダの名前。省略するとすべて)')
    ap.add_argument('--dir', default=DEFAULT_DIR, help='手法ごとの TSV の置き場所(既定: output/score_analysis/methods)')
    ap.add_argument('--dcml', default=DEFAULT_DCML, help='DCML のリポジトリを置いたフォルダ(既定: <リポジトリ>/expert/dcml)')
    ap.add_argument('--data', help='PEDBのフォルダ(既定: 環境変数 PEDB_DIR か リポジトリ直下の data)')
    ap.add_argument('--only', nargs='*', help='この曲だけ(手法を調整するときは DEV だけを見る)')
    ap.add_argument('--tsv', help='曲ごと・手法ごとの表を TSV にも書く(すでにあるファイルには書かない)')
    a = ap.parse_args(argv)
    methods = a.methods
    if not methods and os.path.isdir(a.dir):
        methods = sorted(d for d in os.listdir(a.dir) if os.path.isdir(os.path.join(a.dir, d)))
    if not methods:
        print(f'手法の結果がありません: {a.dir}(scripts/score/method_tsv.py で書き出す)')
        return 1
    root = pedb.data_dir(a.data)
    rows, res = [], {}
    for name, (xml, repo, f, barmap) in PIECES.items():
        if a.only and name not in a.only:
            continue
        dcml = glob.glob(os.path.join(a.dcml, repo, 'harmonies', f + '*.tsv'))
        if not dcml:
            print(f'{name}: DCML の注釈がありません')
            continue
        xml_path = os.path.join(root, xml)
        if not os.path.exists(xml_path):
            print(f'{name}: 楽譜がありません: {xml_path}')
            continue
        for m in methods:
            path = harmony.default_path(xml_path, os.path.join(a.dir, m))
            r = evaluate_file(path, xml_path, dcml[0], barmap) if os.path.exists(path) else None
            res[m, name] = r
            rows.append(row(m, name + (' (DEV)' if name in DEV else ''), r))
    for part, names in (('DEV 合計', [n for n in PIECES if n in DEV]), ('TEST 合計', [n for n in PIECES if n not in DEV])):
        for m in methods:
            rs = [res.get((m, n)) for n in names if (m, n) in res]
            if rs and all(r is not None for r in rs):
                rows.append(row(m, part, total(rs)))
            elif rs:
                rows.append(row(m, part + '(結果のない曲がある)', None))
    print_table(rows)
    if a.tsv:
        try:   # すでにあるファイルは上書きしない(music_io/files.py の約束)
            files.write_text(a.tsv, '\n'.join('\t'.join(r) for r in [HEAD] + rows) + '\n')
        except files.FileExists as e:
            print(f'{e.message}(別の名前を指定してください。空いている名前: {e.suggestion})')
            return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
