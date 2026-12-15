#!/usr/bin/env python3
"""コラール集 BCMCL の IDyOM の解析(T48・T49)

IDyOM(オリジナルの 1.8、SBCL)を idyom-bridge(../idyom-bridge)の lisp/run.sh で動かす。入れ方は docs/score_analysis/idyom.md(idyom-bridge の docs/setup.md)。
作業のフォルダ(--work)に、分け方ごとのデータベースと IDyOM の作業のフォルダを作る(既定のデータベース output/idyom/idyom.sqlite は使わない):
    <work>/streams/<流れ>.lisp        IDyOM の入力(:lisp)
    <work>/streams/<流れ>.map.json    対応表(曲の番号・出来事の番号 -> 音符 ID など)
    <work>/prepare.json               曲・流れごとの出来事の数・除いた音・切り口の照合・組・分割
    <work>/<分け方>/                  データベース(idyom.sqlite)と data/resampling・data/models。分け方は
                                      grouped(同じ旋律・a/b の版を同じ分割に入れる 10 分割)/ idyom(IDyOM が自分で作る乱数の 10 分割。組を守らない)
    <work>/runs.tsv                   解析ごとの平均の IC・エントロピー(交差検証の比較表のもと)

使い方:
    python3 scripts/score/idyom_analyze.py prepare [--bcmcl BCMCL] [--work W]          # 流れを作り、取り込み、分け方を書く(T48)
    python3 scripts/score/idyom_analyze.py run --stream melody --source "(cpitch)" --models stm,ltm,both+ [--scheme grouped,idyom]
    python3 scripts/score/idyom_analyze.py select --stream melody --basis "(cpitch cpint contour cpintfref)" [--scheme grouped] [--workers N] [--serial]
        (候補の評価を別の SBCL で並べる。既定は CPU の数と主記憶から。--serial は T49 の select.lisp。T58。docs/score_analysis/idyom.md 4.2)
    python3 scripts/score/idyom_analyze.py write --stream melody --source "(cpitch)" --models both+ [--out output/score_analysis/idyom/bcmcl]
    python3 scripts/score/idyom_analyze.py summary [--out ...]                          # 曲集の見通し(位置ごとの IC など)
流れ: melody(ソプラノ)・bass(バス)・harmony(4 声の切り口。IDyOM の :texture :harmony、h-cpitch)・
      harmony_pcset(切り口を音高クラスの集合にして整数で渡したもの)・chord_a〜chord_d(BCMCL の和音名。整数で渡す)・
      harmony_pcset_rel・chord_d_rel(集合・和音名の根音を調の主音からの半音数にしたもの)
結果(write): <out>/<楽譜のファイル名(Algorithm_D の、拡張子なし)>.<流れ>.tsv。music_io.idyom.write_result の形(頭に設定・版・学習データ・分割)。
      各コラールの値は、そのコラールを含まない分割で学習したモデルの予測(交差検証の予測をそのまま使う)

設定を選ぶのに PEDB は使わない(docs/development/evaluation_policy.md)。BCMCL・IDyOM・PEDB のデータはリポジトリに入れない。
"""
import argparse
import datetime
import json
import os
import statistics
import sys
import time
from fractions import Fraction

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))

from music_io import idyom as mi  # noqa: E402
from music_io import idyom_select  # noqa: E402
from music_io import bcmcl as bcmcl_io  # noqa: E402
from score_analysis import idyom as si  # noqa: E402

DEFAULT_WORK = os.path.join(ROOT, 'output', 'idyom', 'bcmcl')
DEFAULT_OUT = os.path.join(ROOT, 'output', 'score_analysis', 'idyom', 'bcmcl')
DATASETS = dict(melody=1, bass=2, harmony=3, harmony_pcset=4, chord_a=5, chord_b=6, chord_c=7, chord_d=8,
                harmony_pcset_rel=9, chord_d_rel=10)
