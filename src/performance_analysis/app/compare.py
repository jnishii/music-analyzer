"""演奏の分析アプリの「重ね描き」と「分析」の画面のデータ(T43)

同じ曲の複数の演奏を、楽譜の位置(四分音符の拍)をそろえて並べる。データは音符ごとの表(note_table の CSV。
scripts/performance/make_note_tables.py の出力)と IDyOM の結果のファイルを読むだけ(何も書かない・直さない)。

重ね描き(overlay): 演奏ごとに、出来事(同じ拍位置に始まる音のまとまり)ごとの 局所テンポ・伸び縮み・ずれ・強さ を共通の拍の目盛りに並べる。
  局所テンポ  tempo(BPM)と tempo_rel(その演奏の中央値に対する 100 × 自然対数)
  伸び縮み    note_table.ioi_stretch(直前の出来事からの間隔 ÷ 楽譜の間隔 × 局所テンポの 1 拍。100 × 対数)
  ずれ        timing_dev_ms の出来事内の平均(dev)と、旋律の音だけの平均(dev_m)
  強さ        velocity_z の出来事内の平均(vz)と、旋律の音だけの平均(vz_m)
  楽譜の版の違い: PEDB は同じ曲でも演奏ごとに楽譜(MusicXML)が違うことがある(繰り返しの展開・版)。いちばん多い楽譜を基準にし、
  音符 ID・拍・音高が基準と一致しない音は除いて、除いた数を返す。

分析(analysis): 位置の区分(docs/performance/deviation_analysis.md の区分)ごとに、演奏ごとの値の分布(箱ひげ)と、
  IDyOM の IC と演奏のずれの対応(散布図用の点)。T52 の回帰の結果(regress.json)があれば、その係数も渡す。
"""
import json
import math
import os
import statistics

import numpy as np

from music_io import idyom as mi
from music_io import pedb

from performance_analysis import idyom_perf as ip
from performance_analysis import note_table

EXTRA_NUM = ('chord_async_ms', 'beats_to_phrase_end', 'event_dev_ms')
METRICS = ('tempo_rel', 'stretch', 'dev', 'vz')
GROUPS = {
    'cadence': ('終止のまわり', ['遠い', '前8', '前4', '前2', '前1', '到着', '後1', '後2', '後4']),
    'phrase': ('句', ['句の頭', '句の終わりの手前', '句の中']),
    'bar': ('小節・拍', ['小節の頭', '拍の頭', '拍の裏']),
    'chord': ('和音の中の位置', ['最高音', '内声', '最低音', '単音']),
    'function': ('和声の機能', ['T', 'S', 'D']),
}
CHORD_JA = {'top': '最高音', 'inner': '内声', 'bottom': '最低音', 'single': '単音'}
IDYOM_LINES = ('melody', 'bass')


def interp_of(perf):
    """演奏名の解釈の記号(例: bac-inv001-o-p1 -> o。bac-wtc101-p-a-p1 -> a)"""
    return perf.rsplit('-', 2)[1]


