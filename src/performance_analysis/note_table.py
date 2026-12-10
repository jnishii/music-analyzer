"""音符1つを1行とする表

楽譜の音符ごとに、対応する演奏音の 発音時刻・ベロシティ・局所テンポ・タイミングのずれ・音の長さの比 などを求める。
"""
import csv

import numpy as np

from music_io import idyom, pedb, roles
from score_analysis import harmony, melody

from alignment import align
from performance_analysis import tempo

COLS = ['performance', 'note_id', 'bar', 'beat', 'staff', 'voice', 'pitch', 'pitch_name',
        'chord_role', 'chord_size', 'staff_role', 'dur_beats', 'ornament', 'melody', 'status', 'n_perf_notes',
        'onset', 'offset', 'velocity', 'velocity_z', 'local_tempo_bpm', 'timing_dev_ms',
        'event_dev_ms', 'chord_async_ms', 'articulation',
        'key', 'roman', 'function', 'cadence', 'beats_to_cadence', 'next_cadence',
        'phrase', 'phrase_pos', 'beats_from_phrase_start', 'beats_to_phrase_end'] + idyom.IDYOM_COLS
# 楽譜分析(score_analysis/harmony.py)の列。key 局所の調 / roman ローマ数字 / function T S D /
# cadence その音の位置に到着する終止(PAC IAC HC DC、なければ空) / beats_to_cadence 次の終止(その位置を含む)までの四分音符の数 /
# next_cadence 次の終止の種類 /
# phrase 句(フレーズ)の番号(1 から) / phrase_pos 句の中の位置(句の頭 0、次の句の頭 1) /
# beats_from_phrase_start 句の頭からの四分音符の数 / beats_to_phrase_end 次の句の頭(最後の句は曲の終わり)までの四分音符の数
HARMONY_COLS = ['key', 'roman', 'function', 'cadence', 'beats_to_cadence', 'next_cadence',
                'phrase', 'phrase_pos', 'beats_from_phrase_start', 'beats_to_phrase_end']
# IDyOM の列(T50。music_io/idyom.py の IDYOM_COLS): idyom_melody_ic・idyom_melody_entropy(旋律の出来事のその音符の IC・エントロピー、bit)、
# idyom_bass_*(バス)、idyom_harmony_*(その音の発音の位置を含む切り口・和音の値。流れは HARMONY_STREAM = chord_d_rel =
# 和音名 D を主音からの相対にしたもの。T49 の勧め)。結果の TSV(<分析の置き場所>/idyom/<組>/<楽譜のファイル名>.<流れ>.tsv)がなければ空。
# 旋律・バスでない音(内声など)の melody・bass の列は空


def analyze(root, perf, half_beats=4.0, tempo_method='adaptive', harmony_dir=None, idyom_dir=None):
    """PEDB の1演奏について、matchファイル(人手で修正済みの対応付け)から表を作る。
    楽譜分析の列は、楽譜(MusicXML)の分析ファイル(harmony_dir、既定は output/score_analysis)があればそれを、なければ自動分析を使う。
    IDyOM の列は、結果(idyom_dir、既定は <harmony_dir>/idyom)があれば入れ、なければ空"""
    f = pedb.perf_files(root, perf)
    tpqn, score, dups = pedb.load_fmt3x(f['fmt3x'])
    match, missing = pedb.load_match(f['match'])
    rows, summ = analyze_match(perf, tpqn, score, dups, match, missing, half_beats, tempo_method)
    if f['xml']:
        add_harmony(rows, harmony.load_or_analyze(f['xml'], out_dir=harmony_dir))
        add_idyom(rows, f['xml'], idyom_dir or idyom.default_dir(harmony_dir))
    return rows, summ


def analyze_midi(perf, fmt3x_path, notes, half_beats=4.0, params=None, tempo_method='adaptive', xml_path=None, harmony_dir=None,
                 idyom_dir=None):
    """演奏の音符の配列 [発音秒, 離鍵秒, 音高, ベロシティ](MIDI や採譜の結果)を楽譜と対応付けてから表を作る。
    xml_path(楽譜の MusicXML)を渡すと楽譜分析の列も入れる。
    戻り値: (行のリスト, 要約, 対応付けの結果(演奏音のリスト, 弾かれなかった楽譜音ID))"""
    tpqn, gscore, dups = pedb.load_fmt3x(fmt3x_path, grace=True)
    match, missing = align.align(tpqn, gscore, dups, notes, params)
    _, score, _ = pedb.load_fmt3x(fmt3x_path)
    rows, summ = analyze_match(perf, tpqn, score, dups, match, missing, half_beats, tempo_method)
    if xml_path:
        add_harmony(rows, harmony.load_or_analyze(xml_path, out_dir=harmony_dir))
        add_idyom(rows, xml_path, idyom_dir or idyom.default_dir(harmony_dir))
    return rows, summ, (match, missing)


