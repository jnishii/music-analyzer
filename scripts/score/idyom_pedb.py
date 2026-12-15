#!/usr/bin/env python3
"""PEDB のバッハの曲の IDyOM の解析(T54)

BCMCL 全 123 曲で長期のモデル(LTM)を学習し(IDyOM の pretraining。k=1 なので PEDB の曲は学習に入らない)、
PEDB のバッハの 5 曲(bac-inv001・002・008・015、bac-wtc101-p)の旋律・バス・和声を解析する。設定は T49 で BCMCL の交差検証だけで選んだもの
(docs/score_analysis/idyom.md の 7.4)。PEDB は設定を選ぶのに使わない。

流れ(結果のファイルの名前は T49 と同じ):
    melody・bass          旋律・バス(cpitch を T49 の選んだ観点の系で、BOTH+)
    harmony_pcset_rel     すべての音の切り口の音高クラスの集合を、主音からの相対にして整数で渡したもの(LTM)
    chord_d_rel           (b') ha_direct の和音名(T55 の既定: 小節・prob・1 音の切り口 none。楽譜ごとの units.tsv があればそれ)の根音を
                          主音からの相対にして整数で渡したもの(LTM)。BCMCL の chord_d_rel(Algorithm D の和音名)と同じ符号
旋律・バスの取り出し方(score_analysis/idyom.py の LINE_METHODS): voice(MusicXML の voice の線)・staff(上段の最高音・下段の最低音。今の暫定)・
    extreme(伸びている音より外側の新しい音)。既定は 5 曲とも voice(DEFAULT_LINES。前奏曲の extreme は半小節ごとに左手の音を旋律に入れるので使わない。idyom.md の 10 節)。ほかは比べるために作業のフォルダにだけ残す
主音: 曲の調(MusicXML の調号と mode)。比べるために、chord_d_rel を自作の局所の調の主音で符号にしたもの(chord_d_rel@local)も作業のフォルダに作る
IDyOM の解析は、曲・流れ・取り出し方ごとに別のデータセットにして 1 つずつ動かす(BOTH+ の LTM は解析した曲で育つので、
1 つのデータセットに複数の曲を入れると後の曲の値が前の曲に左右される)。

作業のフォルダ(--work。既定 output/idyom/pedb):
    db/                   データベースと IDyOM の作業のフォルダ(既定のデータベース・T49 のものとは別)
    streams/*.lisp・*.map.json、prepare.json、runs.tsv、results/*.json(出来事ごとの値)、summary.json
使い方:
    python3 scripts/score/idyom_pedb.py prepare [--bcmcl BCMCL] [--data PEDB]
    python3 scripts/score/idyom_pedb.py check                 # BCMCL の組を守る 10 分割で T49 の値が出るか(取り込みの確かめ)
    python3 scripts/score/idyom_pedb.py run [--only melody,bass]
    python3 scripts/score/idyom_pedb.py write [--out output/score_analysis/idyom/pedb]
    python3 scripts/score/idyom_pedb.py summary
結果: <out>(既定 output/score_analysis/idyom/pedb。楽曲分析アプリの IDyOM のタブの組 pedb)/<楽譜のファイル名(拡張子なし)>.<流れ>.tsv(music_io.idyom.write_result の形。頭に設定・版・学習データ)

PEDB・BCMCL・IDyOM のデータはリポジトリに入れない。
"""
import argparse
import datetime
import hashlib
import json
import os
import statistics
import sys
import time
from fractions import Fraction

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from music_io import idyom as mi, musicxml, pedb  # noqa: E402
from score_analysis import chord_units, harmony, idyom as si  # noqa: E402
import idyom_analyze as ia  # noqa: E402

