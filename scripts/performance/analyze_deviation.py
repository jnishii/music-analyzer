#!/usr/bin/env python3
"""目的 3 の最初の分析: 楽譜のどこで(終止・和声・和音の中の位置)タイミングとベロシティのずれが起きるか

使い方: python3 scripts/performance/analyze_deviation.py [--tables output/note_tables] [--data PEDBのフォルダ]
                                                         [--dcml DCMLのフォルダ] [--out output/deviation_analysis] [--boot 2000]
  --tables  make_note_tables.py(人手の match から作る表)の出力。all_notes.csv を読む
  --dcml    DCML の注釈(mozart_piano_sonatas/ beethoven_piano_sonatas/ chopin_mazurkas/ の harmonies/*.tsv)。
            あれば、注釈の終止で終止の分析をやり直し、自動の終止と比べる(eval_harmony.py と同じ曲の対応)
出力: <out>/report.md(全部の表)、<out>/perf_metrics.csv(演奏ごとの指標)、<out>/*.png(図)。図と出力はコミットしない
依存: numpy, pandas, matplotlib

統計の考え方(入れ子): 音・出来事 -> 演奏ごとに平均(または演奏ごとの回帰の係数) -> 曲ごとに演奏の平均 -> 曲の平均。
信頼区間は曲を単位にしたブートストラップ(曲を復元抽出、パーセンタイル法の 95%)。同じ曲の演奏は独立とみなさない。
p 値は出さない。効果の大きさ・信頼区間・同じ向きの曲の割合で読む。

事前に決めた仮説(結果を見る前に書いた。これ以外の比較はすべて探索として扱う)
  H1 曲の途中の終止に近づくとテンポが落ちる: 終止の到着とその前 2 拍の局所テンポは、終止から遠い所より遅い。
     到着の出来事は遅れて来る(event_dev_ms > 0、直前の間隔が伸びる)
  H2 終止の種類: 完全終止(PAC)の前の落ちは、ほかの種類(IAC, HC, DC)より大きい
  H3 旋律の強調: 和音(同時に始まる 2 音以上)の最高音は、ほかの音より強く(velocity_z)、早く弾かれる(chord_async_ms < 0)
  H4 句の終わりの弱さ: 曲の途中の終止の到着の旋律の音(melody = 1)は、終止から遠い所より弱い
  H5 和声の機能: 音域・和音の中の位置・譜表・小節の頭を揃えると、属和音(D)の上の音は主和音(T)の上の音より強い
"""
import argparse
import csv
import glob
import os
import re
import sys
from fractions import Fraction

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'src'))
from music_io import musicxml, pedb  # noqa: E402

COMPOSERS = {'bac': 'バッハ', 'bet': 'ベートーヴェン', 'chp': 'ショパン', 'moz': 'モーツァルト'}
# 終止のまわりの区分(四分音符)。前は次の終止まで、後は前の終止から。両方に当たるときは近い方(同じなら前)
BINS = [('前8', 'pre', 4, 8), ('前4', 'pre', 2, 4), ('前2', 'pre', 1, 2), ('前1', 'pre', 0, 1), ('到着', 'arr', 0, 0),
        ('後1', 'post', 0, 1), ('後2', 'post', 1, 2), ('後4', 'post', 2, 4)]
BIN_NAMES = [b[0] for b in BINS]
# DCML の曲(scripts/score/eval_harmony.py の PIECES と同じ対応。小節番号は同じ、K.331 は繰り返しを展開した楽譜)
DCML = {'bet-snt008-1': ('beethoven_piano_sonatas', '08-1'), 'bet-snt008-2': ('beethoven_piano_sonatas', '08-2'),
        'bet-snt008-3': ('beethoven_piano_sonatas', '08-3'), 'moz-snt331-1': ('mozart_piano_sonatas', 'K331-1'),
        'chp-mzr013': ('chopin_mazurkas', 'BI77-4op17-4'), 'chp-mzr019': ('chopin_mazurkas', 'BI105-2op30-2')}
DCML_CAD = ('PAC', 'IAC', 'HC', 'DC', 'EC', 'PC')


def k331_unfold(bar):
    """K.331 第1楽章の主題(PEDB は繰り返しを展開して 36 小節): PEDB の小節 -> DCML の小節(eval_harmony.py と同じ)"""
    return bar if bar <= 8 else bar - 8 if bar <= 26 else bar - 18


# ---------- 統計 ----------

def boot(piece_vals, B, seed=0):
    """曲ごとの値の平均と、曲を単位にしたブートストラップの 95% 区間。(平均, 下, 上, 曲の数, 正の曲の割合, 曲の中央値)"""
    v = np.asarray([x for x in piece_vals if np.isfinite(x)], float)
    if len(v) == 0:
        return (np.nan,) * 3 + (0, np.nan, np.nan)
    rng = np.random.default_rng(seed)
    m = v[rng.integers(0, len(v), (B, len(v)))].mean(1)
    return v.mean(), np.percentile(m, 2.5), np.percentile(m, 97.5), len(v), (v > 0).mean(), np.median(v)


def by_piece(perf_vals, piece_of):
    """演奏ごとの値(Series)-> 曲ごとの平均(Series)"""
    s = perf_vals.dropna()
    return s.groupby(s.index.map(piece_of)).mean()