class Compare:
    """表の CSV の置き場所と IDyOM の結果の置き場所から、重ね描き・分析のデータを作る"""

    def __init__(self, root, tables_dir, analysis_dir=None, idyom_dir=None, perf_idyom_dir=None):
        self.root = root
        self.tables_dir = tables_dir
        self.idyom_dir = os.path.abspath(idyom_dir or mi.default_dir(analysis_dir))
        self.perf_idyom_dir = perf_idyom_dir
        self.rows_cache = {}
        self.cache = {}

    # ---- 曲と演奏
    def pieces(self):
        """{曲: [演奏の dict(name, player, interp, table)]}(PEDB で楽譜のある演奏。表の CSV があるかも)"""
        out = {}
        if not os.path.isdir(self.root):
            return out
        for p in pedb.list_performances(self.root):
            if not pedb.perf_files(self.root, p)['xml']:
                continue
            out.setdefault(pedb.piece_of(p), []).append(dict(name=p, player=pedb.player_of(p), interp=interp_of(p),
                                                             table=os.path.isfile(self._csv(p))))
        return out

    def _csv(self, perf):
        return os.path.join(self.tables_dir, f'{perf}.csv')

    def performances(self, piece):
        ps = [p for p in self.pieces().get(piece, []) if p['table']]
        if not ps:
            raise ValueError(f'この曲の音符ごとの表がありません(scripts/performance/make_note_tables.py で作る。置き場所 {self.tables_dir}): {piece}')
        return ps

    def rows(self, perf):
        """演奏の音符ごとの表(数の列は float)。楽譜の IDyOM の結果があれば idyom_* の列を足す。キャッシュする"""
        path = self._csv(perf)
        key = (perf, os.path.getmtime(path))
        if key not in self.rows_cache:
            rows = ip.read_table(path)
            for r in rows:
                for c in EXTRA_NUM:
                    v = r.get(c)
                    r[c] = float(v) if v not in (None, '') else None
            f = pedb.perf_files(self.root, perf)
            if f['xml']:
                found = mi.find_results(self.idyom_dir, os.path.splitext(os.path.basename(f['xml']))[0])
                if found:
                    note_table.add_idyom(rows, f['xml'], self.idyom_dir, set_name=found[0]['set'])
            self.rows_cache = {k: v for k, v in self.rows_cache.items() if k[0] != perf}
            self.rows_cache[key] = rows
            while len(self.rows_cache) > 40:
                self.rows_cache.pop(next(iter(self.rows_cache)))
        return self.rows_cache[key]

    def _version(self, perf):
        return os.path.basename(pedb.perf_files(self.root, perf)['xml'])

    def collect(self, piece):
        """曲の演奏ごとの表(基準の楽譜と合わない音を除いたもの)と、基準の楽譜の名前、除いた数。
        戻り値: (演奏の dict の list(name, player, interp, version, rows, excluded, n_notes), 基準の楽譜の名前)"""
        ps = self.performances(piece)
        versions = [self._version(p['name']) for p in ps]
        ref = max(sorted(set(versions)), key=versions.count)
        ref_perf = next(p['name'] for p, v in zip(ps, versions) if v == ref)
        refmap = {r['note_id']: (round(r['beat'], 3), r['pitch']) for r in self.rows(ref_perf)}
        out = []
        for p, v in zip(ps, versions):
            rows = self.rows(p['name'])
            if v == ref:
                keep, ex = rows, 0
            else:
                keep = [r for r in rows if refmap.get(r['note_id']) == (round(r['beat'], 3), r['pitch'])]
                ex = len(rows) - len(keep)
            out.append(dict(p, version=v, rows=keep, excluded=ex, n_notes=len(rows)))
        return out, ref

    # ---- 重ね描き
    def overlay(self, piece):
        key = ('overlay', piece, tuple(sorted(os.path.getmtime(self._csv(p['name'])) for p in self.performances(piece))))
        if key in self.cache:
            return self.cache[key]
        perfs, ref = self.collect(piece)
        series = []
        for p in perfs:
            rows = p['rows']
            ev = note_table.event_series(rows)
            st = note_table.ioi_stretch(rows)
            med = statistics.median([e[2] for e in ev]) if ev else None
            by = {}
            for r in rows:
                if r.get('status') == 'ok' and not r.get('ornament') and r.get('timing_dev_ms') is not None:
                    by.setdefault(round(r['beat'], 6), []).append(r)
            s = {}
            for b, t, tempo in ev:
                rs = by.get(b, [])
                ms = [r for r in rs if r.get('melody') in (1, '1', 1.0)]
                mean = lambda xs: float(np.mean(xs)) if xs else None
                s[b] = dict(tempo=tempo, tempo_rel=100 * math.log(tempo / med) if med and tempo > 0 else None, stretch=st.get(b),
                            dev=mean([r['timing_dev_ms'] for r in rs]), dev_m=mean([r['timing_dev_ms'] for r in ms]),
                            vz=mean([r['velocity_z'] for r in rs if r.get('velocity_z') is not None]),
                            vz_m=mean([r['velocity_z'] for r in ms if r.get('velocity_z') is not None]))
            series.append(s)
        beats = sorted({b for s in series for b in s})
        rnd = lambda v: None if v is None else round(v, 3)
        perf_out = []
        for p, s in zip(perfs, series):
            perf_out.append(dict(name=p['name'], player=p['player'], interp=p['interp'], version=p['version'], n_notes=p['n_notes'],
                                 excluded=p['excluded'], n_events=len(s),
                                 **{m: [rnd(s[b][m]) if b in s else None for b in beats] for m in ('tempo', 'tempo_rel', 'stretch', 'dev', 'dev_m', 'vz', 'vz_m')}))
        ref_rows = next(p['rows'] for p in perfs if p['version'] == ref)
        bars = {}
        for r in ref_rows:
            if r.get('bar') is not None:
                bars[int(r['bar'])] = min(bars.get(int(r['bar']), 1e9), r['beat'])
        cads = sorted({(round(r['beat'], 4), r['cadence']) for r in ref_rows if r.get('cadence')})
        phr = sorted({round(r['beat'], 4) for r in ref_rows if r.get('phrase_pos') not in (None, '') and r.get('beats_from_phrase_start') is not None
                      and abs(r['beats_from_phrase_start']) < 1e-9})
        out = dict(piece=piece, ref=ref, beats=[round(b, 4) for b in beats], performances=perf_out,
                   bars=[dict(n=n, q=round(q, 4)) for n, q in sorted(bars.items())], cadences=[dict(q=q, type=t) for q, t in cads],
                   phrases=phr, versions=sorted({p['version'] for p in perfs}),
                   excluded=sum(p['excluded'] for p in perfs), excluded_perfs=[p['name'] for p in perfs if p['excluded']])
        self.cache = {k: v for k, v in self.cache.items() if k[0] != 'overlay' or k[1] != piece}
        self.cache[key] = out
        return out

    # ---- 分析
    def analysis(self, piece):
        key = ('analysis', piece, tuple(sorted(os.path.getmtime(self._csv(p['name'])) for p in self.performances(piece))))
        if key in self.cache:
            return self.cache[key]
        perfs, ref = self.collect(piece)
        xml = pedb.perf_files(self.root, next(p['name'] for p in perfs if p['version'] == ref))['xml']
        bars = ip.bar_starts(xml)
        groups = {g: {m: {c: {} for c in cats} for m in METRICS} for g, (_, cats) in GROUPS.items()}
        counts = {}
        for p in perfs:
            vals = self._values(p['rows'], bars)
            counts[p['name']] = len(vals['rows'])
            for g in GROUPS:
                for m in METRICS:
                    for c, v in vals['by'][g][m].items():
                        if v:
                            groups[g][m][c][p['name']] = box(v)
        out = dict(piece=piece, ref=ref, groups={g: dict(label=GROUPS[g][0], cats=GROUPS[g][1]) for g in GROUPS}, stats=groups,
                   performances=[dict(name=p['name'], player=p['player'], interp=p['interp'], excluded=p['excluded'],
                                      n_notes=counts[p['name']]) for p in perfs],
                   idyom=self.idyom_relation(piece, perfs))
        self.cache = {k: v for k, v in self.cache.items() if k[0] != 'analysis' or k[1] != piece}
        self.cache[key] = out
        return out

    def _values(self, rows, bars):
        """演奏の音ごとの値と、区分ごとの値の list: {rows: 対象の行, by: {区分の群: {指標: {区分: [値]}}}}。
        tempo_rel・stretch は出来事の値なので、区分の中で同じ拍は 1 つに数える"""
        ok = [r for r in rows if r.get('status') == 'ok' and not r.get('ornament') and r.get('onset') is not None
              and r.get('timing_dev_ms') is not None]
        ev = note_table.event_series(rows)
        st = note_table.ioi_stretch(rows)
        med = statistics.median([e[2] for e in ev]) if ev else None
        tr = {e[0]: 100 * math.log(e[2] / med) for e in ev if med and e[2] > 0}
        last_beat = ev[-1][0] if ev else None
        cads = sorted({round(r['beat'], 6) for r in rows if r.get('cadence')})
        # 曲末の終止(最後の出来事から 4 拍以内)は別扱い(曲末のリタルダンドは自明なので、終止のまわりの区分から外す)
        final = cads[-1] if cads and last_beat is not None and last_beat - cads[-1] <= 4 + 1e-9 else None
        if final is not None:
            cads = cads[:-1]
        pos = ip.positions(rows, bars)
        by = {g: {m: {} for m in METRICS} for g in GROUPS}
        pos_of = {r['note_id']: pos.get(r['note_id'], {}) for r in ok}
        seen = {}
        for r in ok:
            b = round(r['beat'], 6)
            cat = {}
            if cads and not (final is not None and b > final - 8 - 1e-9):
                cat['cadence'] = cad_bin(b, cads)
            bfp, bte = r.get('beats_from_phrase_start'), r.get('beats_to_phrase_end')
            if bfp is not None:
                cat['phrase'] = '句の頭' if abs(bfp) < 1e-9 else '句の終わりの手前' if (bte is not None and 0 < bte <= 1 + 1e-9) else '句の中'
            ps = pos_of[r['note_id']]
            cat['bar'] = '小節の頭' if ps.get('bar_head') else '拍の頭' if ps.get('beat_head') else '拍の裏'
            if r.get('chord_role'):
                cat['chord'] = CHORD_JA.get(r['chord_role'])
            if r.get('function') in ('T', 'S', 'D'):
                cat['function'] = r['function']
            vals = dict(tempo_rel=tr.get(b), stretch=st.get(b), dev=r['timing_dev_ms'], vz=r.get('velocity_z'))
            for g, c in cat.items():
                if c is None:
                    continue
                for m, v in vals.items():
                    if v is None:
                        continue
                    if m in ('tempo_rel', 'stretch'):   # 出来事の値: 区分の中で同じ拍は 1 つ
                        if (g, c, m, b) in seen:
                            continue
                        seen[(g, c, m, b)] = 1
                    by[g][m].setdefault(c, []).append(float(v))
        return dict(rows=ok, by=by)

    # ---- IDyOM との関係
    def idyom_relation(self, piece, perfs):
        """楽譜の IC(note_table の idyom_melody_ic・idyom_bass_ic)と演奏のずれの点。結果がなければ available=False。
        T52 の回帰の結果(<perf_idyom_dir>/regress.json)があれば models に入れる"""
        pts = {l: [] for l in IDYOM_LINES}
        for k, p in enumerate(perfs):
            st = note_table.ioi_stretch(p['rows'])
            last = max((r['beat'] for r in p['rows'] if r.get('status') == 'ok'), default=None)
            for r in p['rows']:
                if r.get('status') != 'ok' or r.get('ornament') or r.get('timing_dev_ms') is None or r['beat'] >= (last or 0) - 1e-9:
                    continue
                for l in IDYOM_LINES:
                    ic = r.get(f'idyom_{l}_ic')
                    if ic is not None:
                        s = st.get(round(r['beat'], 6))
                        pts[l].append([round(ic, 3), round(r['timing_dev_ms'], 1), None if r.get('velocity_z') is None else round(r['velocity_z'], 3),
                                       None if s is None else round(s, 2), k, round(r['beat'], 3), round(r.get(f'idyom_{l}_entropy') or 0, 3)])
        rg = None
        if self.perf_idyom_dir:
            path = os.path.join(self.perf_idyom_dir, 'regress.json')
            if os.path.isfile(path):
                try:
                    with open(path, encoding='utf-8') as f:
                        rg = json.load(f)
                except (OSError, ValueError):
                    rg = None
        models = [m for m in (rg or {}).get('models', []) if m.get('per_piece') and m.get('all') and m['label'].startswith(('P1', 'P2'))]
        avail = any(pts[l] for l in IDYOM_LINES)
        return dict(available=avail, performances=[p['name'] for p in perfs], points=pts, models=models,
                    regress=dict(path=None if not rg else os.path.join(self.perf_idyom_dir, 'regress.json'), created=(rg or {}).get('created'),
                                 desc=(rg or {}).get('desc')),
                    reason='' if avail else f'この曲の楽譜の IDyOM の結果がありません({self.idyom_dir}。T54 のバッハの曲だけ)')


