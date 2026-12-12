"""IDyOM(Pearce の予期の統計モデル、Common Lisp)とのやり取り(T48。T62 で汎用の部分を idyom-bridge に切り出した)

出来事の形(Event・Sequence)、IDyOM の入力(:lisp)・出力・結果の TSV の読み書き、和声の切り口、SBCL の呼び出し(Idyom)は
別のリポジトリ idyom-bridge(../idyom-bridge、パッケージ idyom_bridge。pyproject.toml で editable に読み込む)にある。
このモジュールはそれをそのまま見せ、このリポジトリに固有の部分(結果の置き場所、楽譜の音符への対応、note_table の列。T50)だけを持つ。
IDyOM 本体の入れ方は idyom-bridge の docs/setup.md(この文書の docs/score_analysis/idyom.md の 1・2 節と同じ)。
"""
import bisect
import os

from idyom_bridge import core as _core
from idyom_bridge.core import (  # noqa: F401
    DEFAULT_ENV, LEGACY_MARKS, RESULT_COLUMNS, RESULT_MARK, RUN_SH, TIMEBASE, Event, Idyom, IdyomUnavailable, Sequence, Slice,
    attach, harmony_slices, harmony_table, list_sha1, melody_table, read_output, read_result, to_lisp, write_resampling)

from music_io import files


def write_result(path, rows, meta, overwrite_own=True):
    """結果の TSV を書く(idyom_bridge.core.write_result)。path がすでにあり、IDyOM の結果のファイルでなければ files.FileExists
    (このリポジトリのアプリと同じ形の例外。上書きしない)"""
    try:
        return _core.write_result(path, rows, meta, overwrite_own=overwrite_own)
    except FileExistsError:
        raise files.FileExists(path) from None


# ---- 結果の置き場所と音符への対応(楽曲分析アプリの IDyOM のタブ・note_table・演奏の分析アプリが読む。T50)

RESULT_STREAMS = ('melody', 'bass', 'harmony', 'harmony_pcset_rel', 'chord_d_rel', 'chord_a', 'chord_b', 'chord_d')
DEFAULT_SHOWN = ('melody', 'bass', 'chord_d_rel')    # 画面の既定で出す流れ(ほかは選んで足す)
HARMONY_STREAM = 'chord_d_rel'                       # note_table の idyom_harmony_* に使う流れ(和音名 D を主音からの相対にしたもの。T49 の勧め)
NOTE_TABLE_STREAMS = (('melody', 'melody'), ('bass', 'bass'), ('harmony', None))   # (列の名前の中の語, 流れ。None は HARMONY_STREAM)
IDYOM_COLS = ['idyom_melody_ic', 'idyom_melody_entropy', 'idyom_bass_ic', 'idyom_bass_entropy',
              'idyom_harmony_ic', 'idyom_harmony_entropy']


def default_dir(analysis_dir=None):
    """結果の既定の置き場所: <分析の置き場所>/idyom(その下に bcmcl/・pedb/ など。置き場所は一般に探す)"""
    from music_io import analysis_tsv
    return os.path.join(analysis_dir or analysis_tsv.DEFAULT_DIR, 'idyom')


def find_results(idyom_dir, stem):
    """idyom_dir の下(サブフォルダを含む)から、楽譜のファイル名(拡張子なし)stem の結果の TSV を探す。
    ファイル名は <stem>.<流れ>.tsv。戻り値: [{'set': idyom_dir からの相対のフォルダ(直下なら ''), 'streams': {流れ: パス}}](set の名前順)"""
    if not idyom_dir or not os.path.isdir(idyom_dir):
        return []
    out = []
    for d, _, names in sorted(os.walk(idyom_dir)):
        streams = {}
        for n in sorted(names):
            if n.startswith(stem + '.') and n.endswith('.tsv'):
                s = n[len(stem) + 1:-4]
                if s and '.' not in s:
                    streams[s] = os.path.join(d, n)
        if streams:
            out.append(dict(set=os.path.relpath(d, idyom_dir) if d != idyom_dir else '', streams=streams))
    return out


def stream_order(streams):
    """流れの並び: 既知の流れは RESULT_STREAMS の順、そのほかは名前順で後ろに"""
    return sorted(streams, key=lambda s: (RESULT_STREAMS.index(s) if s in RESULT_STREAMS else len(RESULT_STREAMS), s))


