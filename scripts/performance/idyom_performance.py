#!/usr/bin/env python3
"""IDyOM を演奏に当てはめる(T52。docs/performance/idyom_performance.md)

対象: PEDB のバッハの 5 曲・13 演奏(bac-inv001・002・008・015、bac-wtc101-p)。表は人手の match から作った note_table
(output/note_tables/notes/<演奏名>.csv。IDyOM の列は T54)。

使い方:
    python3 scripts/performance/idyom_performance.py regress            # 解析 1: 楽譜の IC と演奏のずれの回帰(IDyOM は要らない)
    python3 scripts/performance/idyom_performance.py prepare            # 解析 2・3: 流れを作り、IDyOM のデータベース(--work)に取り込む
    python3 scripts/performance/idyom_performance.py run                # 1 曲抜きの STM・LTM・BOTH+(約 15 分。進み具合を出す)
    python3 scripts/performance/idyom_performance.py write              # 結果のファイル(--out)
    python3 scripts/performance/idyom_performance.py summary            # 解析 2・3 の集計
作業のフォルダ(--work。既定 output/idyom/performance): db/(データベース。既定のデータベース・T49・T54 のものとは別)、streams/、results/、
regress.json・summary.json。結果: <out>(既定 output/performance_analysis/idyom)/<演奏名>.<線>_<流れ>_<モデル>.tsv

学習は PEDB のバッハの演奏だけ。1 曲抜き(同じ曲の別の演奏を学習に入れない)。演奏ごとに別のデータセット(LTM の持ち越しを避ける)。
段階の幅は文書の 2.2 節でデータを見る前に決めたもの。PEDB・IDyOM のデータはリポジトリに入れない。
"""
import argparse
import datetime
import json
import math
import os
import statistics
import sys
import time

import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))

from music_io import idyom as mi, pedb  # noqa: E402
from performance_analysis import idyom_perf as ip  # noqa: E402
from score_analysis import idyom as si  # noqa: E402

PIECES = ('bac-inv001', 'bac-inv002', 'bac-inv008', 'bac-inv015', 'bac-wtc101-p')
DEV = ('bac-inv001',)                                  # evaluation_policy.md の DEV_PIECES に入る曲。ほかは TEST
DEFAULT_TABLES = os.path.join(ROOT, 'output', 'note_tables', 'notes')
DEFAULT_WORK = os.path.join(ROOT, 'output', 'idyom', 'performance')
DEFAULT_OUT = os.path.join(ROOT, 'output', 'performance_analysis', 'idyom')
MODELS = ('stm', 'ltm', 'both+')


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def jdump(obj, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + '.part', 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=1, default=float)
    os.replace(path + '.part', path)