PIECES = ('bac-inv001', 'bac-inv002', 'bac-inv008', 'bac-inv015', 'bac-wtc101-p')
DEFAULT_LINES = {}           # 曲ごとの既定の取り出し方(書いてなければ voice)
DEFAULT_WORK = os.path.join(ROOT, 'output', 'idyom', 'pedb')
DEFAULT_OUT = os.path.join(ROOT, 'output', 'score_analysis', 'idyom', 'pedb')   # 楽曲分析アプリの IDyOM のタブの組「pedb」(T50)
STREAMS = ('melody', 'bass', 'harmony_pcset_rel', 'chord_d_rel')
LINE_STREAMS = ('melody', 'bass')
# BCMCL のデータセットの番号(T49 と同じ)
BCMCL_IDS = dict(melody=1, bass=2, harmony_pcset_rel=9, chord_d_rel=10)
# T49 の選んだ設定(docs/score_analysis/idyom.md の 7.4)
SOURCE = dict(
    melody='((cpint ioi) (cpintfip fib) (cpintfip dur-ratio) (cpitch cpintfref) (cpint dur) (cpintfref dur) (cpint fib) (cpintfip dur))',
    bass='((cpitch dur) (cpint cpintfref) (cpintfref dur-ratio) (cpint dur-ratio) (cpintfip dur) (cpitch cpintfref) (cpint dur))',
    harmony_pcset_rel='(cpitch)', chord_d_rel='(cpitch)')
MODELS = dict(melody='both+', bass='both+', harmony_pcset_rel='ltm', chord_d_rel='ltm')
T49_MEAN = dict(melody=1.656, bass=2.254, harmony_pcset_rel=5.038, chord_d_rel=3.831)
SINGLE = chord_units.DEFAULT_SINGLE
log = ia.log


def default_line(piece):
    return DEFAULT_LINES.get(piece, 'voice')


def score_path(data, piece):
    """演奏フォルダの楽譜のうち、演奏名の順で最初のもの(同じ曲でも奏者のフォルダで楽譜が少し違うことがある。T53 と同じく最初の 1 つ)"""
    perfs = [p for p in pedb.list_performances(data) if pedb.piece_of(p) == piece]
    for p in perfs:
        x = pedb.perf_files(data, p)['xml']
        if x:
            return p, x
    raise SystemExit(f'{piece} の楽譜がない({data})')


def sha1_file(path):
    with open(path, 'rb') as f:
        return hashlib.sha1(f.read()).hexdigest()


def analysis_marks(xml, analysis_dir=None):
    """句の頭と終止の位置(四分音符、楽譜の頭が 0)と、どの推定か(人が直した TSV > 専門家 > 自動。楽曲分析アプリと同じ順)"""
    h = harmony.load_or_analyze(xml, out_dir=analysis_dir)
    heads = [Fraction(x).limit_denominator(96) for x in (h.phrase_starts() or [])]
    cads = [(Fraction(t).limit_denominator(96), k) for t, k in h.cadences()]
    return heads, cads, dict(source=h.source, phrase_source=getattr(h, 'phrase_source', None))


def judge_units(xml, model, analysis_dir):
    """(b') ha_direct の単位ごとの和音名。楽譜ごとの units.tsv があればその指定、なければ既定(小節・prob)。1 音の切り口は既定(none)"""
    tpqn, notes, _, measures = musicxml.read(xml)
    sp = chord_units.spec_path(xml, analysis_dir)
    spec = chord_units.read_spec(sp, measures, tpqn)
    units = chord_units.judge(tpqn, list(notes.values()), measures, model, spec, SINGLE)
    desc = (f'楽譜ごとの指定 {os.path.basename(sp)}({chord_units.label(spec, measures)})' if spec else
            f'既定({chord_units.UNIT_JA[chord_units.DEFAULT_UNIT]}・{chord_units.DEFAULT_HOW})')
    return units, desc + f'・1 音の切り口 {SINGLE}'


def local_tonic_units(xml, units):
    """単位の頭の自作の局所の調の主音(比べるための chord_d_rel@local)"""
    tpqn, _, _, _ = musicxml.read(xml)
    auto = harmony.analyze(xml)
    out = []
    for u in units:
        seg = auto.at(u['start'] / tpqn)
        out.append(seg['key'][0] if seg and seg.get('key') else None)
    return out