def add_harmony(rows, h):
    """行(beat は曲頭からの四分音符)に楽譜分析の列を足す。h: score_analysis.harmony.Harmony"""
    for r in rows:
        r.update(h.note_columns(r['beat']))
    return rows


def add_idyom(rows, xml_path, idyom_dir=None, harmony_stream=idyom.HARMONY_STREAM, set_name=None):
    """行に IDyOM の列(idyom.IDYOM_COLS)を足す。結果がなければ何も足さない(列は空)。読むだけ。
    music_io.idyom.note_columns(旋律・バスは出来事の音符、和声は harmony_stream の、その音符の発音の位置を含む切り口・和音の値)"""
    vals = idyom.note_columns(idyom_dir or idyom.default_dir(), xml_path, harmony_stream, set_name)
    for r in rows:
        r.update(vals.get(r['note_id'], {}))
    return rows


def analyze_match(perf, tpqn, score, dups, match, missing, half_beats=4.0, tempo_method='adaptive'):
    """1演奏分の表(行のリスト)と要約を返す。match, missing は load_match の形。
    half_beats: テンポを平滑化する窓の半幅(四分音符)。tempo_method: 局所テンポの推定法(tempo.METHODS)"""
    by_id, shared = group_by_note(match, dups)
    st, et, p_, s_ = tempo_curve(tpqn, score, by_id, half_beats, tempo_method)
    pred, slope = dict(zip(st, p_)), dict(zip(st, s_))
    ev_time = dict(zip(st, et))

    vel_all = np.array([p['vel'] for p in match if p['note_id'] != '*'], float)
    vmu, vsd = vel_all.mean(), vel_all.std() or 1.0

    mel = melody.top_voice(score)
    role = roles.score_roles(score)

    rows = []
    for nid, n in sorted(score.items(), key=lambda kv: (kv[1]['stime'], kv[1]['pitch'] or 0)):
        ps = by_id.get(nid, [])
        s = n['stime']
        if not ps:
            status = 'missing'
        elif any(p['err'] == 1 for p in ps):
            status = 'pitch_error'
        else:
            status = 'shared' if nid in shared else 'ok'
        r = dict(performance=perf, note_id=nid, bar=n['bar'], beat=s / tpqn, staff=n['staff'],
                 voice=n['voice'], pitch=n['pitch'], pitch_name=n['pitch_name'],
                 dur_beats=n['dur_ticks'] / tpqn, ornament=n['ornament'],
                 melody=int(nid in mel), chord_role=role.get(nid, {}).get('role'),
                 chord_size=role.get(nid, {}).get('nsim'), staff_role=role.get(nid, {}).get('staff_role'),
                 status=status, n_perf_notes=len(ps))
        if ps:
            main = [p for p in ps if p['status'] == 0] or ps
            on = min(p['on'] for p in ps)  # 装飾音は最初の音の時刻
            off = max(p['off'] for p in ps)
            vel = max(p['vel'] for p in main)
            r.update(onset=on, offset=off, velocity=vel, velocity_z=(vel - vmu) / vsd)
            if s in pred:
                spb = slope[s]
                r.update(local_tempo_bpm=60 / spb if spb > 0 else None,
                         timing_dev_ms=(on - pred[s]) * 1000,
                         event_dev_ms=(ev_time[s] - pred[s]) * 1000,
                         chord_async_ms=(on - ev_time[s]) * 1000,
                         articulation=(off - on) / (n['dur_ticks'] / tpqn * spb)
                         if spb > 0 and n['dur_ticks'] > 0 else None)
        rows.append(r)
    summary = dict(performance=perf, n_score_notes=len(score), n_perf_notes=len(match),
                   extra=sum(1 for p in match if p['note_id'] == '*'), missing=len(missing),
                   pitch_errors=sum(1 for p in match if p['err'] == 1),
                   mean_tempo_bpm=60 / np.median([slope[s] for s in st if slope[s] > 0]),
                   vel_mean=vmu, vel_sd=vsd)
    return rows, summary