def note_positions(notes, tpqn):
    """musicxml.read の音符 {id: {stime, ...}} -> {音符 ID: 位置(四分音符)}"""
    return {i: n['stime'] / tpqn for i, n in notes.items() if n.get('stime') is not None}


def event_spans(rows, note_q):
    """結果の行 -> 出来事ごとの位置: [{q(頭の位置。新しく鳴った音符の最初)、end(q + dur、次の出来事の頭を超えない)、ic、entropy、
    ids(行の note_ids)、new_ids、phrase、label、pitch}]。
    楽譜の音符 ID から位置が分かる行はそれを使う。分からない行(タイの続きの音符に付いた和音名など、musicxml.read がつないで落とした音符)は、
    行の onset(結果の時刻)から求める(結果の onset と楽譜の位置の差は、分かる行の中央値。弱起の空白など)。どちらも分からなければ飛ばす"""
    evs, pend = [], []
    for r in rows:
        ids = r.get('new_ids') or r.get('note_ids') or ()
        qs = [note_q[i] for i in ids if i in note_q]
        e = dict(q=min(qs) if qs else None, end=0, ic=r.get('ic'), entropy=r.get('entropy'), ids=tuple(r.get('note_ids') or ()),
                 new_ids=tuple(r.get('new_ids') or ()), phrase=r.get('phrase', 0), label=r.get('label', ''),
                 pitch=r.get('pitch'), onset=r.get('onset'), dur=r['dur'] or 0)
        (evs if qs else pend).append(e)
    diffs = sorted(e['q'] - e['onset'] for e in evs if e['onset'] is not None)
    shift = diffs[len(diffs) // 2] if diffs else 0.0
    for e in pend:
        if e['onset'] is not None and diffs:
            e['q'] = e['onset'] + shift
            evs.append(e)
    evs.sort(key=lambda e: e['q'])
    for e in evs:
        e['end'] = e['q'] + e.pop('dur')
        e.pop('onset')
    for a, b in zip(evs, evs[1:]):
        a['end'] = min(a['end'], b['q'])
    return evs


def values_by_note(rows, note_q, by_id):
    """結果の行の IC・エントロピーを楽譜の音符に付ける: {音符 ID: (ic, entropy)}。
    by_id=True: 行の note_ids の音符に(旋律・バス。1 つの音符が 1 つの出来事)。
    by_id=False: 音符の発音の位置を含む出来事(切り口・和音。q <= 位置 < end)の値(和声。その音を含む切り口・和音)"""
    evs = event_spans(rows, note_q)
    out = {}
    if by_id:
        for e in evs:
            for i in e['ids']:
                out[i] = (e['ic'], e['entropy'])
        return out
    qs = [e['q'] for e in evs]
    for i, q in note_q.items():
        k = bisect.bisect_right(qs, q + 1e-9) - 1
        if k >= 0 and q < evs[k]['end'] - 1e-9:
            out[i] = (evs[k]['ic'], evs[k]['entropy'])
    return out


def note_columns(idyom_dir, xml_path, harmony_stream=HARMONY_STREAM, set_name=None):
    """楽譜(MusicXML)の音符 ID ごとの idyom_*(IDYOM_COLS)の列: {音符 ID: {列: 値}}。
    結果がなければ {}(note_table では空の列になる)。旋律・バスは出来事の音符に、和声は harmony_stream の、その音符の発音の位置を含む
    切り口・和音の値を付ける。流れの結果がないものは付けない。set_name: 結果の置き場所(find_results の set)。なければ最初の組"""
    stem = os.path.splitext(os.path.basename(xml_path))[0]
    sets = find_results(idyom_dir, stem)
    if set_name is not None:
        sets = [s for s in sets if s['set'] == set_name]
    if not sets:
        return {}
    from music_io import musicxml
    tpqn, notes, _, _ = musicxml.read(xml_path)
    nq = note_positions(notes, tpqn)
    streams, out = sets[0]['streams'], {}
    for word, s in NOTE_TABLE_STREAMS:
        s = s or harmony_stream
        if s not in streams:
            continue
        try:
            _, rows = read_result(streams[s])
        except (ValueError, OSError):
            continue
        for i, (ic, ent) in values_by_note(rows, nq, by_id=word != 'harmony').items():
            out.setdefault(i, {}).update({f'idyom_{word}_ic': ic, f'idyom_{word}_entropy': ent})
    return out