# ---- prepare

def cmd_prepare(a):
    t0 = time.time()
    a.bcmcl = ia.bcmcl_io.data_dir(a.bcmcl)  # なければ確かめた版を初回だけ落とす
    names, pieces = ia.build(a.bcmcl)
    log(f'BCMCL: {len(names)} 曲を読んだ({time.time() - t0:.1f} 秒)')
    bc = {st: [pieces[n]['streams'][st] for n in names] for st in ('melody', 'bass')}
    pcs, _ = ia.pcset_sequences(names, pieces)
    bc['harmony_pcset_rel'] = [si.relative_stream(s, 'pcset') for s in pcs]
    bc['chord_d_rel'] = [si.relative_stream(s, 'chord') for s in (pieces[n]['streams']['chord_d'] for n in names)]
    model = chord_units.load_model()
    # PEDB: 曲 × 取り出し方 × 流れ
    ped, info, datasets = {}, {}, {}
    for piece in PIECES:
        perf, xml = score_path(a.data, piece)
        heads, cads, src = analysis_marks(xml, a.analysis_dir)
        units, units_desc = judge_units(xml, model, a.analysis_dir)
        per = {}
        for lm in si.LINE_METHODS:
            r = si.score_streams(xml, lm, units=units, heads=heads, cadences=[t for t, _ in cads])
            per[lm] = r
        base = per[default_line(piece)]
        # 比べるため: 自作の局所の調の主音で符号にした和音名
        tonics = [t for u, t in zip(units, local_tonic_units(xml, units)) if u.get('cls')]
        local = [mi.Event(onset=e.onset, dur=e.dur, pitch=0, note_ids=e.note_ids, phrase=e.phrase,
                          label=si.relative_chord(e.chord, t if t is not None else base['info']['tonic']))
                 for e, t in zip(base['streams']['chord_d_rel'].events, tonics)]
        for e, o in zip(local, base['streams']['chord_d_rel'].events):
            e.new_ids, e.chord = o.new_ids, o.chord
        s0 = base['streams']['chord_d_rel']
        ped[(piece, 'chord_d_rel@local', '-')] = mi.Sequence(name=s0.name, events=local, keysig=s0.keysig, mode=s0.mode,
                                                             barlength=s0.barlength, pulses=s0.pulses)
        for st in STREAMS:
            if st in LINE_STREAMS:
                for lm in si.LINE_METHODS:
                    ped[(piece, st, lm)] = per[lm]['streams'][st]
            else:
                ped[(piece, st, '-')] = base['streams'][st]
        info[piece] = dict(performance=perf, xml=os.path.relpath(xml, a.data), xml_sha1=sha1_file(xml), units=units_desc,
                           analysis=src, phrase_heads=[str(x) for x in heads], cadences=[f'{t}:{k}' for t, k in cads],
                           default_line=default_line(piece),
                           streams={lm: {k: v for k, v in per[lm]['info'].items()} for lm in si.LINE_METHODS})
        log(f'{piece}: {perf} の楽譜、和音の単位 {units_desc}、句の頭 {len(heads)}・終止 {len(cads)}({src["source"]})')
    # 符号(和声の 2 つ。BCMCL と PEDB をまとめて名前の順に)
    codes = {}
    for st in ('harmony_pcset_rel', 'chord_d_rel'):
        seqs = bc[st] + [s for (p, s2, _), s in ped.items() if s2 == st or (st == 'chord_d_rel' and s2 == 'chord_d_rel@local')]
        codes[st] = si.chord_codes(seqs)
    # 時間の単位: BCMCL と PEDB で同じにする(音価・間隔の観点の値をそろえる)
    allseqs = [s for v in bc.values() for s in v] + list(ped.values())
    tb = int(mi._ticks_per_unit(allseqs, mi.TIMEBASE) * 4)
    sd = os.path.join(a.work, 'streams')
    os.makedirs(sd, exist_ok=True)
    idy = mi.Idyom(os.path.join(a.work, 'db'))
    idy.init_db()
    for st, seqs in bc.items():
        text, tb2 = mi.to_lisp(seqs, f'BCMCL {st}', timebase=tb)
        assert tb2 == tb
        p = os.path.join(sd, f'bcmcl.{st}.lisp')
        with open(p, 'w', encoding='utf-8') as f:
            f.write(text)
        idy.import_lisp(p, BCMCL_IDS[st], f'BCMCL {st}')
    # BCMCL 側の対応表(check 用)
    for st, seqs in bc.items():
        table = [(ci, ei, dict(onset=ia.fr(e.onset), label=e.label)) for ci, ei, e in mi.melody_table(seqs)]
        ia.jdump(dict(stream=st, names=names, table=table), os.path.join(sd, f'bcmcl.{st}.map.json'))
    did = 100
    unseen = {}
    for (piece, st, lm), s in ped.items():
        key = f'{piece}.{st}.{lm}'
        text, tb2 = mi.to_lisp([s], f'PEDB {key}', timebase=tb)
        assert tb2 == tb
        p = os.path.join(sd, f'{key}.lisp')
        with open(p, 'w', encoding='utf-8') as f:
            f.write(text)
        idy.import_lisp(p, did, f'PEDB {key}')
        table = [(1, ei, dict(onset=ia.fr(e.onset), dur=ia.fr(e.dur), pitch=e.pitch, label=e.label,
                              note_ids=list(e.note_ids), new_ids=list(getattr(e, 'new_ids', e.note_ids)), phrase=e.phrase,
                              chord=getattr(e, 'chord', '')))
                 for _, ei, e in mi.melody_table([s])]
        ia.jdump(dict(key=key, piece=piece, stream=st, line=lm, dataset=did, table=table), os.path.join(sd, f'{key}.map.json'))
        base_st = 'chord_d_rel' if st == 'chord_d_rel@local' else st
        if base_st in codes:
            seen = {e.label for b in bc[base_st] for e in b.events}
            unseen[key] = dict(events=len(s.events), unseen_events=sum(e.label not in seen for e in s.events),
                               unseen_labels=sorted({e.label for e in s.events if e.label not in seen}))
        datasets[key] = dict(dataset=did, piece=piece, stream=st, line=lm, events=len(s.events))
        did += 1
    prep = dict(created=datetime.datetime.now().isoformat(timespec='seconds'), bcmcl=os.path.abspath(a.bcmcl),
                bcmcl_names=names, bcmcl_sha1=mi.list_sha1(names), timebase=tb, datasets=datasets, pieces=info,
                alphabet={st: len(c) for st, c in codes.items()}, unseen=unseen,
                bcmcl_events={st: sum(len(s.events) for s in v) for st, v in bc.items()},
                bcmcl_folds=si.group_folds(names, si.make_groups({n: [e.pitch for e in pieces[n]['streams']['melody'].events]
                                                                   for n in names}), 10))
    ia.jdump(prep, os.path.join(a.work, 'prepare.json'))
    log(f'取り込んだ: BCMCL 4 つ・PEDB {len(datasets)}(時間の単位 全音符 = {tb})。{time.time() - t0:.1f} 秒')