def cad_bin(b, cads):
    """終止のまわりの区分(docs/performance/deviation_analysis.md): 次の終止までの拍・前の終止からの拍で、近い方"""
    nxt = min((c - b for c in cads if c >= b - 1e-9), default=math.inf)
    prv = min((b - c for c in cads if c <= b + 1e-9), default=math.inf)
    if nxt < 1e-9:
        return '到着'
    pre = next((n for lim, n in ((1, '前1'), (2, '前2'), (4, '前4'), (8, '前8')) if nxt <= lim + 1e-9), None)
    post = next((n for lim, n in ((1, '後1'), (2, '後2'), (4, '後4')) if prv <= lim + 1e-9), None)
    if pre and post:
        return pre if nxt <= prv else post
    return pre or post or '遠い'


def box(v):
    """箱ひげの数: n・平均・第 1〜3 四分位・ひげ(1.5 × 四分位範囲に入る最小・最大)・外れ値の数"""
    a = np.sort(np.asarray(v, float))
    q1, med, q3 = (float(x) for x in np.percentile(a, [25, 50, 75]))
    iqr = q3 - q1
    inside = a[(a >= q1 - 1.5 * iqr) & (a <= q3 + 1.5 * iqr)]
    return dict(n=int(len(a)), mean=round(float(a.mean()), 3), q1=round(q1, 3), med=round(med, 3), q3=round(q3, 3),
                lo=round(min(float(inside.min()), q1), 3), hi=round(max(float(inside.max()), q3), 3), out=int(len(a) - len(inside)))