HARMONY_TEXTURE = {'harmony'}
SCHEMES = ('grouped', 'idyom')
K = 10


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def jdump(obj, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + '.part', 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(path + '.part', path)


def jload(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def fr(x):
    return float(x) if isinstance(x, Fraction) else x


# ---- prepare(T48)

def build(bcmcl):
    files = {a: si.bcmcl_files(bcmcl, a) for a in si.CHORD_ALGORITHMS}
    names = list(files['D'])
    for a in si.CHORD_ALGORITHMS:
        if list(files[a]) != names:
            raise SystemExit(f'Algorithm_{a} の曲が Algorithm_D と違う')
    pieces = {}
    for n in names:
        pieces[n] = si.chorale(files['D'][n], {a: files[a][n] for a in si.CHORD_ALGORITHMS})
        pieces[n]['path'] = files['D'][n]
    return names, pieces


def pcset_sequences(names, pieces):
    """4 声の切り口を音高クラスの集合にし、整数(1 から、集合の名前の順)にした単旋律の列"""
    seqs, labels = [], {}
    for n in names:
        s = pieces[n]['streams']['harmony']
        evs = []
        for sl in mi.harmony_slices(s):
            pcs = tuple(sorted({p % 12 for p in sl.pitches}))
            lab = '-'.join(map(str, pcs))
            labels[lab] = None
            evs.append(mi.Event(onset=sl.onset, dur=sl.dur, pitch=0, note_ids=sl.note_ids, label=lab))
        for e, ph in zip(evs, si.phrase_marks([e.onset for e in evs], pieces[n]['streams']['melody'])):
            e.phrase = ph
        seqs.append(mi.Sequence(name=n, events=evs, keysig=s.keysig, mode=s.mode, barlength=s.barlength, pulses=s.pulses))
    code = {lab: k for k, lab in enumerate(sorted(labels), 1)}
    for s in seqs:
        for e in s.events:
            e.pitch = code[e.label]
    return seqs, code


def cmd_prepare(a):
    t0 = time.time()
    a.bcmcl = bcmcl_io.data_dir(a.bcmcl)  # なければ確かめた版を初回だけ落とす
    names, pieces = build(a.bcmcl)
    log(f'BCMCL: {len(names)} 曲を読んだ({time.time() - t0:.1f} 秒)')
    streams = {st: [pieces[n]['streams'][st] for n in names] for st in ('melody', 'bass', 'harmony', 'chord_a', 'chord_b', 'chord_c', 'chord_d')}
    codes = {}
    streams['harmony_pcset'], codes['harmony_pcset'] = pcset_sequences(names, pieces)
    streams['harmony_pcset_rel'] = [si.relative_stream(s, 'pcset') for s in streams['harmony_pcset']]
    streams['chord_d_rel'] = [si.relative_stream(s, 'chord') for s in streams['chord_d']]
    for st in ('chord_a', 'chord_b', 'chord_c', 'chord_d', 'harmony_pcset_rel', 'chord_d_rel'):
        codes[st] = si.chord_codes(streams[st])
    only = set(a.only.split(',')) if a.only else set(DATASETS)
    # 組と分割
    sop = {n: [e.pitch for e in pieces[n]['streams']['melody'].events] for n in names}
    groups = si.make_groups(sop)
    folds = si.group_folds(names, groups, K)
    sd = os.path.join(a.work, 'streams')
    os.makedirs(sd, exist_ok=True)
    counts = {}
    for st, seqs in streams.items():
        if st not in only:
            continue
        text, tb = mi.to_lisp(seqs, f'BCMCL {st}')
        with open(os.path.join(sd, f'{st}.lisp'), 'w', encoding='utf-8') as f:
            f.write(text)
        if st in HARMONY_TEXTURE:
            table = []
            for ci, s in enumerate(seqs, 1):
                sls = mi.harmony_slices(s)
                marks = si.phrase_marks([sl.onset for sl in sls], pieces[names[ci - 1]]['streams']['melody'])
                table += [(ci, ei, dict(onset=fr(sl.onset), dur=fr(sl.dur), label='_'.join(map(str, sl.pitches)),
                                        note_ids=list(sl.note_ids), new_ids=list(sl.new_ids), phrase=ph))
                          for ei, (sl, ph) in enumerate(zip(sls, marks), 1)]
        else:
            table = [(ci, ei, dict(onset=fr(e.onset), dur=fr(e.dur), pitch=e.pitch, label=e.label, note_ids=list(e.note_ids),
                                   new_ids=list(e.note_ids), phrase=e.phrase))
                     for ci, ei, e in mi.melody_table(seqs)]
        jdump(dict(stream=st, timebase=tb, names=names, codes=codes.get(st), table=table), os.path.join(sd, f'{st}.map.json'))
        per = {}
        for ci, ei, _ in table:
            per[names[ci - 1]] = per.get(names[ci - 1], 0) + 1
        counts[st] = dict(events=len(table), per_piece_min=min(per.values()), per_piece_max=max(per.values()),
                          pieces=len(per), alphabet=len(codes[st]) if st in codes else None)
        log(f'  {st}: 出来事 {len(table)}(曲ごと {counts[st]["per_piece_min"]}〜{counts[st]["per_piece_max"]})')
    info = {n: {k: (fr(v) if isinstance(v, Fraction) else v) for k, v in pieces[n]['info'].items()} for n in names}
    prep = dict(created=datetime.datetime.now().isoformat(timespec='seconds'), bcmcl=os.path.abspath(a.bcmcl),
                names=names, files={n: os.path.basename(pieces[n]['path']) for n in names},
                names_sha1=mi.list_sha1(names), counts=counts, groups=groups, folds=folds, info=info,
                totals=dict(grace=sum(i['grace'] for i in info.values()), dropped=sum(i['dropped'] for i in info.values()),
                            slices_same=sum(i['slices_same'] for i in info.values()),
                            slices_all_parts_same=sum(i['slices_all_parts_same'] for i in info.values()),
                            minor=sum(i['mode'] == 9 for i in info.values()),
                            mode_rules={r: sum(i['mode_rule'] == r for i in info.values()) for r in {i['mode_rule'] for i in info.values()}},
                            melody_fermatas=sum(i['melody_fermatas'] for i in info.values())))
    if a.only and os.path.exists(os.path.join(a.work, 'prepare.json')):
        old = jload(os.path.join(a.work, 'prepare.json'))
        old['counts'].update(counts)
        counts = prep['counts'] = old['counts']
    jdump(prep, os.path.join(a.work, 'prepare.json'))
    log(f'組 {len(groups)}(2 曲以上 {sum(len(g) > 1 for g in groups)})、分割の曲の数 {[len(f) for f in folds]}')
    # 取り込みと分け方
    for scheme in SCHEMES:
        idy = mi.Idyom(os.path.join(a.work, scheme))
        if not a.only:
            idy.init_db()
        for st, did in DATASETS.items():
            if st not in only:
                continue
            r = idy.import_lisp(os.path.join(sd, f'{st}.lisp'), did, f'BCMCL {st}')
            log(f'  [{scheme}] 取り込んだ {st}: {r}')
        rdir = os.path.join(a.work, scheme, 'data', 'resampling')
        for st, did in DATASETS.items():
            if st not in only:
                continue
            p = os.path.join(rdir, f'{did}-{K}.resample')
            for q in (p, p + '.gz'):
                if os.path.exists(q):
                    os.remove(q)
            if scheme == 'grouped':
                mi.write_resampling(p, folds, len(names))
    log(f'準備を終えた({time.time() - t0:.1f} 秒)')


# ---- run / select(T49)

def runs_path(work):
    return os.path.join(work, 'runs.tsv')


RUN_COLS = ('time', 'scheme', 'stream', 'target', 'source', 'models', 'events', 'mean_ic', 'mean_entropy', 'composition_mean_ic',
            'predict_seconds', 'seconds', 'path')


def record_run(work, row):
    p = runs_path(work)
    new = not os.path.exists(p)
    with open(p, 'a', encoding='utf-8') as f:
        if new:
            f.write('\t'.join(RUN_COLS) + '\n')
        f.write('\t'.join(str(row.get(c, '')) for c in RUN_COLS) + '\n')


def target_of(stream):
    return '(h-cpitch)' if stream in HARMONY_TEXTURE else '(cpitch)'


def analyse(work, scheme, stream, source, models, extra=None):
    idy = mi.Idyom(os.path.join(work, scheme))
    out = os.path.join(work, scheme, 'out')
    target = target_of(stream)
    t0 = time.time()
    r = idy.analyse(DATASETS[stream], out, target=target, source=source, models=models, k=K,
                    texture='harmony' if stream in HARMONY_TEXTURE else 'melody', fold_cache='t', **(extra or {}))
    row = dict(time=datetime.datetime.now().isoformat(timespec='seconds'), scheme=scheme, stream=stream, target=target,
               source=source, models=models, events=r.get('events'), mean_ic=r.get('mean_ic'), mean_entropy=r.get('mean_entropy'),
               composition_mean_ic=r.get('composition_mean_ic'), predict_seconds=r.get('predict_seconds'),
               seconds=f'{time.time() - t0:.1f}', path=r.get('path'))
    record_run(work, row)
    log(f'[{scheme}] {stream} {source} {models}: 曲ごとの平均の IC {row["composition_mean_ic"]}(出来事の平均 {row["mean_ic"]})、'
        f'エントロピー {row["mean_entropy"]}、{row["seconds"]} 秒')
    return row


def cmd_run(a):
    for scheme in a.scheme.split(','):
        for m in a.models.split(','):
            analyse(a.work, scheme, a.stream, a.source, m)


def cmd_select(a):
    """観点の自動選択。既定は候補の評価を並べて動かす(T58。music_io.idyom_select)。--serial は T49 の select.lisp(IDyOM の関数をそのまま 1 本で)"""
    for scheme in a.scheme.split(','):
        t0 = time.time()
        target = target_of(a.stream)
        if a.serial:
            idy = mi.Idyom(os.path.join(a.work, scheme), log=None)
            res = idy.run('select', id=DATASETS[a.stream], target=target, basis=a.basis, models=a.models, k=K,
                          max_links=a.max_links)
            sel = [x for x in res if x['kind'] == 'selected'][-1]
            source, mean_ic, mode = sel['source'], sel['mean_ic'], 'select.lisp'
        else:
            idy = mi.Idyom(os.path.join(a.work, scheme), heap_mb=a.heap_mb)
            res = idyom_select.select(idy, DATASETS[a.stream], target=target, basis=a.basis, models=a.models, k=K,
                                      max_links=a.max_links, workers=a.workers, log=log if a.verbose else None)
            source, mean_ic, mode = res['source'], res['mean_ic'], f'並べた {res["workers"]} 本'
            log(f'評価した系 {len(res["evaluated"])}')
        row = dict(time=datetime.datetime.now().isoformat(timespec='seconds'), scheme=scheme, stream=a.stream,
                   target=target, source=source, models=a.models + ' (選択)', composition_mean_ic=mean_ic,
                   seconds=f'{time.time() - t0:.1f}', path=f'basis={a.basis} max-links={a.max_links} {mode}')
        record_run(a.work, row)
        log(f'[{scheme}] {a.stream}: 選んだ観点 {source}、曲ごとの平均の IC {mean_ic}、{row["seconds"]} 秒({mode})')


# ---- write(T49)

def cmd_write(a):
    prep = jload(os.path.join(a.work, 'prepare.json'))
    names = prep['names']
    m = jload(os.path.join(a.work, 'streams', f'{a.stream}.map.json'))
    row = analyse(a.work, 'grouped', a.stream, a.source, a.models)
    out = mi.read_output(row['path'], columns=('ic', 'entropy'))
    table = [(ci, ei, d) for ci, ei, d in m['table']]
    rows = mi.attach(table, out)
    idy = mi.Idyom(os.path.join(a.work, 'grouped'))
    fold_of = {i: k for k, f in enumerate(prep['folds']) for i in f}
    by_piece = {}
    for ci, ei, d, v in rows:
        by_piece.setdefault(ci, []).append((ei, d, v))
    os.makedirs(a.out, exist_ok=True)
    version = idy.version()
    for ci, evs in by_piece.items():
        n = names[ci - 1]
        info = prep['info'][n]
        fold = fold_of[ci - 1]
        train = [names[i] for i in range(len(names)) if fold_of[i] != fold]
        meta = {
            '楽譜': prep['files'][n] + '(BCMCL v1.0 の Algorithm_D。CC BY 4.0)',
            '流れ': a.stream,
            '予測する観点(target)': target_of(a.stream),
            '使う観点(source)': a.source,
            'モデル': a.models,
            'IDyOM': f'{version}(オリジナル、SBCL。idyom-bridge の lisp/)',
            '学習データ': f'BCMCL {len(names)} 曲のうち、この曲を含まない分割の {len(train)} 曲(曲名の並びの SHA-1 {mi.list_sha1(train)})。'
                      f'全曲の並びの SHA-1 {prep["names_sha1"]}',
            '分割': f'組を守る 10 分割の {fold + 1} 番目(同じ旋律・a/b の版を同じ分割に。score_analysis/idyom.py の make_groups・group_folds)',
            '時刻': f'onset・dur は四分音符の数。楽譜の頭が 0(弱起の空白 {info["pickup"]} は引いてある)',
            '調': f'調号 {info["fifths"]}・{"短調" if info["mode"] == 9 else "長調"}({info["mode_rule"]}で仮に決めた)',
            'phrase': '1 句の頭・-1 句の終わり(ソプラノのフェルマータ)・0 なし',
            '作成': datetime.datetime.now().isoformat(timespec='seconds'),
        }
        if m.get('codes'):
            meta['符号'] = '和音名・集合を整数にして cpitch に入れた(pitch の列が符号、label が元の名前)'
        res = []
        for ei, d, v in evs:
            ic = v['ic']
            res.append(dict(event=ei, onset=d['onset'] - info['pickup'], dur=d['dur'], pitch=d.get('pitch', ''), label=d.get('label', ''),
                            note_ids=d['note_ids'], new_ids=d['new_ids'], phrase=d.get('phrase', 0), ic=ic, entropy=v['entropy'],
                            probability=2 ** -ic if ic is not None else None))
        stem = os.path.splitext(prep['files'][n])[0]
        mi.write_result(os.path.join(a.out, f'{stem}.{a.stream}.tsv'), res, meta)
    log(f'{len(by_piece)} 曲の結果を書いた: {a.out}/*.{a.stream}.tsv')


# ---- summary(T49)

def _mean(xs):
    xs = [x for x in xs if x is not None]
    return (sum(xs) / len(xs), len(xs)) if xs else (None, 0)


def cmd_summary(a):
    prep = jload(os.path.join(a.work, 'prepare.json'))
    names = prep['names']
    stems = {n: os.path.splitext(prep['files'][n])[0] for n in names}
    streams = [s for s in DATASETS if all(os.path.exists(os.path.join(a.out, f'{stems[n]}.{s}.tsv')) for n in names)]
    res = {}
    for st in streams:
        per_piece, pos = [], {}
        for n in names:
            meta, rows = mi.read_result(os.path.join(a.out, f'{stems[n]}.{st}.tsv'))
            info = prep['info'][n]
            bar = info['barlength']
            ic = [r['ic'] for r in rows]
            per_piece.append((n, statistics.mean(ic), statistics.mean(r['entropy'] for r in rows), len(rows)))
            for k, r in enumerate(rows):
                ph = int(r.get('phrase') or 0)
                beat = (r['onset'] + info['pickup']) % bar
                keys = ['すべて']
                if k == 0:
                    keys.append('曲の最初')
                elif ph == 1:
                    keys.append('句の頭(フェルマータの次)')
                if ph == -1:
                    keys.append('句の終わり(フェルマータ)')
                if k + 1 < len(rows) and int(rows[k + 1].get('phrase') or 0) == -1:
                    keys.append('フェルマータの 1 つ前')
                if k == len(rows) - 1:
                    keys.append('曲の最後')
                keys.append('小節の頭' if abs(beat) < 1e-9 else ('拍の頭(小節の頭以外)' if abs(beat - round(beat)) < 1e-9 else '拍の裏'))
                for key in keys:
                    pos.setdefault(key, []).append((r['ic'], r['entropy']))
        res[st] = dict(
            pieces=len(per_piece),
            composition_mean_ic=statistics.mean(x[1] for x in per_piece),
            composition_mean_entropy=statistics.mean(x[2] for x in per_piece),
            piece_ic_min=min(per_piece, key=lambda x: x[1])[:2], piece_ic_max=max(per_piece, key=lambda x: x[1])[:2],
            piece_ic_sd=statistics.pstdev(x[1] for x in per_piece),
            positions={k: dict(n=len(v), ic=statistics.mean(x[0] for x in v), entropy=statistics.mean(x[1] for x in v))
                       for k, v in pos.items()},
            per_piece={x[0]: dict(ic=x[1], entropy=x[2], events=x[3]) for x in per_piece})
        log(f'{st}: 曲ごとの平均の IC {res[st]["composition_mean_ic"]:.3f}・エントロピー {res[st]["composition_mean_entropy"]:.3f}')
        for k, v in res[st]['positions'].items():
            log(f'    {k}: {v["n"]} 個、IC {v["ic"]:.3f}・エントロピー {v["entropy"]:.3f}')
    # 和音名の算法による違い: すべての算法に和音名のある位置(曲・時刻)だけで比べる
    chords = [st for st in streams if st.startswith('chord_') and not st.endswith('_rel')]
    if len(chords) > 1:
        by = {}
        for st in chords:
            for n in names:
                _, rows = mi.read_result(os.path.join(a.out, f'{stems[n]}.{st}.tsv'))
                for r in rows:
                    by.setdefault((n, r['onset']), {})[st] = (r['ic'], r['label'])
        common = [v for v in by.values() if len(v) == len(chords)]
        res['chord_common'] = dict(
            positions=len(common),
            ic={st: statistics.mean(v[st][0] for v in common) for st in chords},
            same_label={f'{x}={y}': sum(v[x][1] == v[y][1] for v in common) / len(common)
                        for i, x in enumerate(chords) for y in chords[i + 1:]})
        log(f'和音名の算法(すべてに和音名のある {len(common)} の位置): ' +
            '、'.join(f'{st} {v:.3f}' for st, v in res['chord_common']['ic'].items()))
    jdump(res, os.path.join(a.work, 'summary.json'))


def main():
    ap = argparse.ArgumentParser(description='BCMCL の IDyOM の解析(T48・T49)')
    ap.add_argument('--bcmcl', default=None, help='BCMCL の場所(既定: BCMCL_DIR > リンク BCMCL/ > 確かめた版を初回だけ落としたキャッシュ。music_io/bcmcl.py)')
    ap.add_argument('--work', default=DEFAULT_WORK, help='データベースと作業のファイル(既定 output/idyom/bcmcl)')
    ap.add_argument('--out', default=DEFAULT_OUT, help='結果のファイル(既定 output/score_analysis/idyom/bcmcl)')
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('prepare')
    p.add_argument('--only', default='', help='この流れだけを作って取り込む(データベースは作り直さない。例 chord_d_rel)')
    p = sub.add_parser('run')
    p.add_argument('--stream', required=True, choices=list(DATASETS))
    p.add_argument('--source', default='(cpitch)')
    p.add_argument('--models', default='stm,ltm,both+')
    p.add_argument('--scheme', default='grouped,idyom')
    p = sub.add_parser('select')
    p.add_argument('--stream', required=True, choices=list(DATASETS))
    p.add_argument('--basis', default='(cpitch cpint contour cpintfref)')
    p.add_argument('--models', default='both+')
    p.add_argument('--max-links', default=2, type=int)
    p.add_argument('--scheme', default='grouped')
    p.add_argument('--workers', type=int, default=None, help='並べる SBCL の数(既定は CPU の数と 主記憶 ÷ ヒープ の小さい方。1 なら 1 本ずつ)')
    p.add_argument('--heap-mb', type=int, default=None, help='並べる 1 本のヒープ(MB。既定 IDYOM_HEAP_MB か 3072)')
    p.add_argument('--serial', action='store_true', help='並べず、T49 の select.lisp(IDyOM の viewpoint-selection をそのまま)で 1 本で選ぶ')
    p.add_argument('--verbose', action='store_true', help='評価ごとの値と時間を出す')
    p = sub.add_parser('write')
    p.add_argument('--stream', required=True, choices=list(DATASETS))
    p.add_argument('--source', default='(cpitch)')
    p.add_argument('--models', default='both+')
    sub.add_parser('summary')
    a = ap.parse_args()
    dict(prepare=cmd_prepare, run=cmd_run, select=cmd_select, write=cmd_write, summary=cmd_summary)[a.cmd](a)


if __name__ == '__main__':
    main()