# ---- check(取り込みの確かめ: T49 の組を守る 10 分割の値)

def cmd_check(a):
    prep = ia.jload(os.path.join(a.work, 'prepare.json'))
    idy = mi.Idyom(os.path.join(a.work, 'db'))
    rdir = os.path.join(a.work, 'db', 'data', 'resampling')
    for st in a.streams.split(','):
        did = BCMCL_IDS[st]
        mi.write_resampling(os.path.join(rdir, f'{did}-10.resample'), prep['bcmcl_folds'], len(prep['bcmcl_names']))
        t0 = time.time()
        r = idy.analyse(did, os.path.join(a.work, 'check'), source=SOURCE[st], models=MODELS[st], k=10, fold_cache='t')
        log(f'[確かめ] BCMCL {st}: 曲ごとの平均の IC {float(r["composition_mean_ic"]):.3f}(T49 {T49_MEAN[st]:.3f})、{time.time() - t0:.0f} 秒')
        ia.record_run(a.work, dict(time=datetime.datetime.now().isoformat(timespec='seconds'), scheme='bcmcl-grouped', stream=st,
                                   target='(cpitch)', source=SOURCE[st], models=MODELS[st], events=r.get('events'),
                                   mean_ic=r.get('mean_ic'), mean_entropy=r.get('mean_entropy'),
                                   composition_mean_ic=r.get('composition_mean_ic'), predict_seconds=r.get('predict_seconds'),
                                   seconds=f'{time.time() - t0:.1f}', path=r.get('path')))


