"""演奏の分析アプリのデータ(T42)

演奏と楽譜を対応付け、音符ごとの表(note_table)と局所テンポの曲線から、画面のタイムラインに並べるもの
(演奏の音、楽譜の音の予測の発音、小節の時刻、楽曲分析の帯、1段の楽譜の元)を作る。演奏のデータは読むだけ。

演奏の指定(perf)
  pedb:<演奏名>:match   PEDB の人手の対応付け(match ファイル。時刻は同時記録 MIDI)。楽譜の音は fmt3x(note_table.analyze と同じ)
  pedb:<演奏名>:midi    PEDB の同時記録 MIDI を楽譜(MusicXML)と自動で対応付ける
  annotator:<名前>      採譜 GUI のプロジェクトで保存した MIDI(<名前>.mid)と、そのプロジェクトの楽譜(score.xml)を自動で対応付ける
  file                  MIDI と楽譜(MusicXML)のパス(録音は任意)を指定して自動で対応付ける
録音: PEDB の .wav(Disklavier の同時記録。MIDI より約 30〜60ms 早い一定のずれがあるが、補正しない)、プロジェクトの audio.wav、指定した録音
楽曲分析: music_io.analysis_tsv.load_existing で楽譜ごとの TSV(<分析の置き場所>/<楽譜のファイル名>.harmony.tsv)を読む。
          なければ帯を出さない(自動推定は走らせない)

IDyOM: music_io.idyom.note_columns で楽譜(MusicXML)の結果(<分析の置き場所>/idyom/<組>/<楽譜のファイル名>.<流れ>.tsv。T49・T54)を読み、
          楽譜の音ごとの IC・エントロピー(旋律・バス・和声。note_table の idyom_* の列と同じ)を渡す。結果がなければ帯を出さない(読むだけ)

予測の発音: 楽譜の位置(四分音符)ごとの「出来事の時刻」に当てた局所テンポの曲線(note_table.tempo_curve)の値。
  出来事のない位置(弾かれなかった音など)は、出来事の間を直線で結んで求める(両端の外は端の傾きで延ばす)。
  実際の発音との差が timing_dev_ms(note_table の列と同じ)
"""
import os

import numpy as np

from alignment import align, notation
from music_io import analysis_tsv as tsv
from music_io import idyom, midi, musicxml, pedb

from performance_analysis import note_table

AUDIO_EXTS = ('.wav', '.mp3', '.m4a', '.aac', '.flac', '.ogg', '.aif', '.aiff')


def options(root, projects):
    """選べる演奏: PEDB の演奏(match・同時記録 MIDI・録音の有無)と、採譜 GUI のプロジェクトで MIDI を保存し楽譜のあるもの"""
    out = dict(pedb=[], annotator=[])
    if os.path.isdir(root):
        for p in pedb.list_performances(root):
            f = pedb.perf_files(root, p)
            if f['xml'] and (f['match'] or f['mid']):
                out['pedb'].append(dict(name=p, match=bool(f['match'] and f['fmt3x']), midi=bool(f['mid']),
                                        audio=bool(f['wav'])))
    if projects and os.path.isdir(projects):
        for n in sorted(os.listdir(projects)):
            d = os.path.join(projects, n)
            if os.path.isfile(os.path.join(d, n + '.mid')) and os.path.isfile(os.path.join(d, 'score.xml')):
                out['annotator'].append(dict(name=n, audio=os.path.isfile(os.path.join(d, 'audio.wav')),
                                             score=_read_name(os.path.join(d, 'score.xml.name')) or 'score.xml'))
    return out


def _read_name(path):
    return open(path, encoding='utf-8').read().strip() if os.path.exists(path) else None


def _file(path, what, exts=None):
    path = os.path.abspath(os.path.expanduser((path or '').strip()))
    if not os.path.isfile(path):
        raise ValueError(f'{what}のファイルがありません: {path}')
    if exts and os.path.splitext(path)[1].lower() not in exts:
        raise ValueError(f'{what}のファイルの種類が違います({"・".join(exts)}): {path}')
    return path