def fmt_ci(r, unit='', nd=1):
    m, lo, hi, n = r[:4]
    if n == 0:
        return '-'
    return f'{m:+.{nd}f}{unit} [{lo:+.{nd}f}, {hi:+.{nd}f}]'


def icc(perf_vals, piece_of):
    """曲の間の分散の割合(一元配置の ICC(1))。演奏が 2 つ以上ある曲だけ。演奏の数は曲ごとに違うので、その平均で近似"""
    s = perf_vals.dropna()
    g = s.groupby(s.index.map(piece_of))
    g = [x.values for _, x in g if len(x) >= 2]
    if len(g) < 3:
        return np.nan, len(g)
    k = np.mean([len(x) for x in g])
    allv = np.concatenate(g)
    msb = sum(len(x) * (x.mean() - allv.mean()) ** 2 for x in g) / (len(g) - 1)
    msw = sum(((x - x.mean()) ** 2).sum() for x in g) / (len(allv) - len(g))
    return (msb - msw) / (msb + (k - 1) * msw), len(g)


# ---------- 表の読み込みと、出来事(拍位置)の表 ----------

def parse_name(perf):
    p = perf.split('-')
    return '-'.join(p[:-2]), p[-2], p[-1]


def load(tables, root):
    d = pd.read_csv(os.path.join(tables, 'all_notes.csv'), dtype={'cadence': str, 'next_cadence': str, 'ornament': str})
    for c in ('cadence', 'next_cadence', 'ornament', 'roman', 'key', 'function'):
        d[c] = d[c].fillna('')
    d['piece'] = d.performance.map(lambda p: parse_name(p)[0])
    # 小節の中の位置(小節の頭か)。小節の開始は楽譜(MusicXML)から
    starts, bad = {}, 0
    for perf in d.performance.unique():
        tpqn, _, _, ms = musicxml.read(pedb.perf_files(root, perf)['xml'])
        starts[perf] = ({str(m['number']): m['start'] / tpqn for m in ms}, tpqn, ms)
    inbar = np.full(len(d), np.nan)
    for i, (perf, bar, beat) in enumerate(zip(d.performance, d.bar, d.beat)):
        s = starts[perf][0].get(str(bar))
        if s is not None:
            inbar[i] = beat - s
    d['in_bar'] = inbar
    bad = int(((d.in_bar < -1e-6) | d.in_bar.isna()).sum())
    d['downbeat'] = (d.in_bar.abs() < 1e-6).astype(int)
    return d, starts, bad


def harmonic_change(d):
    """拍位置ごとに、和音(調とローマ数字。転回形・七の数字は除く)が前の拍位置から変わったか"""
    out = {}
    for perf, g in d.groupby('performance'):
        h = g.drop_duplicates('beat').sort_values('beat')
        lab = (h.key + ':' + h.roman.map(lambda r: re.sub(r'\d', '', r))).values
        ch = np.r_[1, (lab[1:] != lab[:-1]).astype(int)]
        out.update({(perf, b): c for b, c in zip(h.beat.values, ch)})
    return np.array([out[(p, b)] for p, b in zip(d.performance, d.beat)])


def events(d):
    """拍位置ごとの出来事の表(テンポ・event_dev は出来事ごとに 1 つ)。ioi_stretch = 直前の出来事からの間隔の、
    演奏の中央のテンポに対する伸び(100 × 対数。+10 ≒ 10% 長い)。tempo_rel = 局所テンポの、演奏の中央値に対する比(100 × 対数)"""
    e = d[d.event_dev_ms.notna()].copy()
    e['ev_time'] = e.onset - e.chord_async_ms / 1000
    mel = d[(d.status == 'ok') & (d.melody == 1)].groupby(['performance', 'beat']).velocity_z.mean().rename('mel_vz')
    g = e.groupby(['performance', 'beat'])
    ev = g.agg(piece=('piece', 'first'), bar=('bar', 'first'), ev_time=('ev_time', 'median'),
               local_tempo_bpm=('local_tempo_bpm', 'first'), event_dev_ms=('event_dev_ms', 'first'),
               function=('function', 'first'), hchange=('hchange', 'first'), downbeat=('downbeat', 'first'),
               fermata=('ornament', lambda s: int(any('Fer' in x for x in s))), ev_vz=('velocity_z', 'mean'))
    ev = ev.join(mel).reset_index()
    parts = []
    for perf, x in ev.groupby('performance'):
        x = x.sort_values('beat').copy()
        lt = np.log(x.local_tempo_bpm.values)
        med = np.median(lt)
        x['tempo_rel'] = 100 * (lt - med)
        spb = 60 / np.exp(med)
        ioi = np.r_[np.nan, np.diff(x.ev_time.values)]
        db = np.r_[np.nan, np.diff(x.beat.values)]
        with np.errstate(invalid='ignore', divide='ignore'):
            x['ioi_stretch'] = 100 * np.log(ioi / (db * spb))
        # 手前の基準を引いた版(_loc): 8〜16 拍前の出来事の平均との差。曲の中の部分ごとのテンポの違い
        # (序奏と主部など)を終止の効果と取り違えないため
        b = x.beat.values
        for m in ('tempo_rel', 'ioi_stretch'):
            v = x[m].values
            ref = np.full(len(b), np.nan)
            for i, t in enumerate(b):
                w = v[(b >= t - 16) & (b <= t - 8)]
                w = w[np.isfinite(w)]
                if len(w):
                    ref[i] = w.mean()
            x[m + '_loc'] = v - ref
        x['last'] = 0
        x.iloc[-1, x.columns.get_loc('last')] = 1
        parts.append(x)
    return pd.concat(parts, ignore_index=True)