# ---- run

def cmd_run(a):
    prep = ia.jload(os.path.join(a.work, 'prepare.json'))
    idy = mi.Idyom(os.path.join(a.work, 'db'))
    only = set(a.only.split(',')) if a.only else None
    rd = os.path.join(a.work, 'results')
    os.makedirs(rd, exist_ok=True)
    todo = [(k, d) for k, d in prep['datasets'].items() if only is None or d['stream'] in only]
    for i, (key, d) in enumerate(todo, 1):
        st = 'chord_d_rel' if d['stream'] == 'chord_d_rel@local' else d['stream']
        t0 = time.time()
        r = idy.analyse(d['dataset'], os.path.join(a.work, 'out'), source=SOURCE[st], models=MODELS[st], k=1,
                        pretraining=f'({BCMCL_IDS[st]})', fold_cache='nil')
        out = mi.read_output(r['path'], columns=('ic', 'entropy'))
        m = ia.jload(os.path.join(a.work, 'streams', f'{key}.map.json'))
        rows = mi.attach([(ci, ei, x) for ci, ei, x in m['table']], out)
        ia.jdump(dict(key=key, dataset=d['dataset'], stream=d['stream'], line=d['line'], piece=d['piece'], source=SOURCE[st],
                      models=MODELS[st], mean_ic=statistics.mean(v['ic'] for *_, v in rows),
                      rows=[dict(x, ic=v['ic'], entropy=v['entropy']) for _, _, x, v in rows]),
                 os.path.join(rd, f'{key}.json'))
        ia.record_run(a.work, dict(time=datetime.datetime.now().isoformat(timespec='seconds'), scheme='pedb-pretrained', stream=key,
                                   target='(cpitch)', source=SOURCE[st], models=MODELS[st], events=r.get('events'),
                                   mean_ic=r.get('mean_ic'), mean_entropy=r.get('mean_entropy'),
                                   composition_mean_ic=r.get('composition_mean_ic'), predict_seconds=r.get('predict_seconds'),
                                   seconds=f'{time.time() - t0:.1f}', path=r.get('path')))
        log(f'[{i}/{len(todo)}] {key}: 平均の IC {float(r["mean_ic"]):.3f}・エントロピー {float(r["mean_entropy"]):.3f}、'
            f'{len(rows)} 出来事、{time.time() - t0:.0f} 秒')


# ---- write