def resolve(perf, root, projects, midi_path=None, score_path=None, audio_path=None):
    """演奏の指定 -> dict(name, desc, xml, score_name(分析の TSV を探す名前), match, fmt3x, midi, audio)"""
    perf = (perf or '').strip()
    if perf.startswith('pedb:'):
        name, _, how = perf[5:].rpartition(':')
        if how not in ('match', 'midi') or not name:
            raise ValueError(f'演奏の指定が読めません: {perf}(pedb:<演奏名>:match か pedb:<演奏名>:midi)')
        if name not in pedb.list_performances(root):
            raise ValueError(f'PEDB の演奏がありません: {name}')
        f = pedb.perf_files(root, name)
        if not f['xml']:
            raise ValueError(f'楽譜(MusicXML)がありません: {f["dir"]}')
        spec = dict(name=name, xml=f['xml'], score_name=os.path.basename(f['xml']), audio=f['wav'], match=None, fmt3x=None,
                    midi=None)
        if how == 'match':
            if not (f['match'] and f['fmt3x']):
                raise ValueError(f'人手の対応付け(match・fmt3x)がありません: {name}')
            spec.update(match=f['match'], fmt3x=f['fmt3x'], desc='PEDB の人手の対応付け(同時記録 MIDI)')
        else:
            if not f['mid']:
                raise ValueError(f'同時記録 MIDI がありません: {name}')
            spec.update(midi=f['mid'], desc='PEDB の同時記録 MIDI(楽譜と自動で対応付け)')
        return spec
    if perf.startswith('annotator:'):
        name = perf[len('annotator:'):]
        d = os.path.join(projects or '', name)
        if not name or os.path.basename(name) != name or not os.path.isdir(d):
            raise ValueError(f'採譜 GUI のプロジェクトがありません: {name}')
        mid, xml = os.path.join(d, name + '.mid'), os.path.join(d, 'score.xml')
        if not os.path.isfile(mid):
            raise ValueError(f'プロジェクトに保存した MIDI がありません({name}.mid。採譜 GUI で保存する): {name}')
        if not os.path.isfile(xml):
            raise ValueError(f'プロジェクトに楽譜がありません(採譜 GUI で楽譜を指定する): {name}')
        wav = os.path.join(d, 'audio.wav')
        return dict(name=name, xml=xml, score_name=_read_name(xml + '.name') or 'score.xml', midi=mid,
                    audio=wav if os.path.isfile(wav) else None, match=None, fmt3x=None,
                    desc=f'採譜 GUI で保存した MIDI(楽譜と自動で対応付け): {name}')
    if perf == 'file':
        mid = _file(midi_path, '演奏の MIDI ', ('.mid', '.midi'))
        xml = _file(score_path, '楽譜', ('.xml', '.musicxml', '.mxl'))
        wav = _file(audio_path, '録音', AUDIO_EXTS) if (audio_path or '').strip() else None
        return dict(name=os.path.splitext(os.path.basename(mid))[0], xml=xml, score_name=os.path.basename(xml), midi=mid,
                    audio=wav, match=None, fmt3x=None, desc=f'MIDI ファイル(楽譜と自動で対応付け): {mid}')
    raise ValueError(f'演奏の指定が読めません: {perf}')


def source_files(spec):
    """結果が依存するファイル(キャッシュの鍵に更新時刻を使う)"""
    return [p for p in (spec['xml'], spec['match'], spec['fmt3x'], spec['midi'], spec['audio']) if p]


def analysis_path(spec, analysis_dir=None):
    return os.path.normpath(tsv.default_path(spec['score_name'], analysis_dir))


class BeatTime:
    """楽譜の位置(四分音符) -> 時刻(秒)。局所テンポの曲線の点の間を直線で結び、両端の外は端の傾きで延ばす"""

    def __init__(self, beats, times, slopes):
        self.b, self.t, self.s = np.asarray(beats, float), np.asarray(times, float), np.asarray(slopes, float)

    def __call__(self, q):
        q = np.asarray(q, float)
        if not len(self.b):
            return q * 0.5
        t = np.interp(q, self.b, self.t)
        t = np.where(q < self.b[0], self.t[0] + (q - self.b[0]) * self.s[0], t)
        return np.where(q > self.b[-1], self.t[-1] + (q - self.b[-1]) * self.s[-1], t)


def _num(v, nd=4):
    """JSON に渡す数(None・NaN は None)"""
    if v is None:
        return None
    v = float(v)
    return None if v != v else round(v, nd)


def harmony_json(h):
    """楽曲分析(Harmony)を画面に渡す形: segs [{q, end, bar, beat, key, roman, function, cadence}]、句の頭 phrases [q]"""
    segs = [dict(q=s['start'] / h.tpqn, end=s['end'] / h.tpqn, bar=str(s['bar']), beat=round(float(s['beat']), 4),
                 key=tsv.key_name(*s['key']) if s['key'] else '', roman=s['roman'] or '', function=s['function'] or '',
                 cadence=s['cadence'] or '') for s in h.segs]
    return dict(segs=segs, phrases=h.phrase_starts() or [], source=h.source, path=h.path, expert=h.expert,
                has_phrases=h.phrases is not None)