def jload(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def performances(data):
    return [p for p in pedb.list_performances(data) if pedb.piece_of(p) in PIECES]


def load(a):
    """演奏ごとの (表の行, 楽譜のパス, 線の音符 ID, 小節の頭, 位置の印)"""
    out = {}
    for perf in performances(a.data):
        xml = pedb.perf_files(a.data, perf)['xml']
        rows = ip.read_table(os.path.join(a.tables, f'{perf}.csv'))
        bars = ip.bar_starts(xml)
        out[perf] = dict(rows=rows, xml=xml, lines=ip.line_ids(xml), bars=bars, pos=ip.positions(rows, bars))
    return out


# ---- 解析 1: 回帰

def note_data(perfs):
    """解析 1 の音ごとのデータ(旋律・バスの線の音で IC のあるもの)と、出来事ごとのデータ(P3・P4)"""
    notes, events = [], []
    for perf, d in perfs.items():
        piece = pedb.piece_of(perf)
        rows = d['rows']
        last_beat = max(r['beat'] for r in rows if r.get('status') == 'ok')
        by = {r['note_id']: r for r in rows}
        tempos = [r['local_tempo_bpm'] for r in rows if r.get('local_tempo_bpm')]
        med_tempo = statistics.median(tempos)
        for line in ip.LINES:
            ic_col, ent_col = f'idyom_{line}_ic', f'idyom_{line}_entropy'
            seq = [by[i] for i in d['lines'][line] if i in by and by[i].get(ic_col) is not None]
            prev = None
            for r in seq:
                ok = r.get('status') == 'ok' and not r.get('ornament') and r.get('onset') is not None and r['beat'] < last_beat - 1e-9
                stretch = None
                if ok and prev is not None and prev.get('status') == 'ok' and prev.get('onset') is not None and r.get('local_tempo_bpm'):
                    sioi = r['beat'] - prev['beat']
                    pioi = r['onset'] - prev['onset']
                    if sioi > 0 and pioi > 0:
                        stretch = 100 * math.log(pioi / (sioi * 60 / r['local_tempo_bpm']))
                prev = r
                if not ok:
                    continue
                p = d['pos'][r['note_id']]
                notes.append(dict(performance=perf, piece=piece, line=line, note_id=r['note_id'], cluster=f'{piece}:{int(r["bar"])}',
                                  ic=r[ic_col], entropy=r[ent_col], ioi_stretch_local=stretch, timing_dev_ms=r['timing_dev_ms'],
                                  velocity_z=r['velocity_z'], logdur=math.log2(r['dur_beats']) if r['dur_beats'] else 0.0,
                                  pitch_c=r['pitch'] - 60, staff2=float(r['staff'] == 2), chord=float((r['chord_size'] or 1) > 1),
                                  **{k: float(v) for k, v in p.items()}))
        # 出来事(同じ拍位置に始まる音のまとまり)
        evs = {}
        for r in rows:
            if r.get('status') == 'ok' and r.get('local_tempo_bpm') and not r.get('ornament') and r['beat'] < last_beat - 1e-9:
                evs.setdefault(r['beat'], []).append(r)
        beats = sorted(evs)
        harm = [statistics.mean([x['idyom_harmony_ic'] for x in evs[b] if x.get('idyom_harmony_ic') is not None] or [float('nan')])
                for b in beats]
        ment = [next((x['idyom_melody_entropy'] for x in evs[b] if x.get('idyom_melody_entropy') is not None), None) for b in beats]
        mic = [next((x['idyom_melody_ic'] for x in evs[b] if x.get('idyom_melody_ic') is not None), None) for b in beats]
        h_s, e_s, m_s = ip.tricube_mean(beats, harm), ip.tricube_mean(beats, ment), ip.tricube_mean(beats, mic)
        for k, b in enumerate(beats):
            r0 = evs[b][0]
            p = {}
            for x in evs[b]:
                for kk, v in d['pos'][x['note_id']].items():
                    p[kk] = p.get(kk, False) or v
            events.append(dict(performance=perf, piece=piece, beat=b, cluster=f'{piece}:{int(r0["bar"])}',
                               tempo_rel=100 * math.log(r0['local_tempo_bpm'] / med_tempo),
                               harmony_ic_s=None if math.isnan(h_s[k]) else float(h_s[k]),
                               melody_entropy_s=None if math.isnan(e_s[k]) else float(e_s[k]),
                               melody_ic_s=None if math.isnan(m_s[k]) else float(m_s[k]),
                               logdur=math.log2(min(x['dur_beats'] for x in evs[b]) or 1),
                               **{kk: float(v) for kk, v in p.items()}))
    return notes, events


POS_NOTE = ['arrival', 'pre_cad', 'phrase_head', 'bar_head', 'beat_head', 'logdur', 'last2']
VEL_EXTRA = ['pitch_c', 'staff2', 'chord']
POS_EVENT = POS_NOTE + ['near_cad', 'near_head']


def robust(data, y, xs, label):
    """全体・1 曲抜き・曲ごとの係数(x の最初の列)"""
    res = dict(label=label, y=y, x=xs[0], controls=xs[1:], all=ip.fit(data, y, xs))
    if res['all'] is None:
        return res
    loo, per = {}, {}
    for piece in PIECES:
        r = ip.fit([d for d in data if d['piece'] != piece], y, xs)
        if r:
            loo[piece] = r['coef']
        r = ip.fit([d for d in data if d['piece'] == piece], y, xs)
        if r:
            per[piece] = dict(coef=r['coef'], lo=r['lo'], hi=r['hi'], n=r['n'])
    res.update(loo=loo, per_piece=per)
    vals = [d[xs[0]] for d in data if d.get(xs[0]) is not None and d.get(y) is not None]
    res['x_sd'] = float(np.std(vals)) if vals else None
    return res


def cmd_regress(a):
    perfs = load(a)
    notes, events = note_data(perfs)
    log(f'解析 1: {len(perfs)} 演奏、線の音 {len(notes)}、出来事 {len(events)}')
    out = []
    for line in ip.LINES:
        dl = [d for d in notes if d['line'] == line]
        for y in ('ioi_stretch_local', 'timing_dev_ms'):
            out.append(robust(dl, y, ['ic'] + POS_NOTE, f'P1 {line}'))
            out.append(robust(dl, y, ['entropy'] + POS_NOTE, f'P1(エントロピー) {line}'))
        out.append(robust([d for d in dl if abs(d['timing_dev_ms']) <= 200], 'timing_dev_ms', ['ic'] + POS_NOTE,
                          f'P1 {line}(|timing_dev| ≤ 200ms)'))
        out.append(robust(dl, 'ioi_stretch_local', ['ic'], f'P1 {line}(位置なし)'))
        out.append(robust(dl, 'velocity_z', ['ic'] + POS_NOTE + VEL_EXTRA, f'P2 {line}'))
        out.append(robust(dl, 'velocity_z', ['entropy'] + POS_NOTE + VEL_EXTRA, f'P2(エントロピー) {line}'))
        out.append(robust(dl, 'velocity_z', ['ic'], f'P2 {line}(位置なし)'))
    out.append(robust(events, 'tempo_rel', ['harmony_ic_s'], 'P3 和声(位置なし)'))
    out.append(robust(events, 'tempo_rel', ['harmony_ic_s'] + POS_EVENT, 'P3 和声(位置あり)'))
    out.append(robust(events, 'tempo_rel', ['melody_entropy_s'] + POS_EVENT, 'P4 旋律のエントロピー'))
    out.append(robust(events, 'tempo_rel', ['melody_ic_s'] + POS_EVENT, 'P4(IC) 旋律の IC'))
    # 記述: 位置ごとの数
    desc = dict(notes={line: len([d for d in notes if d['line'] == line]) for line in ip.LINES}, events=len(events),
                performances=list(perfs), clusters=len({d['cluster'] for d in notes}))
    res = dict(created=datetime.datetime.now().isoformat(timespec='seconds'), desc=desc, models=out)
    jdump(res, os.path.join(a.work, 'regress.json'))
    jdump(res, os.path.join(a.out, 'regress.json'))   # 演奏の分析アプリ(T43)が結果の置き場所から読む
    for r in out:
        x = r['all']
        if x is None:
            log(f'{r["label"]:32s} {r["y"]:18s} データが足りない')
            continue
        sd = r.get('x_sd') or float('nan')
        per = ' '.join(f'{p.replace("bac-", "")}:{v["coef"]:+.2f}' for p, v in r.get('per_piece', {}).items())
        loo = r.get('loo', {})
        log(f'{r["label"]:32s} {r["y"]:18s} {r["x"]:16s} {x["coef"]:+.3f} [{x["lo"]:+.3f}, {x["hi"]:+.3f}] /bit  '
            f'1SD({sd:.2f}) {x["coef"] * sd:+.3f}  n={x["n"]} G={x["clusters"]}  '
            f'1 曲抜き {min(loo.values()):+.3f}〜{max(loo.values()):+.3f}  曲ごと {per}')


# ---- 解析 2・3: 流れと IDyOM

def build_streams(perfs):
    """{(線, 流れ, 演奏): Sequence} と、出来事ごとの情報 {(線, 演奏): [dict]}"""
    seqs, info = {}, {}
    for perf, d in perfs.items():
        fifths, mode, _ = si.score_key(d['xml'])
        for line in ip.LINES:
            evs = ip.line_events(d['rows'], d['lines'][line])
            ss = ip.perf_sequences(evs, perf, keysig=fifths or 0, mode=mode or 0)
            for kind, s in ss.items():
                seqs[(line, kind, perf)] = s
            info[(line, perf)] = [dict(note_id=r['note_id'], beat=r['beat'], **d['pos'][r['note_id']]) for r in evs]
    return seqs, info


def cmd_prepare(a):
    t0 = time.time()
    perfs = load(a)
    seqs, info = build_streams(perfs)
    idy = mi.Idyom(os.path.join(a.work, 'db'))
    idy.init_db()
    sd = os.path.join(a.work, 'streams')
    os.makedirs(sd, exist_ok=True)
    plist = list(perfs)
    datasets, did = {}, 1
    for line in ip.LINES:
        for kind in ip.KINDS:
            # 学習: 抜く曲ごとに、ほかの曲の演奏をまとめたデータセット
            for piece in PIECES:
                train = [seqs[(line, kind, p)] for p in plist if pedb.piece_of(p) != piece]
                key = f'train.{line}.{kind}.{piece}'
                text, tb = mi.to_lisp(train, f'PEDB {key}')
                assert tb == mi.TIMEBASE, tb
                path = os.path.join(sd, f'{key}.lisp')
                with open(path, 'w', encoding='utf-8') as f:
                    f.write(text)
                idy.import_lisp(path, did, f'PEDB {key}')
                datasets[key] = dict(dataset=did, line=line, kind=kind, piece=piece, train=[p for p in plist if pedb.piece_of(p) != piece],
                                     events=sum(len(s.events) for s in train))
                did += 1
            for p in plist:
                s = seqs[(line, kind, p)]
                key = f'test.{line}.{kind}.{p}'
                text, tb = mi.to_lisp([s], f'PEDB {key}')
                assert tb == mi.TIMEBASE, tb
                path = os.path.join(sd, f'{key}.lisp')
                with open(path, 'w', encoding='utf-8') as f:
                    f.write(text)
                idy.import_lisp(path, did, f'PEDB {key}')
                table = [dict(note_ids=list(e.note_ids), pitch=e.pitch, label=e.label) for _, _, e in mi.melody_table([s])]
                jdump(dict(key=key, table=table), os.path.join(sd, f'{key}.map.json'))
                datasets[key] = dict(dataset=did, line=line, kind=kind, performance=p, piece=pedb.piece_of(p), events=len(s.events))
                did += 1
            log(f'取り込んだ: {line} {kind}({time.time() - t0:.0f} 秒)')
    # 段階の分布(記述)
    dist = {}
    for (line, kind, p), s in seqs.items():
        dist.setdefault(f'{line}.{kind}', {})[p] = [e.pitch for e in s.events]
    jdump(dict(created=datetime.datetime.now().isoformat(timespec='seconds'), datasets=datasets, performances=plist,
               info={f'{line}|{p}': v for (line, p), v in info.items()}, codes=dist,
               bins=dict(ratio_steps=ip.RATIO_STEPS, ratio_clip=ip.RATIO_CLIP, vel_width=ip.VEL_WIDTH,
                         timing_width_ms=ip.TIMING_WIDTH_MS, level_clip=ip.LEVEL_CLIP)),
          os.path.join(a.work, 'prepare.json'))
    log(f'データセット {len(datasets)}、{time.time() - t0:.0f} 秒')


def source_of(kind):
    return ip.PITCH_SOURCE if kind.startswith('pitch') else ip.CODE_SOURCE


def cmd_run(a):
    prep = jload(os.path.join(a.work, 'prepare.json'))
    idy = mi.Idyom(os.path.join(a.work, 'db'))
    rd = os.path.join(a.work, 'results')
    os.makedirs(rd, exist_ok=True)
    only = set(a.only.split(',')) if a.only else None
    todo = []
    for key, d in prep['datasets'].items():
        if not key.startswith('test.') or (only and d['kind'] not in only):
            continue
        for m in a.models.split(','):
            todo.append((key, d, m))
    t_all = time.time()
    for i, (key, d, m) in enumerate(todo, 1):
        dest = os.path.join(rd, f'{key}.{m}.json')
        if os.path.exists(dest) and not a.force:
            continue
        t0 = time.time()
        train = prep['datasets'][f'train.{d["line"]}.{d["kind"]}.{d["piece"]}']['dataset']
        r = idy.analyse(d['dataset'], os.path.join(a.work, 'out'), source=source_of(d['kind']), models=m, k=1,
                        pretraining=None if m == 'stm' else f'({train})', fold_cache='nil')
        out = mi.read_output(r['path'], columns=('ic', 'entropy'))
        mp = jload(os.path.join(a.work, 'streams', f'{key}.map.json'))
        rows = mi.attach([(1, k, x) for k, x in enumerate(mp['table'], 1)], out)
        jdump(dict(key=key, model=m, source=source_of(d['kind']), train_dataset=train, mean_ic=float(r['mean_ic']),
                   rows=[dict(x, ic=v['ic'], entropy=v['entropy']) for _, _, x, v in rows]), dest)
        os.remove(r['path'])
        el = time.time() - t_all
        log(f'[{i}/{len(todo)}] {key} {m}: 平均の IC {float(r["mean_ic"]):.3f}({time.time() - t0:.1f} 秒、経過 {el / 60:.1f} 分)')


def cmd_write(a):
    prep = jload(os.path.join(a.work, 'prepare.json'))
    version = mi.Idyom(os.path.join(a.work, 'db')).version()
    os.makedirs(a.out, exist_ok=True)
    n = 0
    desc = dict(
        rhythm_score='発音間隔の比の段階(楽譜の時刻。round(8 × log2(直前の間隔 ÷ その前の間隔))、±16 で頭打ち)を cpitch に入れた符号(1 は比なし、段階 b は b + 18)',
        rhythm_perf='発音間隔の比の段階(演奏の時刻(秒)。段階の決め方は rhythm_score と同じ)を cpitch に入れた符号',
        pitch_score='音高(楽譜の音高)を cpitch に、発音間隔の比の段階(楽譜の時刻)の符号を dur に入れた(onset は等間隔)',
        pitch_perf='音高(楽譜の音高)を cpitch に、発音間隔の比の段階(演奏の時刻)の符号を dur に入れた(onset は等間隔)',
        velocity='velocity_z の段階(round(z ÷ 0.5)、±5 で頭打ち)を cpitch に入れた符号(段階 b は b + 6)',
        timing='timing_dev_ms の段階(round(ms ÷ 20)、±5 で頭打ち)を cpitch に入れた符号(段階 b は b + 6)')
    for key, d in prep['datasets'].items():
        if not key.startswith('test.'):
            continue
        tr = prep['datasets'][f'train.{d["line"]}.{d["kind"]}.{d["piece"]}']
        for m in MODELS:
            p = os.path.join(a.work, 'results', f'{key}.{m}.json')
            if not os.path.exists(p):
                continue
            res = jload(p)
            info = prep['info'][f'{d["line"]}|{d["performance"]}']
            beat = {x['note_id']: x['beat'] for x in info}
            meta = {
                '演奏': f'{d["performance"]}(PEDB。人手の match から作った note_table の status ok の音)',
                '流れ': f'{d["line"]}_{d["kind"]}(線は T54 の既定 voice の線)',
                '符号': desc[d['kind']],
                '予測する観点(target)': '(cpitch)',
                '使う観点(source)': source_of(d['kind']),
                'モデル': m,
                'IDyOM': f'{version}(オリジナル、SBCL。idyom-bridge の lisp/)',
                '学習データ': ('なし(STM はこの演奏の中だけで学ぶ)' if m == 'stm' else
                          f'PEDB のバッハのほかの 4 曲の演奏 {len(tr["train"])}(1 曲抜き。同じ曲の別の演奏は入れない): ' + ' '.join(tr['train'])),
                '分割': 'なし(この演奏だけのデータセットを k=1 で解析。演奏ごとに別のデータセット)',
                '時刻': 'onset は楽譜の位置(四分音符、楽譜の頭が 0)。dur は 0(出来事の長さは使わない)',
                '作成': datetime.datetime.now().isoformat(timespec='seconds'),
            }
            rows = []
            for k, r in enumerate(res['rows'], 1):
                nid = r['note_ids'][0]
                rows.append(dict(event=k, onset=beat.get(nid), dur=0, pitch=r['pitch'], label=r['label'], note_ids=tuple(r['note_ids']),
                                 new_ids=tuple(r['note_ids']), phrase=0, ic=r['ic'], entropy=r['entropy'],
                                 probability=2 ** -r['ic'] if r['ic'] is not None else None))
            mi.write_result(os.path.join(a.out, f'{d["performance"]}.{d["line"]}_{d["kind"]}_{m}.tsv'), rows, meta)
            n += 1
    log(f'{n} の結果のファイルを書いた: {a.out}')


def unigram_ic(codes, train_codes, alphabet):
    """順序なしの基準: train_codes の出現の割合(ラプラスの補正、アルファベット alphabet)で codes を符号化したときの平均の情報量(bit)"""
    from collections import Counter
    c = Counter(train_codes)
    n = len(train_codes)
    return statistics.mean(-math.log2((c[x] + 1) / (n + len(alphabet))) for x in codes)


def self_entropy(codes):
    """その演奏自身の段階の割合の情報量(エントロピー、bit)"""
    from collections import Counter
    c = Counter(codes)
    n = len(codes)
    return -sum(v / n * math.log2(v / n) for v in c.values())


POS_KEYS = ('arrival', 'pre_cad', 'phrase_head', 'bar_head', 'beat_head')


def cmd_summary(a):
    prep = jload(os.path.join(a.work, 'prepare.json'))
    res = {}
    for key, d in prep['datasets'].items():
        if not key.startswith('test.'):
            continue
        for m in MODELS:
            p = os.path.join(a.work, 'results', f'{key}.{m}.json')
            if os.path.exists(p):
                res[(d['line'], d['kind'], d['performance'], m)] = jload(p)['rows']
    perfs = prep['performances']
    out = dict(per_perf={}, pieces={}, positions={}, baselines={}, delta={})

    def piece_mean(vals):
        """{演奏: 値} -> 演奏 -> 曲の平均と、曲ごとの値"""
        by = {}
        for p, v in vals.items():
            if v is not None and not (isinstance(v, float) and math.isnan(v)):
                by.setdefault(pedb.piece_of(p), []).append(v)
        per = {k: statistics.mean(v) for k, v in by.items()}
        return (statistics.mean(per.values()) if per else None), per

    # 平均の IC(比なしの出来事は rhythm・pitch で除く)
    for line in ip.LINES:
        for kind in ip.KINDS:
            for m in MODELS:
                vals = {}
                for p in perfs:
                    rows = res.get((line, kind, p, m))
                    if not rows:
                        continue
                    keep = [r['ic'] for r in rows if not (kind.startswith(('rhythm', 'pitch')) and r['label'] == '')]
                    vals[p] = statistics.mean(keep)
                mean, per = piece_mean(vals)
                out['per_perf'][f'{line}.{kind}.{m}'] = vals
                out['pieces'][f'{line}.{kind}.{m}'] = dict(mean=mean, per_piece=per)
    # 解析 2: 演奏 − 楽譜 の差(出来事ごと)と位置ごと
    for line in ip.LINES:
        for base in ('rhythm', 'pitch'):
            for m in MODELS:
                pos_acc = {}
                dvals = {}
                for p in perfs:
                    rs, rp = res.get((line, f'{base}_score', p, m)), res.get((line, f'{base}_perf', p, m))
                    if not rs or not rp:
                        continue
                    info = {x['note_id']: x for x in prep['info'][f'{line}|{p}']}
                    ds = []
                    pos_p = {}
                    for a_, b_ in zip(rs, rp):
                        assert a_['note_ids'] == b_['note_ids']
                        if a_['label'] == '' and b_['label'] == '':
                            continue
                        dlt = b_['ic'] - a_['ic']
                        ds.append(dlt)
                        x = info[a_['note_ids'][0]]
                        keys = [k for k in POS_KEYS if x.get(k)] or ['other']
                        if not any(x.get(k) for k in ('arrival', 'phrase_head')):
                            keys.append('not_boundary')
                        for k in keys:
                            pos_p.setdefault(k, []).append((dlt, a_['ic'], b_['ic']))
                    dvals[p] = statistics.mean(ds)
                    for k, v in pos_p.items():
                        pos_acc.setdefault(k, {})[p] = v
                mean, per = piece_mean(dvals)
                pos_sum = {}
                for k, byp in pos_acc.items():
                    pm, pp = piece_mean({p: statistics.mean(x[0] for x in v) for p, v in byp.items()})
                    pos_sum[k] = dict(delta=pm, per_piece=pp, n=sum(len(v) for v in byp.values()),
                                      score_ic=statistics.mean(x[1] for v in byp.values() for x in v),
                                      perf_ic=statistics.mean(x[2] for v in byp.values() for x in v))
                out['delta'][f'{line}.{base}.{m}'] = dict(mean=mean, per_piece=per, positions=pos_sum)
    # 解析 3: 順序なしの基準
    for line in ip.LINES:
        for kind in ('velocity', 'timing', 'rhythm_perf', 'rhythm_score'):
            alph = list(range(1, 2 * ip.LEVEL_CLIP + 2)) if kind in ('velocity', 'timing') else list(range(1, 2 * ip.RATIO_CLIP + 3))
            self_v, uni_v = {}, {}
            for p in perfs:
                codes = prep['codes'][f'{line}.{kind}'][p]
                if kind.startswith('rhythm'):
                    codes = [c for c in codes if c != ip.NO_RATIO]
                train = [c for q in perfs if pedb.piece_of(q) != pedb.piece_of(p) for c in prep['codes'][f'{line}.{kind}'][q]
                         if not (kind.startswith('rhythm') and c == ip.NO_RATIO)]
                self_v[p] = self_entropy(codes)
                uni_v[p] = unigram_ic(codes, train, alph)
            out['baselines'][f'{line}.{kind}'] = dict(self=piece_mean(self_v), train_unigram=piece_mean(uni_v),
                                                      uniform=math.log2(len(alph)))
    # 段階の分布(記述): 演奏の比が楽譜の比と同じ段階の割合
    agree = {}
    for line in ip.LINES:
        v = {}
        for p in perfs:
            s, q = prep['codes'][f'{line}.rhythm_score'][p], prep['codes'][f'{line}.rhythm_perf'][p]
            pairs = [(x, y) for x, y in zip(s, q) if x != ip.NO_RATIO]
            v[p] = dict(same=sum(x == y for x, y in pairs) / len(pairs),
                        within1=sum(abs(x - y) <= 1 for x, y in pairs) / len(pairs),
                        score_symbols=len(set(x for x, _ in pairs)), perf_symbols=len(set(y for _, y in pairs)))
        agree[line] = v
    out['rhythm_agreement'] = agree
    jdump(out, os.path.join(a.work, 'summary.json'))
    # 表示
    for k, v in out['pieces'].items():
        if v['mean'] is not None:
            log(f'平均の IC {k:28s} {v["mean"]:.3f}  ' + ' '.join(f'{p.replace("bac-", "")}:{x:.2f}' for p, x in v['per_piece'].items()))
    for k, v in out['delta'].items():
        if v['mean'] is None:
            continue
        log(f'演奏 − 楽譜 {k:22s} {v["mean"]:+.3f}  ' + ' '.join(f'{p.replace("bac-", "")}:{x:+.2f}' for p, x in v['per_piece'].items()))
        for pk, pv in v['positions'].items():
            log(f'    {pk:14s} Δ {pv["delta"]:+.3f}(n={pv["n"]}、楽譜 {pv["score_ic"]:.2f} -> 演奏 {pv["perf_ic"]:.2f})  '
                + ' '.join(f'{p.replace("bac-", "")}:{x:+.2f}' for p, x in pv['per_piece'].items()))
    for k, v in out['baselines'].items():
        log(f'基準 {k:22s} 自分の割合 {v["self"][0]:.3f}・学習の割合 {v["train_unigram"][0]:.3f}・一様 {v["uniform"]:.3f}')
    for line, v in agree.items():
        log(f'リズムの段階の一致 {line}: 同じ {statistics.mean(x["same"] for x in v.values()):.2f}・±1 {statistics.mean(x["within1"] for x in v.values()):.2f}')


def main():
    ap = argparse.ArgumentParser(description='IDyOM を演奏に当てはめる(T52)')
    ap.add_argument('--data', default=None, help='PEDB の場所(既定は環境変数 PEDB_DIR かリポジトリ直下の data)')
    ap.add_argument('--tables', default=DEFAULT_TABLES, help='note_table の CSV のフォルダ')
    ap.add_argument('--work', default=DEFAULT_WORK)
    ap.add_argument('--out', default=DEFAULT_OUT)
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('regress')
    sub.add_parser('prepare')
    p = sub.add_parser('run')
    p.add_argument('--models', default=','.join(MODELS))
    p.add_argument('--only', default='', help='この流れだけ(例 rhythm_perf,velocity)')
    p.add_argument('--force', action='store_true', help='すでにある結果も解析し直す')
    sub.add_parser('write')
    sub.add_parser('summary')
    a = ap.parse_args()
    a.data = pedb.data_dir(a.data)
    dict(regress=cmd_regress, prepare=cmd_prepare, run=cmd_run, write=cmd_write, summary=cmd_summary)[a.cmd](a)


if __name__ == '__main__':
    main()