def cmd_write(a):
    prep = ia.jload(os.path.join(a.work, 'prepare.json'))
    version = mi.Idyom(os.path.join(a.work, 'db')).version()
    os.makedirs(a.out, exist_ok=True)
    n = 0
    for piece in PIECES:
        info = prep['pieces'][piece]
        lm = info['default_line']
        sinfo = info['streams'][lm]
        stem = os.path.splitext(os.path.basename(info['xml']))[0]
        for st in STREAMS:
            key = f'{piece}.{st}.{lm if st in LINE_STREAMS else "-"}'
            res = ia.jload(os.path.join(a.work, 'results', f'{key}.json'))
            meta = {
                '楽譜': f'{os.path.basename(info["xml"])}(PEDB の {info["performance"]} のフォルダの楽譜。SHA-1 {info["xml_sha1"]})',
                '流れ': st,
                '予測する観点(target)': '(cpitch)',
                '使う観点(source)': SOURCE[st],
                'モデル': MODELS[st],
                'IDyOM': f'{version}(オリジナル、SBCL。idyom-bridge の lisp/)',
                '学習データ': f'BCMCL {len(prep["bcmcl_names"])} 曲すべて(LTM の事前学習 pretraining。曲名の並びの SHA-1 {prep["bcmcl_sha1"]})。'
                          f'PEDB の曲は学習に入れない(k=1。{"BOTH+ の + と STM はこの曲の中だけで学ぶ" if MODELS[st] == "both+" else "LTM だけ"})',
                '分割': 'なし(この曲だけのデータセットを k=1 で解析。設定は T49 で BCMCL の組を守る 10 分割の交差検証だけで選んだもの)',
                '時刻': f'onset・dur は四分音符の数。楽譜の頭が 0(弱起の空白 {sinfo["pickup"]} は引いてある)',
                '調': f'調号 {sinfo["fifths"]}・{"短調" if sinfo["mode"] == 9 else "長調"}({sinfo["mode_rule"]})。主音の音高クラス {sinfo["tonic"]}(曲の調)',
                'phrase': f'1 句の頭・-1 終止の到達・0 なし(楽曲分析の {info["analysis"]["source"]} の句の頭と終止。IDyOM の予測には使わない)',
                '作成': datetime.datetime.now().isoformat(timespec='seconds'),
            }
            if st in LINE_STREAMS:
                desc = dict(voice='MusicXML の voice の線(平均の音高が最も高い voice を旋律、最も低い voice をバス)',
                            staff='上段の最高音・下段の最低音', extreme='新しく鳴った音のうち、伸びている音より外側のもの(分散和音の上・下の線)')[lm]
                meta['取り出し方'] = f'{lm}: {desc}'
            elif st == 'harmony_pcset_rel':
                meta['符号'] = 'すべての音の切り口(新しい音ごと。伸びている音を含む)の音高クラスの集合を主音からの半音数にし、整数にして cpitch に入れた(pitch の列が符号、label が集合)'
            else:
                meta['和音名'] = f"(b') ha_direct(BCMCL の Algorithm D の和音名で学習した DNN。score_analysis/chord_units.py)、{info['units']}。和音のない単位は飛ばす"
                meta['符号'] = '和音名の根音を主音からの半音数にし(例 7:7 は属七)、整数にして cpitch に入れた(pitch の列が符号、label が相対の和音名)'
            rows = []
            pick = sinfo['pickup']
            for k, r in enumerate(res['rows'], 1):
                rows.append(dict(event=k, onset=r['onset'] - pick, dur=r['dur'], pitch=r['pitch'], label=r['label'],
                                 note_ids=r['note_ids'], new_ids=r['new_ids'], phrase=r['phrase'], ic=r['ic'], entropy=r['entropy'],
                                 probability=2 ** -r['ic'] if r['ic'] is not None else None))
            mi.write_result(os.path.join(a.out, f'{stem}.{st}.tsv'), rows, meta)
            n += 1
    log(f'{n} の結果のファイルを書いた: {a.out}')


# ---- summary

def positions(rows, bar, pickup):
    """位置ごとの (IC, エントロピー)。phrase: 1 句の頭、-1 終止の到達"""
    pos = {}
    for k, r in enumerate(rows):
        ph = int(r.get('phrase') or 0)
        beat = (r['onset']) % bar      # onset は弱起の空白を含む(小節の頭が bar の倍数)
        keys = ['すべて']
        if k == 0:
            keys.append('曲の最初')
        elif ph == 1:
            keys.append('句の頭')
        if ph == -1:
            keys.append('終止の到達')
        if k + 1 < len(rows) and int(rows[k + 1].get('phrase') or 0) == -1:
            keys.append('終止の 1 つ前')
        if k == len(rows) - 1:
            keys.append('曲の最後')
        keys.append('小節の頭' if abs(beat) < 1e-9 else ('拍の頭(小節の頭以外)' if abs(beat - round(beat)) < 1e-9 else '拍の裏'))
        for key in keys:
            pos.setdefault(key, []).append((r['ic'], r['entropy']))
    return pos