def idyom_dir_of(analysis_dir=None, idyom_dir=None):
    return os.path.abspath(idyom_dir or idyom.default_dir(analysis_dir))


def idyom_stamp(spec, analysis_dir=None, idyom_dir=None):
    """結果のファイルの更新時刻の並び(キャッシュの鍵)"""
    stem = os.path.splitext(os.path.basename(spec['score_name']))[0]
    return tuple(os.path.getmtime(p) for r in idyom.find_results(idyom_dir_of(analysis_dir, idyom_dir), stem) for p in r['streams'].values())


PERF_IDYOM_KINDS = (('rhythm_perf', '演奏の発音間隔'), ('rhythm_score', '楽譜の音価'))
PERF_IDYOM_MODEL = 'ltm'   # T52 の主結果(ほかの曲の演奏で学習した LTM)


def perf_idyom_series(name, perf_dir):
    """T52 の演奏のリズムの IC(PEDB の演奏名で探す。<演奏名>.<旋律|バス>_rhythm_<perf|score>_ltm.tsv)。
    戻り値: dict(available, dir, series: {キー: dict(label, pts [[音符ID, IC]])})。なければ available=False(読むだけ)"""
    out = dict(available=False, dir=perf_dir, series={})
    if not perf_dir or not os.path.isdir(perf_dir):
        return out
    for line, ja in (('melody', '旋律'), ('bass', 'バス')):
        for kind, kja in PERF_IDYOM_KINDS:
            path = os.path.join(perf_dir, f'{name}.{line}_{kind}_{PERF_IDYOM_MODEL}.tsv')
            if not os.path.isfile(path):
                continue
            try:
                _, res = idyom.read_result(path)
            except (ValueError, OSError):
                continue
            pts = [[r['note_ids'][0], _num(r['ic'], 3)] for r in res if r['note_ids'] and r['ic'] is not None]
            out['series'][f'{line}_{kind}'] = dict(label=f'{ja}の{kja}', pts=pts)
    out['available'] = bool(out['series'])
    return out


