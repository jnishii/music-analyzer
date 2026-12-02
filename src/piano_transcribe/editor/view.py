"""共有用 HTML(見るだけの1枚の HTML)の組み立て

修正後のピアノロール(音符・ペダル)・違いの一覧と判定・楽譜2つの SVG・発音時刻の確認の件数・
処理の記録を、1つの HTML にまとめる。外部のファイル・CDN は参照しない(サーバーなしで開ける)。
画面は static/view.html(骨組みと CSS)と static/view.js(描画と再生)。編集の画面(app.js)は再利用せず、
見るための小さな JS を別に持つ(app.js はサーバーへの fetch を前提に作られているため)。
録音は任意で埋め込む(ffmpeg があれば mp3 に縮め、なければ WAV のまま)。
"""
import base64
import json
import os
import shutil
import subprocess
import tempfile
import time

STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static')
MP3_BITRATE = '128k'
NOTE_KEYS = ('id', 'on', 'off', 'pitch', 'vel', 'src', 'edited', 'weak')
KIND_LABEL = {'missing': '抜け', 'extra': '余分', 'pitch': '弾き間違い', 'rhythm': 'リズム'}


def json_for_script(obj):
    """<script> の中に置ける JSON(< > & と U+2028/2029 をエスケープして、要素を抜け出せないようにする)"""
    text = json.dumps(obj, ensure_ascii=False)
    for ch, esc in (('<', '\\u003c'), ('>', '\\u003e'), ('&', '\\u0026'), (' ', '\\u2028'), (' ', '\\u2029')):
        text = text.replace(ch, esc)
    return text


def embed_audio(wav_path):
    """録音を埋め込む形にする。戻り値は dict(b64, mime, format, bytes, original_bytes)。
    ffmpeg があれば mp3(失敗したら WAV のまま)"""
    original = os.path.getsize(wav_path)
    ff = shutil.which('ffmpeg')
    if ff is not None:
        with tempfile.TemporaryDirectory() as td:
            mp3 = os.path.join(td, 'audio.mp3')
            r = subprocess.run([ff, '-nostdin', '-y', '-v', 'error', '-i', wav_path, '-vn', '-codec:a', 'libmp3lame',
                                '-b:a', MP3_BITRATE, mp3], capture_output=True, text=True)
            if r.returncode == 0 and os.path.exists(mp3):
                data = open(mp3, 'rb').read()
                return dict(b64=base64.b64encode(data).decode('ascii'), mime='audio/mpeg', format='mp3',
                            bytes=len(data), original_bytes=original)
    data = open(wav_path, 'rb').read()
    return dict(b64=base64.b64encode(data).decode('ascii'), mime='audio/wav', format='wav',
                bytes=len(data), original_bytes=original)


def onset_summary(checks):
    """発音時刻の確認の件数: 確認した音・動かした音・候補を採用した音・不明の印"""
    checks = checks or {}
    moved = sum(1 for c in checks.values() if abs(float(c.get('after', 0)) - float(c.get('before', 0))) > 1e-4)
    cand = sum(1 for c in checks.values() if str(c.get('how', '')).startswith('candidate'))
    unclear = sum(1 for c in checks.values() if c.get('unclear'))
    return dict(total=len(checks), moved=moved, candidate=cand, unclear=unclear)


def info_rows(meta, extra):
    """meta.json の主な項目を [見出し, 値] の並びにする(画面に出す)。パスは出さない"""
    rows = [[k, str(v)] for k, v in extra]
    t = (meta or {}).get('transcription') or {}
    if t:
        rows.append(['採譜の日時', t.get('at') or ''])
        if t.get('checkpoint'):
            rows.append(['採譜モデルの重み', t['checkpoint']])
        rows.append(['発音 / 候補のしきい値', f"{t.get('model_threshold')} / {t.get('cand_threshold')}"])
        if t.get('device'):
            rows.append(['デバイス', t['device']])
    e = (meta or {}).get('edits') or {}
    if e:
        rows.append([f"修正の件数(保存 {e.get('saved_at', '')})", ''])
        for label, key in (('モデルの音を削除', 'deleted'), ('移動', 'moved'), ('音高の変更', 'pitch_changed'),
                           ('長さの変更', 'length_changed'), ('却下した候補', 'rejected_candidates'),
                           ('違いの判定', 'judgment_total'), ('発音時刻の確認', 'onset_checks')):
            if e.get(key) is not None:
                rows.append(['- ' + label, str(e[key])])
    s = (meta or {}).get('start') or {}
    if s:
        lag = s.get('applied_lag')
        rows.append(['出発点の MIDI', '録音とのずれを補正した(%+.0f ms)' % (lag * 1000) if lag else '補正なし'])
    return rows


def build(data):
    """data: dict(name, duration, notes, pedal, diffs, measures, original_svg, performance_svg, judgments, onset,
    info, note, audio(embed_audio の結果か None))。戻り値は HTML の文字列"""
    notes = [{k: n[k] for k in NOTE_KEYS if k in n} for n in data['notes']]
    judg = {k: v.get('status') for k, v in (data.get('judgments') or {}).items()}
    diffs = [dict(d, judgment=judg.get(d['key'])) for d in data.get('diffs', [])]
    audio = data.get('audio')
    embed = dict(name=data['name'], exported_at=time.strftime('%Y-%m-%d %H:%M'), duration=data['duration'],
                 notes=notes, pedal=data.get('pedal', []), diffs=diffs, measures=data.get('measures', []),
                 original_svg=data.get('original_svg'), performance_svg=data.get('performance_svg'),
                 onset=data.get('onset'), info=data.get('info', []), note=data.get('note', ''),
                 kind_label=KIND_LABEL, audio=audio['b64'] if audio else None,
                 audio_mime=audio['mime'] if audio else None)
    page = open(os.path.join(STATIC, 'view.html'), encoding='utf-8').read()
    js = open(os.path.join(STATIC, 'view.js'), encoding='utf-8').read()
    title = (data['name'] or '').replace('&', '&amp;').replace('<', '&lt;')
    page = page.replace('<title>採譜の確認(見るだけ)</title>', f'<title>{title} - 採譜の確認(見るだけ)</title>', 1)
    return (page.replace('<!--VIEW_DATA-->', '<script>window.VIEW = ' + json_for_script(embed) + ';</script>', 1)
                .replace('<!--VIEW_JS-->', '<script>\n' + js + '\n</script>', 1))