def lisp_values(path, attr):
    """取り込んだ :lisp の出来事の属性の値(曲ごとの list)"""
    import re
    out = []
    for line in open(path, encoding='utf-8'):
        if line.startswith('  ("'):
            out.append([])
        m = re.search(rf'\(:{attr} (-?\d+)\)', line)
        if m and out:
            out[-1].append(int(m.group(1)))
    return out


def rhythm_profile(work, prep):
    """旋律・バスの音価(dur)・間隔(bioi)の分布の違い: BCMCL と PEDB(既定の取り出し方)。四分音符 = timebase/4"""
    q = prep['timebase'] // 4
    sd = os.path.join(work, 'streams')
    res = {}
    for st in LINE_STREAMS:
        bdur = [x for s in lisp_values(os.path.join(sd, f'bcmcl.{st}.lisp'), 'dur') for x in s]
        bioi = [x for s in lisp_values(os.path.join(sd, f'bcmcl.{st}.lisp'), 'bioi') for x in s[1:]]
        res[st] = dict(bcmcl=dict(events=len(bdur), median_dur=statistics.median(bdur) / q, median_ioi=statistics.median(bioi) / q,
                                  share_16th_or_less=sum(x <= q // 4 for x in bdur) / len(bdur)))
        for piece in PIECES:
            lm = prep['pieces'][piece]['default_line']
            p = os.path.join(sd, f'{piece}.{st}.{lm}.lisp')
            d = [x for s in lisp_values(p, 'dur') for x in s]
            i = [x for s in lisp_values(p, 'bioi') for x in s[1:]]
            res[st][piece] = dict(events=len(d), median_dur=statistics.median(d) / q, median_ioi=statistics.median(i) / q,
                                  share_16th_or_less=sum(x <= q // 4 for x in d) / len(d),
                                  dur_unseen=sum(x not in set(bdur) for x in d) / len(d),
                                  ioi_unseen=sum(x not in set(bioi) for x in i) / max(1, len(i)))
    return res


def cmd_summary(a):
    prep = ia.jload(os.path.join(a.work, 'prepare.json'))
    out = dict(per=[], positions={}, rhythm=rhythm_profile(a.work, prep))
    for key, d in prep['datasets'].items():
        p = os.path.join(a.work, 'results', f'{key}.json')
        if not os.path.exists(p):
            continue
        res = ia.jload(p)
        info = prep['pieces'][d['piece']]
        lm = d['line'] if d['line'] != '-' else info['default_line']
        bar = info['streams'][lm]['barlength']
        rows = res['rows']
        row = dict(key=key, piece=d['piece'], stream=d['stream'], line=d['line'], events=len(rows),
                   ic=statistics.mean(r['ic'] for r in rows), entropy=statistics.mean(r['entropy'] for r in rows),
                   default=(d['line'] in ('-', info['default_line'])))
        if key in prep['unseen']:
            un = set(prep['unseen'][key]['unseen_labels'])
            a1 = [r['ic'] for r in rows if r['label'] in un]
            a0 = [r['ic'] for r in rows if r['label'] not in un]
            row.update(unseen_share=len(a1) / len(rows), ic_unseen=statistics.mean(a1) if a1 else None,
                       ic_seen=statistics.mean(a0) if a0 else None)
        out['per'].append(row)
        pos = positions(rows, bar, 0)
        out['positions'][key] = {k: dict(n=len(v), ic=statistics.mean(x[0] for x in v), entropy=statistics.mean(x[1] for x in v))
                                 for k, v in pos.items()}
    # 既定の流れの、5 曲をまとめた位置ごとの値(出来事の平均)
    agg = {}
    for key, d in prep['datasets'].items():
        info = prep['pieces'][d['piece']]
        if d['line'] not in ('-', info['default_line']) or key not in out['positions']:
            continue
        res = ia.jload(os.path.join(a.work, 'results', f'{key}.json'))
        lm = d['line'] if d['line'] != '-' else info['default_line']
        for k, v in positions(res['rows'], info['streams'][lm]['barlength'], 0).items():
            agg.setdefault(d['stream'], {}).setdefault(k, []).extend(v)
    out['positions_all'] = {st: {k: dict(n=len(v), ic=statistics.mean(x[0] for x in v), entropy=statistics.mean(x[1] for x in v))
                                 for k, v in pos.items()} for st, pos in agg.items()}
    ia.jdump(out, os.path.join(a.work, 'summary.json'))
    # 表示
    log('曲・流れ・取り出し方ごとの平均の IC / エントロピー(bit。* は既定)')
    for r in sorted(out['per'], key=lambda r: (r['stream'], r['piece'], r['line'])):
        extra = (f'  BCMCL にない記号 {r["unseen_share"]:.0%}(IC {r["ic_unseen"] or float("nan"):.2f}、ある記号 {r["ic_seen"]:.2f})'
                 if 'unseen_share' in r else '')
        log(f'  {"*" if r["default"] else " "} {r["stream"]:18s} {r["piece"]:13s} {r["line"]:8s} {r["events"]:4d} 出来事  '
            f'IC {r["ic"]:.3f}  エントロピー {r["entropy"]:.3f}{extra}')
    for st, v in out['rhythm'].items():
        log(f'音価・間隔 {st}: ' + '、'.join(f'{k} 音価の中央 {x["median_dur"]:.2f}・16 分以下 {x["share_16th_or_less"]:.0%}'
                                         + (f'・BCMCL にない音価 {x["dur_unseen"]:.0%}・間隔 {x["ioi_unseen"]:.0%}' if 'dur_unseen' in x else '')
                                         for k, x in v.items()))
    for st in STREAMS + ('chord_d_rel@local',):
        xs = [r for r in out['per'] if r['stream'] == st and r['default']]
        if xs:
            log(f'{st}: 5 曲の曲ごとの平均 {statistics.mean(r["ic"] for r in xs):.3f}(BCMCL の T49 {T49_MEAN.get(st.split("@")[0], float("nan")):.3f})')
    for st, pos in out['positions_all'].items():
        log(f'位置ごと {st}: ' + '、'.join(f'{k} {v["ic"]:.2f}({v["n"]})' for k, v in pos.items()))


def main():
    ap = argparse.ArgumentParser(description='PEDB のバッハの曲の IDyOM の解析(T54)')
    ap.add_argument('--bcmcl', default=None, help='BCMCL の場所(既定は idyom_analyze.py と同じ。music_io/bcmcl.py)')
    ap.add_argument('--data', default=None, help='PEDB の場所(既定は環境変数 PEDB_DIR かリポジトリ直下の data)')
    ap.add_argument('--analysis-dir', default=None, help='楽曲分析の TSV・単位の指定の置き場所(既定 output/score_analysis)')
    ap.add_argument('--work', default=DEFAULT_WORK)
    ap.add_argument('--out', default=DEFAULT_OUT)
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('prepare')
    p = sub.add_parser('check')
    p.add_argument('--streams', default='melody,bass,harmony_pcset_rel,chord_d_rel')
    p = sub.add_parser('run')
    p.add_argument('--only', default='', help='この流れだけ(例 melody,chord_d_rel@local)')
    sub.add_parser('write')
    sub.add_parser('summary')
    a = ap.parse_args()
    a.data = pedb.data_dir(a.data)
    dict(prepare=cmd_prepare, check=cmd_check, run=cmd_run, write=cmd_write, summary=cmd_summary)[a.cmd](a)


if __name__ == '__main__':
    main()