def build(spec, analysis_dir=None, half_beats=4.0, tempo_method='adaptive', idyom_dir=None, perf_idyom_dir=None):
    """画面のデータ。1段の楽譜の SVG は描かず、その元(strip_xml: 音符に id を付けた MusicXML)と楽譜全体の長さ(span 秒)を返す
    (Verovio は描画のスレッドで呼ぶので、サーバーが描く)"""
    xml_tpqn, _, _, measures = musicxml.read(spec['xml'])
    if spec['match']:
        tpqn, score, dups = pedb.load_fmt3x(spec['fmt3x'])
        match, missing = pedb.load_match(spec['match'])
    else:
        notes = midi.read_midi_notes(spec['midi'])
        if not len(notes):
            raise ValueError(f'MIDI に音がありません: {spec["midi"]}')
        tpqn, gscore, dups = musicxml.load_musicxml(spec['xml'])
        match, missing = align.align(tpqn, gscore, dups, notes)
        score = {i: n for i, n in gscore.items() if n['kind'] == 'chord'}
    rows, summ = note_table.analyze_match(spec['name'], tpqn, score, dups, match, missing, half_beats, tempo_method)
    by_id, _ = note_table.group_by_note(match, dups)
    st, et, pred, slope = note_table.tempo_curve(tpqn, score, by_id, half_beats, tempo_method)
    bt = BeatTime(st / tpqn, pred, slope)

    # 楽曲分析(楽譜ごとの TSV があるときだけ。自動推定は走らせない)
    hpath = analysis_path(spec, analysis_dir)
    harm, harm_reason = None, ''
    try:
        h = tsv.load_existing(spec['xml'], path=hpath, tpqn=xml_tpqn, measures=measures)
        if h is None:
            harm_reason = f'楽曲分析の TSV がありません: {hpath}'
        else:
            harm = harmony_json(h)
            note_table.add_harmony(rows, h)
    except ValueError as e:
        harm_reason = f'楽曲分析の TSV を読めません: {e}'

    # IDyOM(結果があるときだけ。読むだけ)
    idir = idyom_dir_of(analysis_dir, idyom_dir)
    stem = os.path.splitext(os.path.basename(spec['score_name']))[0]
    found = idyom.find_results(idir, stem)
    if found:
        note_table.add_idyom(rows, spec['xml'], idir, set_name=found[0]['set'])
    idy = dict(available=bool(found), dir=idir, set=found[0]['set'] if found else None,
               streams=idyom.stream_order(found[0]['streams']) if found else [], harmony_stream=idyom.HARMONY_STREAM,
               meta=None)
    if found:
        try:
            first = found[0]['streams'].get('melody') or next(iter(found[0]['streams'].values()))
            idy['meta'] = {k: v for k, v in idyom.read_result(first)[0].items() if k in ('IDyOM', '学習データ', '分割')}
        except (ValueError, OSError):
            pass

    stretch = note_table.ioi_stretch(rows)   # 音の間の伸び縮み(出来事ごと。T43)
    snotes = []
    for r in rows:
        q, dq = float(r['beat']), float(r['dur_beats'] or 0)
        p0 = float(bt(q))
        snotes.append(dict(id=r['note_id'], q=round(q, 4), bar=str(r['bar']), pitch=r['pitch'], staff=r['staff'],
                           dur=_num(float(bt(q + dq)) - p0), pred=_num(p0), status=r['status'],
                           on=_num(r.get('onset')), off=_num(r.get('offset')), vel=r.get('velocity'),
                           vz=_num(r.get('velocity_z'), 3), dev=_num(r.get('timing_dev_ms'), 1),
                           tempo=_num(r.get('local_tempo_bpm'), 1), stretch=_num(stretch.get(round(q, 6)), 2), melody=r['melody'], role=r.get('chord_role'),
                           ornament=r['ornament'], key=r.get('key', ''), roman=r.get('roman', ''),
                           function=r.get('function', ''), phrase=r.get('phrase'),
                           idyom={w: [_num(r.get(f'idyom_{w}_ic'), 3), _num(r.get(f'idyom_{w}_entropy'), 3)] for w in ('melody', 'bass', 'harmony')
                                  if r.get(f'idyom_{w}_ic') is not None}))
    pnotes = []
    for p in sorted(match, key=lambda p: (p['on'], p['pitch_name'])):
        pnotes.append(dict(on=_num(p['on']), off=_num(p['off']), pitch=pedb.midi_pitch(p['pitch_name']), vel=p['vel'],
                           sid=None if p['note_id'] == '*' else p['note_id'], status=p['status'], err=p['err']))
    pnotes = [n for n in pnotes if n['pitch'] is not None]

    ms = []
    for m in measures:
        q0, q1 = m['start'] / xml_tpqn, (m['start'] + m['length']) / xml_tpqn
        ms.append(dict(n=str(m['number']), q=q0, len=q1 - q0, t0=_num(bt(q0)), t1=_num(bt(q1))))
    tempo = [[_num(b / tpqn), _num(t), _num(60 / s if s > 0 else None, 2)] for b, t, s in zip(st, pred, slope)]
    devs = np.array([n['dev'] for n in snotes if n['dev'] is not None], float)
    duration = max([n['off'] for n in pnotes] + [ms[-1]['t1'] if ms else 0])
    colors = {n['id']: notation.COLORS['missing'] for n in snotes if n['status'] == 'missing'}
    colors.update({n['id']: notation.COLORS['pitch'] for n in snotes if n['status'] == 'pitch_error'})
    summary = dict(n_score_notes=summ['n_score_notes'], n_perf_notes=summ['n_perf_notes'], extra=summ['extra'],
                   missing=summ['missing'], pitch_errors=summ['pitch_errors'],
                   mean_tempo_bpm=_num(summ['mean_tempo_bpm'], 1),
                   median_abs_dev_ms=_num(np.median(np.abs(devs)), 1) if len(devs) else None)
    return dict(name=spec['name'], desc=spec['desc'], score=os.path.basename(spec['xml']), score_name=spec['score_name'],
                audio=bool(spec['audio']), duration=_num(duration), notes=pnotes, score_notes=snotes, tempo=tempo,
                measures=ms, harmony=harm, harmony_reason=harm_reason, harmony_path=hpath, idyom=idy,
                perf_idyom=perf_idyom_series(spec['name'], perf_idyom_dir), summary=summary,
                strip_xml=musicxml.colored(spec['xml'], colors, ids=True),
                span=float(ms[-1]['t1'] - ms[0]['t0']) if ms else 0.0)