def tempo_curve(tpqn, score, by_id, half_beats=4.0, tempo_method='adaptive'):
    """局所テンポの曲線。by_id は group_by_note の1つ目。
    戻り値: (出来事の楽譜時刻(tick), 出来事の時刻(秒), 曲線の値 = 予測した時刻(秒), 傾き = 1拍の秒)。いずれも出来事ごとの配列"""
    st, et = event_times(by_id)
    fer = sorted({n['stime'] / tpqn for n in score.values() if 'Fer' in (n['ornament'] or '')})
    p_, s_, _ = tempo.fit_tempo(st / tpqn, et, half_beats, tempo_method, fer)
    return st, et, p_, s_


def group_by_note(match, dups):
    """楽譜音符ごとに演奏音を集める(装飾音は複数の演奏音が1つの楽譜音に対応)。(音符ID -> 演奏音のリスト, 共有音のID)"""
    by_id = {}
    for p in match:
        if p['note_id'] != '*':
            by_id.setdefault(p['note_id'], []).append(p)
    shared = set()
    for group in dups:  # 共有音は、弾かれた方の演奏音を他方にも割り当てる
        played = [i for i in group if i in by_id]
        for i in group:
            if i not in by_id and played:
                by_id[i] = by_id[played[0]]
                shared.add(i)
    return by_id, shared


def event_times(by_id):
    """拍位置ごとの「出来事の時刻」= 正しく弾かれた非装飾音の発音時刻の中央値。(楽譜時刻の配列, 秒の配列)"""
    ev = {}
    for ps in by_id.values():
        for p in ps:
            if p['status'] == 0 and p['err'] == 0:
                ev.setdefault(p['stime'], []).append(p['on'])
    st = np.array(sorted(ev))
    return st, np.array([np.median(ev[s]) for s in st])


def event_series(rows):
    """表の行から、出来事(同じ拍位置に始まる音のまとまり)ごとの [拍, 出来事の時刻(秒), 局所テンポ(BPM)] を拍の順に返す(T43)。
    対象は status ok・装飾音でない・発音時刻と局所テンポのある音。出来事の時刻 = 発音時刻 − chord_async_ms の中央値
    (analyze_match が出来事の時刻に和音の中の差を足した列なので、元の出来事の時刻に戻る)"""
    ev = {}
    for r in rows:
        if (r.get('status') == 'ok' and not r.get('ornament') and r.get('onset') not in (None, '')
                and r.get('local_tempo_bpm') not in (None, '') and r.get('chord_async_ms') not in (None, '')):
            ev.setdefault(round(float(r['beat']), 6), []).append((float(r['onset']) - float(r['chord_async_ms']) / 1000,
                                                                  float(r['local_tempo_bpm'])))
    return [[b, float(np.median([t for t, _ in v])), v[0][1]] for b, v in sorted(ev.items())]


def ioi_stretch(rows):
    """音の間の伸び縮み(T43): 直前の出来事からの演奏の間隔が、楽譜の間隔 × その出来事の局所テンポの 1 拍の長さに対して何 % 長いか
    (100 × 自然対数。+20 ≒ 22% 長い。T52 の ioi_stretch_local と同じ定義)。局所テンポ(前後 4 拍の平滑化)を除いた、間の取り方の揺れ。
    {拍: 値}。最初の出来事と最後の出来事(曲線の端)は含めない。表の列にはしない(列から求められるので、既存の表のまま使える)"""
    ev = event_series(rows)
    out = {}
    for k in range(1, len(ev) - 1):
        db, dt = ev[k][0] - ev[k - 1][0], ev[k][1] - ev[k - 1][1]
        if db > 0 and dt > 0 and ev[k][2] > 0:
            out[ev[k][0]] = 100 * float(np.log(dt / (db * 60 / ev[k][2])))
    return out


def fmt(v):
    if v is None:
        return ''
    if isinstance(v, (float, np.floating)):
        return f'{v:.4f}'
    return v


def write_rows(path, rows, header=True, mode='w'):
    with open(path, mode, newline='') as f:
        w = csv.writer(f)
        if header:
            w.writerow(COLS)
        for r in rows:
            w.writerow([fmt(r.get(c)) for c in COLS])