# ---------- 終止の位置 ----------

def auto_cadences(d):
    """自動分析(表の列)の終止: 演奏 -> [(位置(四分音符), 種類)]"""
    out = {}
    for perf, g in d.groupby('performance'):
        x = g[g.beats_to_cadence.notna()]
        c = sorted({(round(b + t, 6), k) for b, t, k in zip(x.beat, x.beats_to_cadence, x.next_cadence)})
        out[perf] = c
    return out


def dcml_cadences(dcml_dir, root, perfs):
    """DCML の注釈の終止: 演奏 -> [(位置, 種類)]。注釈のある曲の演奏だけ"""
    out = {}
    for perf in perfs:
        piece = parse_name(perf)[0]
        if piece not in DCML:
            continue
        repo, name = DCML[piece]
        path = glob.glob(os.path.join(dcml_dir, repo, 'harmonies', name + '*.tsv'))
        if not path:
            continue
        tpqn, _, _, measures = musicxml.read(pedb.perf_files(root, perf)['xml'])
        barmap = k331_unfold if piece == 'moz-snt331-1' else (lambda b: b)
        full = {str(m['number']): m['beats'] * tpqn * 4 // m['beat_type'] for m in measures}
        cads = set()
        for r in csv.DictReader(open(path[0], encoding='utf-8'), delimiter='\t'):
            if r.get('cadence') not in DCML_CAD:
                continue
            mn = int(r['mn'])
            for m in measures:
                b = str(m['number'])
                if not b.lstrip('-').isdigit() or barmap(int(b)) != mn:
                    continue
                off = Fraction(r['mn_onset']) * 4 * tpqn - max(0, full[b] - m['length'])   # 弱起の小節は終わりにそろえる
                if off >= 0:
                    cads.add((round(float((m['start'] + off) / tpqn), 6), r['cadence']))
        out[perf] = sorted(cads)
    return out


def assign_bins(ev, cads):
    """出来事に終止のまわりの区分(bin)・終止の種類(ctype)・曲末の終止か(final)を付ける。
    曲末の終止 = 最後の終止で、最後の出来事の 4 拍以内にあるもの(曲末のリタルダンドは別に扱う)"""
    parts = []
    for perf, x in ev.groupby('performance'):
        x = x.copy()
        c = cads.get(perf)
        if c is None:
            continue
        pos = np.array([p for p, _ in c])
        kinds = [k for _, k in c]
        last_beat = x.beat.max()
        final_pos = pos[-1] if len(pos) and pos[-1] >= last_beat - 4 - 1e-6 else None
        b_, t_, f_, dn_ = [], [], [], []
        for beat in x.beat.values:
            i = int(np.searchsorted(pos, beat - 1e-6))       # 次の終止(その位置を含む)
            nxt = pos[i] - beat if i < len(pos) else np.inf
            j = int(np.searchsorted(pos, beat - 1e-6)) - 1   # 前の終止(その位置を含まない)
            prv = beat - pos[j] if j >= 0 else np.inf
            if abs(nxt) < 1e-6:
                lab, k = '到着', i
            else:
                pre_ok, post_ok = nxt <= 8, prv <= 4
                if pre_ok and (not post_ok or nxt <= prv):
                    lab = next(n for n, side, lo, hi in BINS if side == 'pre' and lo < nxt <= hi)
                    k = i
                elif post_ok:
                    lab = next(n for n, side, lo, hi in BINS if side == 'post' and lo < prv <= hi)
                    k = j
                else:
                    lab, k = '遠い', None
            b_.append(lab)
            t_.append(kinds[k] if k is not None else '')
            f_.append(int(k is not None and final_pos is not None and abs(pos[k] - final_pos) < 1e-6))
            dn_.append(nxt)
        x['bin'], x['ctype'], x['final'], x['to_cad'] = b_, t_, f_, dn_
        parts.append(x)
    return pd.concat(parts, ignore_index=True)


def bin_contrasts(evb, metric, sel=None):
    """演奏ごとに、各区分の平均 − 遠い所の平均。曲の途中の終止だけ(final = 0)。sel: 終止の種類で絞る関数"""
    rows = {}
    for perf, x in evb.groupby('performance'):
        base = x.loc[(x.bin == '遠い'), metric].dropna()
        if len(base) < 3:
            continue
        r = {}
        for n in BIN_NAMES:
            y = x[(x.bin == n) & (x.final == 0)]
            if sel is not None:
                y = y[np.array([bool(sel(t)) for t in y.ctype], bool)]
            y = y[metric].dropna()
            r[n] = y.mean() - base.mean() if len(y) else np.nan
        y = x[(x.bin.isin(['前1', '前2', '到着'])) & (x.final == 0)]
        if sel is not None:
            y = y[np.array([bool(sel(t)) for t in y.ctype], bool)]
        y = y[metric].dropna()
        r['前2+到着'] = y.mean() - base.mean() if len(y) else np.nan
        rows[perf] = r
    return pd.DataFrame(rows).T


# ---------- 回帰(演奏ごと) ----------

def perf_regression(notes, y, xcols):
    """演奏ごとに最小二乗で当てはめた係数の表(演奏 × 係数)"""
    out = {}
    for perf, x in notes.groupby('performance'):
        x = x.dropna(subset=[y] + xcols)
        X = np.column_stack([np.ones(len(x))] + [x[c].values.astype(float) for c in xcols])
        keep = [0] + [i + 1 for i, c in enumerate(xcols) if x[c].nunique() > 1]
        if len(x) < 30 or len(keep) < len(xcols) + 1:
            continue
        b, *_ = np.linalg.lstsq(X[:, keep], x[y].values, rcond=None)
        out[perf] = dict(zip(['const'] + xcols, b))
    return pd.DataFrame(out).T


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--tables', default='output/note_tables')
    ap.add_argument('--data', help='PEDBのフォルダ(既定: 環境変数 PEDB_DIR か リポジトリ直下の data)')
    ap.add_argument('--dcml', help='DCML の注釈を置いたフォルダ(なければ注釈との比較はしない)')
    ap.add_argument('--out', default='output/deviation_analysis')
    ap.add_argument('--boot', type=int, default=2000)
    a = ap.parse_args()
    root = pedb.data_dir(a.data)
    os.makedirs(a.out, exist_ok=True)
    B = a.boot
    lines = []

    def say(s=''):
        print(s)
        lines.append(s)

    d, starts, bad = load(a.tables, root)
    d['hchange'] = harmonic_change(d)
    piece_of = lambda p: parse_name(p)[0]  # noqa: E731
    ev = events(d)
    cads = auto_cadences(d)
    evb = assign_bins(ev, cads)
    perfs = sorted(d.performance.unique())
    say('# 楽譜の位置ごとのずれの分析(analyze_deviation.py の出力)')
    say()
    say(f'表: {a.tables}。演奏 {len(perfs)}、曲 {d.piece.nunique()}、楽譜の音 {len(d)}、出来事 {len(ev)}。'
        f'小節の位置が楽譜と合わない音 {bad}')
    say(f'信頼区間: 曲を単位にしたブートストラップ({B} 回、95%)。値は「曲ごとに演奏の平均をとり、曲で平均した」もの。'
        '[下, 上] の後の「正」は効果が正の曲の割合')
    say('和声・終止の列は、表を作ったときの 人の修正 > 専門家の注釈 > 自動分析 の順。注釈を使って作った表では、下の「自動の終止」に注釈の曲の終止も入る'
        '(自動分析だけの表は、make_note_tables.py を環境変数 HARMONY_EXPERT_DIR に空のフォルダを指定して動かす)')
    say()
    ncad = sum(len(c) for c in cads.values())
    say(f'自動の終止: 全演奏で {ncad}(1演奏あたり中央値 {np.median([len(c) for c in cads.values()]):.0f})。'
        f'種類: ' + ', '.join(f'{k} {v}' for k, v in pd.Series([k for c in cads.values() for _, k in c]).value_counts().items()))
    say('区分ごとの出来事の数(曲の途中 / 曲末): ' + ', '.join(
        f"{n} {((evb.bin == n) & (evb.final == 0)).sum()}/{((evb.bin == n) & (evb.final == 1)).sum()}" for n in BIN_NAMES + ['遠い']))
    say()

    perf_metrics = pd.DataFrame(index=perfs)

    def table(title, contr, unit, cols, nd=1):
        say(f'### {title}')
        say()
        say('| 区分 | 平均 [95% 区間] | 曲の中央値 | 曲の数 | 正の曲の割合 |')
        say('|---|---|---|---|---|')
        res = {}
        for c in cols:
            r = boot(by_piece(contr[c], piece_of), B)
            res[c] = r
            say(f'| {c} | {fmt_ci(r, unit, nd)} | {r[5]:+.{nd}f} | {r[3]} | {r[4]:.0%} |')
        say()
        return res

    # ===== H1 終止のまわりのテンポ =====
    say('## H1 曲の途中の終止のまわりのテンポとタイミング(自動の終止、全演奏)')
    say()
    say('値は「その区分の平均 − 終止から遠い所(次の終止まで 8 拍より先、前の終止から 4 拍より後)の平均」。拍は四分音符。')
    say('tempo_rel: 局所テンポの比(100 × 対数、−5 ≒ 5% 遅い)。ioi_stretch: 直前の出来事からの間隔の伸び(100 × 対数)。'
        'event_dev_ms: 局所テンポの曲線からの出来事のずれ(+ = 遅れ)。'
        '_loc: 同じ演奏の 8〜16 拍前の出来事の平均を引いた版(曲の部分ごとのテンポの違いを除く。結果を見てから足した)')
    say()
    prof = {}
    cols = BIN_NAMES + ['前2+到着']
    for m, unit in (('tempo_rel', ''), ('ioi_stretch', ''), ('event_dev_ms', 'ms'), ('tempo_rel_loc', ''), ('ioi_stretch_loc', '')):
        c = bin_contrasts(evb, m)
        prof[m] = table(f'{m}', c, unit, cols)
        perf_metrics[f'cad_{m}'] = c['前2+到着']
        perf_metrics[f'arr_{m}'] = c['到着']

    # 曲末
    say('### 参考: 曲末の終止(最後の終止で、最後の出来事から 4 拍以内)')
    say()
    say('| 指標 | 前2+到着(曲末) | 最後の出来事の ioi_stretch |')
    say('|---|---|---|')
    fin = {}
    for m in ('tempo_rel', 'ioi_stretch', 'event_dev_ms'):
        vals = {}
        for perf, x in evb.groupby('performance'):
            base = x.loc[x.bin == '遠い', m].dropna()
            y = x.loc[(x.final == 1) & x.bin.isin(['前1', '前2', '到着']), m].dropna()
            if len(base) >= 3 and len(y):
                vals[perf] = y.mean() - base.mean()
        fin[m] = boot(by_piece(pd.Series(vals), piece_of), B)
    last_ioi = evb[evb['last'] == 1].set_index('performance').ioi_stretch - evb[evb.bin == '遠い'].groupby('performance').ioi_stretch.mean()
    perf_metrics['final_ioi_stretch'] = last_ioi
    r_last = boot(by_piece(last_ioi, piece_of), B)
    for m in ('tempo_rel', 'ioi_stretch', 'event_dev_ms'):
        say(f'| {m} | {fmt_ci(fin[m])}(曲 {fin[m][3]}) | ' + (fmt_ci(r_last) if m == 'ioi_stretch' else '') + ' |')
    say()

    # ===== H2 終止の種類 =====
    say('## H2 終止の種類ごと(曲の途中、前2+到着)')
    say()
    say('| 種類 | tempo_rel | tempo_rel_loc | ioi_stretch(到着) | event_dev_ms(到着) | 終止の数 |')
    say('|---|---|---|---|---|---|')
    kinds = ['PAC', 'IAC', 'HC', 'DC']
    type_contr, type_loc = {}, {}
    for k in kinds + ['PAC 以外']:
        sel = (lambda t, k=k: t == k) if k != 'PAC 以外' else (lambda t: t in ('IAC', 'HC', 'DC'))
        ct = bin_contrasts(evb, 'tempo_rel', sel)
        cl = bin_contrasts(evb, 'tempo_rel_loc', sel)
        type_loc[k] = cl['前2+到着']
        ci = bin_contrasts(evb, 'ioi_stretch', sel)
        cd = bin_contrasts(evb, 'event_dev_ms', sel)
        type_contr[k] = ct['前2+到着']
        n = sum(1 for c in cads.values() for i, (p, t) in enumerate(c) if (t == k if k != 'PAC 以外' else t != 'PAC'))
        say(f"| {k} | {fmt_ci(boot(by_piece(ct['前2+到着'], piece_of), B))} | {fmt_ci(boot(by_piece(cl['前2+到着'], piece_of), B))} | {fmt_ci(boot(by_piece(ci['到着'], piece_of), B))} | "
            f"{fmt_ci(boot(by_piece(cd['到着'], piece_of), B), 'ms')} | {n} |")
    diff = (type_contr['PAC'] - type_contr['PAC 以外'])
    say()
    say(f"PAC − PAC 以外(同じ演奏の中の差、tempo_rel): {fmt_ci(boot(by_piece(diff, piece_of), B))}(曲 {boot(by_piece(diff, piece_of), B)[3]}、"
        f"曲の中央値 {boot(by_piece(diff, piece_of), B)[5]:+.1f})")
    diff = (type_loc['PAC'] - type_loc['PAC 以外'])
    say(f"PAC − PAC 以外(tempo_rel_loc): {fmt_ci(boot(by_piece(diff, piece_of), B))}(曲 {boot(by_piece(diff, piece_of), B)[3]}、"
        f"曲の中央値 {boot(by_piece(diff, piece_of), B)[5]:+.1f})")
    say()

    # ===== H3 旋律の強調(和音の最高音) =====
    say('## H3 和音の最高音の強調と先行(楽譜で同時に始まる 2 音以上、正しく弾かれた音)')
    say()
    ok = d[(d.status == 'ok') & d.velocity_z.notna()].copy()
    ch = ok[ok.chord_role.isin(['top', 'inner', 'bottom'])]
    rows = []
    for (perf, beat), g in ch.groupby(['performance', 'beat']):
        if len(g) < 2 or (g.chord_role == 'top').sum() != 1:
            continue
        t = g[g.chord_role == 'top'].iloc[0]
        o = g[g.chord_role != 'top']
        rows.append((perf, t.velocity_z - o.velocity_z.mean(), t.chord_async_ms - o.chord_async_ms.mean(),
                     t.staff, (o.staff == t.staff).all()))
    cr = pd.DataFrame(rows, columns=['performance', 'dvz', 'dasync', 'top_staff', 'same_staff'])
    say('| 指標 | 全部の和音 | 最高音が上段・ほかに下段の音を含む | 片手(同じ譜表)の和音 |')
    say('|---|---|---|---|')
    for m, unit in (('dvz', ''), ('dasync', 'ms')):
        cells = []
        for sub in (cr, cr[(cr.top_staff == 1) & ~cr.same_staff], cr[cr.same_staff]):
            pv = sub.groupby('performance')[m].mean()
            cells.append(fmt_ci(boot(by_piece(pv, piece_of), B), unit, 2 if m == 'dvz' else 1) + f'(正 {boot(by_piece(pv, piece_of), B)[4]:.0%})')
        say(f"| {'velocity_z 最高音 − ほか' if m == 'dvz' else 'chord_async 最高音 − ほか'} | " + ' | '.join(cells) + ' |')
    perf_metrics['mel_dvz'] = cr.groupby('performance').dvz.mean()
    perf_metrics['mel_dasync'] = cr.groupby('performance').dasync.mean()
    # 速度の差と先行の関係(演奏の中で: 強い最高音ほど早いか)
    rr = {}
    for perf, g in cr.groupby('performance'):
        g = g.dropna()
        if len(g) >= 20 and g.dvz.std() > 0:
            rr[perf] = np.polyfit(g.dvz, g.dasync, 1)[0]
    say()
    say(f'和音ごとの「最高音の強さの差(z)1 あたりの先行」(演奏の中の傾き、ms): {fmt_ci(boot(by_piece(pd.Series(rr), piece_of), B), "ms")}'
        '(負 = 強く弾いた最高音ほど早い。旋律の先行の多くが打鍵の強さの違いで説明できるかの目安)')
    say()

    # ===== H4 終止の到着の旋律の強さ =====
    say('## H4 終止のまわりの旋律の音の強さ(melody = 1 の velocity_z、自動の終止、曲の途中)')
    say()
    c = bin_contrasts(evb, 'mel_vz')
    perf_metrics['arr_mel_vz'] = c['到着']
    table('mel_vz(区分 − 遠い所)', c, '', cols, 2)

    # ===== H5 和声の機能(回帰) =====
    say('## H5 和声の機能と velocity_z(演奏ごとの回帰の係数)')
    say()
    say('y = velocity_z。説明: S, D(T が基準)、和音の変わり目、小節の頭、和音の中の位置(最高音・内声・最低音。単音が基準)、'
        '下段、音高((音高 − 64) / 12 とその 2 乗)。正しく弾かれた音、機能のある音')
    say()
    ok['S'] = (ok.function == 'S').astype(int)
    ok['D'] = (ok.function == 'D').astype(int)
    for r_ in ('top', 'inner', 'bottom'):
        ok['r_' + r_] = (ok.chord_role == r_).astype(int)
    ok['lower'] = (ok.staff == 2).astype(int)
    ok['p'] = (ok.pitch - 64) / 12
    ok['p2'] = ok.p ** 2
    xcols = ['S', 'D', 'hchange', 'downbeat', 'r_top', 'r_inner', 'r_bottom', 'lower', 'p', 'p2']
    fv = ok[ok.function != '']
    coef = perf_regression(fv, 'velocity_z', xcols)
    say('| 係数 | velocity_z [95% 区間] | 正の曲の割合 |')
    say('|---|---|---|')
    for cc in xcols:
        r = boot(by_piece(coef[cc], piece_of), B)
        say(f'| {cc} | {fmt_ci(r, "", 3)} | {r[4]:.0%} |')
    perf_metrics['D_minus_T_vz'] = coef['D']
    say()

    # ===== 探索 =====
    say('## 探索(事前に決めていない比較)')
    say()
    say('### E1 和声と chord_async_ms(2 音以上の和音の音、演奏ごとの回帰)')
    say()
    ca = ok[(ok.function != '') & (ok.chord_size >= 2) & ok.chord_async_ms.notna()]
    coef2 = perf_regression(ca, 'chord_async_ms', xcols)
    say('| 係数 | chord_async_ms [95% 区間] | 正の曲の割合 |')
    say('|---|---|---|')
    for cc in xcols:
        r = boot(by_piece(coef2[cc], piece_of), B)
        say(f'| {cc} | {fmt_ci(r, "ms", 1)} | {r[4]:.0%} |')
    say()
    say('### E2 和声と出来事のタイミング(出来事ごと、演奏ごとの回帰。終止の前 2 拍と到着を説明に入れる)')
    say()
    evb['S'] = (evb.function == 'S').astype(int)
    evb['D'] = (evb.function == 'D').astype(int)
    evb['near_cad'] = (evb.bin.isin(['前1', '前2', '到着']) & (evb.final == 0)).astype(int)
    evb['final_zone'] = ((evb.final == 1) & evb.bin.isin(['前1', '前2', '到着'])).astype(int)
    ecols = ['S', 'D', 'hchange', 'downbeat', 'near_cad', 'final_zone', 'fermata']
    say('| 係数 | event_dev_ms | ioi_stretch | ev_vz(出来事の音の平均 velocity_z) |')
    say('|---|---|---|---|')
    cf = {m: perf_regression(evb[evb.function != ''], m, ecols) for m in ('event_dev_ms', 'ioi_stretch', 'ev_vz')}
    for cc in ecols:
        say(f'| {cc} | ' + ' | '.join(fmt_ci(boot(by_piece(cf[m][cc], piece_of), B), 'ms' if m == 'event_dev_ms' else '',
                                              1 if m != 'ev_vz' else 3) for m in cf) + ' |')
    say('(fermata は係数が付くのはフェルマータのある演奏だけ)')
    say()

    # E3 演奏の違い
    say('### E3 奏者・解釈・作曲家・曲による違い(演奏ごとの指標)')
    say()
    say('指標: cad_tempo_rel(曲の途中の終止の前 2 拍と到着の tempo_rel)、arr_ioi_stretch(到着の直前の間隔の伸び)、'
        'arr_event_dev_ms、final_ioi_stretch(最後の出来事の直前の間隔の伸び)、mel_dvz・mel_dasync(H3)、arr_mel_vz(H4)、D_minus_T_vz(H5 の D)')
    say()
    pm = perf_metrics
    pm['piece'] = [piece_of(p) for p in pm.index]
    pm['interp'] = [parse_name(p)[1] for p in pm.index]
    pm['player'] = [parse_name(p)[2] for p in pm.index]
    pm['composer'] = [COMPOSERS.get(p.split('-')[0], 'その他') for p in pm.index]
    metrics = ['cad_tempo_rel', 'cad_tempo_rel_loc', 'arr_ioi_stretch', 'arr_ioi_stretch_loc', 'arr_event_dev_ms', 'final_ioi_stretch', 'mel_dvz', 'mel_dasync',
               'arr_mel_vz', 'D_minus_T_vz']
    pm.to_csv(os.path.join(a.out, 'perf_metrics.csv'))

    def paired(col, a_, b_, within):
        """同じ曲(と within の列)の中で b_ − a_ の差。曲ごとに平均"""
        diffs = {}
        for key, g in pm.groupby(['piece', within]):
            ga, gb = g[g[col] == a_], g[g[col] == b_]
            if len(ga) and len(gb):
                diffs[key] = (key[0], gb[metrics].mean() - ga[metrics].mean())
        if not diffs:
            return None
        df = pd.DataFrame({k: v for k, (_, v) in diffs.items()}).T
        df['piece'] = [p for p, _ in diffs.values()]
        return df.groupby('piece')[metrics].mean()

    pp = paired('player', 'p1', 'p2', 'interp')
    po = paired('interp', 'o', 's', 'player')
    say('| 指標 | 全演奏(曲の平均) | 曲の間の分散の割合 ICC | p2 − p1(同じ曲・解釈) | s − o(同じ曲・奏者) |')
    say('|---|---|---|---|---|')
    for m in metrics:
        nd = 2 if 'vz' in m else 1
        allr = boot(by_piece(pm[m], piece_of), B)
        ic, ng = icc(pm[m], piece_of)
        r1 = boot(pp[m].values, B) if pp is not None else (np.nan,) * 3 + (0, np.nan)
        r2 = boot(po[m].values, B) if po is not None else (np.nan,) * 3 + (0, np.nan)
        say(f'| {m} | {fmt_ci(allr, "", nd)} | {ic:.2f}(曲 {ng}) | {fmt_ci(r1, "", nd)}(曲 {r1[3]}) | {fmt_ci(r2, "", nd)}(曲 {r2[3]}) |')
    say()
    say('作曲家ごと(曲の平均 [曲のブートストラップ]、曲の数):')
    say()
    comps = ['バッハ', 'モーツァルト', 'ベートーヴェン', 'ショパン', 'その他']
    say('| 指標 | ' + ' | '.join(comps) + ' |')
    say('|---|' + '---|' * len(comps))
    for m in metrics:
        nd = 2 if 'vz' in m else 1
        cells = []
        for cmp_ in comps:
            sub = pm[pm.composer == cmp_]
            r = boot(by_piece(sub[m], piece_of), B)
            cells.append(f'{fmt_ci(r, "", nd)}({r[3]})')
        say(f'| {m} | ' + ' | '.join(cells) + ' |')
    say()
    say('曲ごと(cad_tempo_rel と mel_dvz、演奏の平均。演奏の数):')
    say()
    say('| 曲 | 演奏 | 終止の数(1演奏の平均) | cad_tempo_rel | cad_tempo_rel_loc | arr_ioi_stretch | mel_dvz | mel_dasync |')
    say('|---|---|---|---|---|---|---|---|')
    for piece, g in pm.groupby('piece'):
        nc = np.mean([len(cads[p]) for p in g.index])
        say(f'| {piece} | {len(g)} | {nc:.1f} | {g.cad_tempo_rel.mean():+.1f} | {g.cad_tempo_rel_loc.mean():+.1f} | {g.arr_ioi_stretch.mean():+.1f} | '
            f'{g.mel_dvz.mean():+.2f} | {g.mel_dasync.mean():+.1f} |')
    say()

    # ===== DCML の注釈の終止 =====
    dprof = None
    if a.dcml:
        dc = dcml_cadences(a.dcml, root, perfs)
        sub = sorted(dc)
        say('## 注釈の終止(DCML)と自動の終止の比較')
        say()
        say(f'注釈のある演奏 {len(sub)}(曲 {len({piece_of(p) for p in sub})})。終止の数(全演奏の計): 注釈 {sum(len(dc[p]) for p in sub)}、'
            f'自動 {sum(len(cads[p]) for p in sub)}')
        say()
        ev_sub = ev[ev.performance.isin(sub)]
        eb_a = assign_bins(ev_sub, {p: cads[p] for p in sub})
        eb_d = assign_bins(ev_sub, dc)
        say('値は 平均 [95% 区間](曲の中央値、正の曲の割合)。曲は 6 つだけなので区間は広い')
        say()
        say('| 指標 | 区分 | 自動の終止 | 注釈の終止 |')
        say('|---|---|---|---|')
        dprof = {}
        for m, unit in (('tempo_rel', ''), ('tempo_rel_loc', ''), ('ioi_stretch', ''), ('ioi_stretch_loc', ''),
                        ('event_dev_ms', 'ms'), ('mel_vz', '')):
            ca_, cd_ = bin_contrasts(eb_a, m), bin_contrasts(eb_d, m)
            dprof[m] = ({c: boot(by_piece(ca_[c], piece_of), B) for c in cols}, {c: boot(by_piece(cd_[c], piece_of), B) for c in cols})
            for c in ('前4', '前2', '前1', '到着', '後1', '前2+到着'):
                nd = 2 if m == 'mel_vz' else 1
                say(f'| {m} | {c} | {fmt_ci(dprof[m][0][c], unit, nd)}(中央値 {dprof[m][0][c][5]:+.{nd}f}、正 {dprof[m][0][c][4]:.0%}) | '
                    f'{fmt_ci(dprof[m][1][c], unit, nd)}(中央値 {dprof[m][1][c][5]:+.{nd}f}、正 {dprof[m][1][c][4]:.0%}) |')
        say()
        say('注釈の終止の種類ごと(前2+到着の tempo_rel / 前2+到着の tempo_rel_loc / 到着の ioi_stretch):')
        say()
        for k in DCML_CAD:
            n = sum(1 for p in sub for _, t in dc[p] if t == k)
            if not n:
                continue
            ct = bin_contrasts(eb_d, 'tempo_rel', lambda t, k=k: t == k)
            cl = bin_contrasts(eb_d, 'tempo_rel_loc', lambda t, k=k: t == k)
            ci_ = bin_contrasts(eb_d, 'ioi_stretch', lambda t, k=k: t == k)
            say(f"- {k}(全演奏の計 {n}): {fmt_ci(boot(by_piece(ct['前2+到着'], piece_of), B))} / "
                f"{fmt_ci(boot(by_piece(cl['前2+到着'], piece_of), B))} / {fmt_ci(boot(by_piece(ci_['到着'], piece_of), B))}")
        say()
        say('曲ごと(前2+到着の tempo_rel_loc / 到着の ioi_stretch、演奏の平均):')
        say()
        ca_t, cd_t = bin_contrasts(eb_a, 'tempo_rel_loc'), bin_contrasts(eb_d, 'tempo_rel_loc')
        ca_i, cd_i = bin_contrasts(eb_a, 'ioi_stretch'), bin_contrasts(eb_d, 'ioi_stretch')
        say('| 曲 | 演奏 | 自動 | 注釈 |')
        say('|---|---|---|---|')
        for piece in sorted({piece_of(p) for p in sub}):
            ps = [p for p in sub if piece_of(p) == piece]
            f = lambda s: s.reindex(ps).mean()  # noqa: E731
            say(f"| {piece} | {len(ps)} | {f(ca_t['前2+到着']):+.1f} / {f(ca_i['到着']):+.1f} | {f(cd_t['前2+到着']):+.1f} / {f(cd_i['到着']):+.1f} |")
        say()

    with open(os.path.join(a.out, 'report.md'), 'w') as f:
        f.write('\n'.join(lines) + '\n')
    plot(a.out, prof, dprof, cols)
    print('->', a.out)


def plot(out, prof, dprof, cols):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    for fam in ['Hiragino Sans', 'Noto Sans CJK JP', 'IPAexGothic']:
        if any(fam == f.name for f in matplotlib.font_manager.fontManager.ttflist):
            plt.rcParams['font.family'] = fam
            break
    plt.rcParams.update({'font.size': 10, 'axes.edgecolor': '#bdbcb6', 'axes.labelcolor': '#52514e',
                         'xtick.color': '#52514e', 'ytick.color': '#52514e', 'axes.grid': True,
                         'grid.color': '#e9e8e4', 'axes.spines.top': False, 'axes.spines.right': False,
                         'figure.facecolor': '#fcfcfb', 'axes.facecolor': '#fcfcfb'})
    C = ['#2a78d6', '#eb6834']
    names = BIN_NAMES
    x = np.arange(len(names))
    ylab = {'tempo_rel_loc': '局所テンポ(100×対数、8〜16拍前を基準)', 'ioi_stretch_loc': '直前の間隔の伸び(100×対数、8〜16拍前を基準)',
            'event_dev_ms': '出来事のずれ(ms)', 'mel_vz': '旋律の velocity_z'}
    fig, axs = plt.subplots(1, 3, figsize=(13, 3.8))
    for ax, m in zip(axs, ('tempo_rel_loc', 'ioi_stretch_loc', 'event_dev_ms')):
        series = [('自動の終止(全演奏)', prof[m])]
        if dprof:
            series = [('自動の終止(注釈のある演奏)', dprof[m][0]), ('注釈の終止(DCML)', dprof[m][1])]
        for i, (lab, r) in enumerate(series):
            mm = np.array([r[n][0] for n in names])
            lo = np.array([r[n][1] for n in names])
            hi = np.array([r[n][2] for n in names])
            dx = (i - (len(series) - 1) / 2) * 0.15
            ax.errorbar(x + dx, mm, yerr=[mm - lo, hi - mm], fmt='o-', color=C[i], lw=2, ms=6, capsize=0, label=lab)
        ax.axhline(0, color='#8a8984', lw=1)
        ax.set_xticks(x, names)
        ax.set_title(ylab[m], fontsize=10)
    axs[0].legend(frameon=False, fontsize=9)
    fig.suptitle('曲の途中の終止のまわり(区分 − 遠い所。曲の平均と曲のブートストラップの 95% 区間)', fontsize=10)
    fig.tight_layout()
    fig.savefig(os.path.join(out, 'cadence_profile' + ('_dcml' if dprof else '') + '.png'), dpi=130)
    if dprof:   # 全演奏の図も別に
        plot(out, prof, None, cols)


if __name__ == '__main__':
    main()
