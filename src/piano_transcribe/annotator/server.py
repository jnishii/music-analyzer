"""採譜の確認・修正用の GUI(ブラウザで開く)のサーバー

流れ: 録音(WAV)を読み込む -> 採譜モデル(Transkun)で MIDI を作る -> 録音と MIDI を再生して確かめる ->
      ピアノロールで間違いを直す -> 直した音を録音に合わせて詰め直す(refine.py) -> MIDI に保存
音符とペダルは Transkun、録音の手がかり(再調整・見落としの候補・提案の根拠)は Kong のフレームごとの出力を使う
(combine.py で Transkun の時刻とベロシティの尺度に換算)。以前の Kong だけのプロジェクトもそのまま開ける。
楽譜(MusicXML)を指定すると、楽譜と照合して違いと補正の提案を出し(score.py)、元の楽譜と
MIDI から書き起こした楽譜を並べて表示する。違いごとの判定は project.json に残る。
楽譜の機能には music21 と verovio が必要(なければ楽譜なしで動く)。

起動: python3 scripts/transcribe/annotator.py [--port 8765] [--projects output/annotator]
      ブラウザで http://127.0.0.1:8765/ を開く

作業の単位は「プロジェクト」(<projects>/<名前>/)。中身:
  audio.wav     録音の複製(WAV 以外は ffmpeg で PCM 24bit の WAV に変換したもの)
  source.json   元の録音の記録(元のパス・大きさ・更新時刻・SHA-1・変換したか。同じ録音の判定に使う)
  model.npz     採譜モデルの結果(音符・ペダル・見落としの候補・フレームごとの出力。Transkun が基本なら base・Kong の音符・換算も)。採譜し直すと前のものは model.npz.bak
  score.xml     楽譜(MusicXML の複製。指定したときだけ)
  start.mid     出発点の MIDI の複製(作るときに MIDI を指定したときだけ。start.py)。画面の最初の音符・ペダルはこれ
  project.json  修正後の音符・ペダル・削除した音・違いごとの判定・発音時刻の確認(onset_checks、onset_eval.py)・保存時刻
  meta.json     処理条件と修正の件数: "transcription"(採譜のとき)・"edits"(保存のとき)・"exports"(MIDI の書き出し)・
                "mix_exports"(合成音源の書き出し)・"view_exports"(共有用 HTML の書き出し)・"start"(出発点の MIDI の元のパス・ずれの推定と補正)・
                "onset_eval"(発音時刻の確認の件数と、手法ごとの人の時刻との差の中央値。保存のとき)。互いに消さない。
                採譜し直すと、前の "transcription" を "transcription_history" に積む
  <名前>.mid    保存した MIDI
標準ライブラリの http.server だけで動く。外部に公開しない(127.0.0.1 で待ち受ける)前提。

ファイルの書き込みは music_io.files を使い、元からあるファイルを確かめずに上書きしない。
  - 書き出し先にファイルがあれば files.FileExists を投げる。do_GET / do_POST の except 節で
    409 と {error, exists: {path, size, mtime}, suggestion, ...} に変える(変換はそこだけ)
  - 上書きの指定: JSON の本文なら "overwrite": true、生のバイト列の本文なら ?overwrite=1(_overwrite)
  - project.json: load の応答の saved_mtime(なければ null)を、save の要求に base_mtime として送り返す。
    今の更新時刻と違えば 409(別の画面で保存されている)。保存の前に project.json.bak に1世代前を残す
    (自動保存 auto は照合だけ行い、.bak も MIDI も作らない)
"""
import contextlib
import io
import json
import mimetypes
import os
import re
import shutil
import tempfile
import threading
import time
import traceback
import urllib.parse
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np

from alignment import notation
from music_io import audio, files, midi, webutil
from piano_transcribe import combine, onset_check, onset_eval, refine
from piano_transcribe.annotator import analysis, edits, start, view

STATIC = os.path.abspath(os.path.join(os.path.dirname(__file__), 'static'))
SCORE_EXTS = ('.xml', '.musicxml', '.mxl')
MIDI_EXTS = ('.mid', '.midi')
CAND_THRESHOLD = 0.1  # 見落としの候補を Kong の出力から取り出す発音のしきい値(モデルの既定は 0.3)
MODELS = ('transkun', 'kong')   # 音符とペダルに使う採譜モデル(先頭が既定)
NOT_OUTPUT = ('notes', 'pedal', 'cand', 'duration', 'base')  # model.npz のうち、録音の手がかりとして使わないもの


def base_model(z):
    """model.npz の音符のもとのモデル。記録がなければ Kong(T64 より前のプロジェクト)"""
    return str(z['base']) if 'base' in z.files else 'kong'


def safe_name(s):
    s = os.path.splitext(os.path.basename(s))[0]
    return re.sub(r'[^\w.-]+', '_', s).strip('._') or 'untitled'


# verovio は(プロセスで)最初に使ったスレッドでしか正しく動かないので、楽譜の描画はプロセスで1本のスレッドで行う
# (演奏の分析アプリ・score_viewer と共有する。alignment/notation.py)
RENDER_THREAD = notation.RENDER_THREAD


class Store:
    """プロジェクトの保存場所と、採譜の実行(裏で1つずつ)"""

    def __init__(self, root, dir=None, viewer_url='http://127.0.0.1:8766/'):
        self.viewer_url = viewer_url  # 楽譜と演奏の比較の画面(URL を組み立てるだけ。import しない)
        self.root = os.path.abspath(root)
        self.dir = os.path.abspath(dir or os.getcwd())  # ファイル選択の起点(画面は別の作業で)
        os.makedirs(self.root, exist_ok=True)
        self.jobs = {}
        self.lock = threading.Lock()
        self.transcriber = None  # Kong(フレームごとの出力)
        self.main = None  # Transkun(音符とペダル)
        self.outputs = {}  # 名前 -> フレームごとの出力(最近使った2つ)
        self.audios = {}  # 名前 -> (録音の標本, 標本化周波数)(最近使った2つ。発音時刻の確認用)
        self.render_thread = RENDER_THREAD
        self.analysis_dir = None  # 楽譜分析の TSV の置き場所(None なら score_analysis の既定 output/score_analysis)

    def path(self, name, *parts):
        name = safe_name(name)
        return os.path.join(self.root, name, *parts)

    def list(self):
        out = []
        for name in sorted(os.listdir(self.root)):
            d = os.path.join(self.root, name)
            if not os.path.isdir(d):
                continue
            info = dict(name=name, ready=os.path.exists(os.path.join(d, 'model.npz')),
                        saved=os.path.exists(os.path.join(d, 'project.json')))
            # 「開く」画面の一覧用: 元の録音のファイル名、楽譜・出発点の MIDI の有無、最後に触った時刻
            info['score'] = os.path.exists(os.path.join(d, 'score.xml'))
            info['start'] = os.path.exists(os.path.join(d, 'start.mid'))
            try:
                info['source'] = os.path.basename(json.load(open(os.path.join(d, 'source.json'), encoding='utf-8')).get('path') or '')
            except (OSError, ValueError):
                info['source'] = ''
            times = [os.path.getmtime(os.path.join(d, f)) for f in ('project.json', 'model.npz', 'audio.wav')
                     if os.path.exists(os.path.join(d, f))]
            info['mtime'] = max(times) if times else None
            job = self.jobs.get(name)
            if job and job['state'] != 'ready':
                info['state'] = job['state']
            out.append(info)
        return out

    def find_by_sha1(self, sha1, size, midi_sha1=None):
        """同じ録音(SHA-1 が同じ)のプロジェクトの名前。なければ None。
        source.json のあるものはその sha1 と、ないもの(古いプロジェクト)は audio.wav の SHA-1 と比べる
        (元の録音が WAV なら一致する。大きさが違えば計算しない)。
        midi_sha1 を指定したら、同じ MIDI を出発点にしたプロジェクト(meta.json の start.sha1)だけを探す"""
        for name in sorted(os.listdir(self.root)):
            d = os.path.join(self.root, name)
            if midi_sha1 is not None and (self.read_meta(name).get('start') or {}).get('sha1') != midi_sha1:
                continue
            sj = os.path.join(d, 'source.json')
            try:
                if os.path.exists(sj):
                    same = json.load(open(sj, encoding='utf-8')).get('sha1') == sha1
                else:
                    wav = os.path.join(d, 'audio.wav')
                    same = os.path.isfile(wav) and os.path.getsize(wav) == size and audio.sha1_file(wav) == sha1
            except (OSError, ValueError):
                continue
            if same and (os.path.exists(os.path.join(d, 'model.npz')) or name in self.jobs):
                return name
        return None

    def upload_check(self, name, size):
        """録音を送る前の確認。同じファイル名・大きさの録音から作ったプロジェクト(same。送れば開き直すだけ)と、
        同じ名前のプロジェクト(clash。別の録音なら -2 などで作られる)を返す。数十 MB を送る前に確かめるためのもの"""
        same, base = [], safe_name(name)
        for n in sorted(os.listdir(self.root)):
            try:
                src = json.load(open(os.path.join(self.root, n, 'source.json'), encoding='utf-8'))
            except (OSError, ValueError):
                continue
            if os.path.basename(src.get('path') or '') == os.path.basename(name) and src.get('size') == size:
                same.append(n)
        clash = os.path.exists(self.path(base, 'audio.wav')) and base not in same
        return dict(same=same, clash=base if clash else None)

    def _source_index(self):
        """元の録音のパス -> [(大きさ, 更新時刻, プロジェクト名)](source.json から。SHA-1 は使わない)"""
        idx = {}
        for name in sorted(os.listdir(self.root)):
            d = os.path.join(self.root, name)
            try:
                src = json.load(open(os.path.join(d, 'source.json'), encoding='utf-8'))
            except (OSError, ValueError):
                continue
            if src.get('path') and (os.path.exists(os.path.join(d, 'model.npz')) or name in self.jobs):
                idx.setdefault(src['path'], []).append((src.get('size'), src.get('mtime'), name))
        return idx

    def browse(self, dir=None):
        """フォルダの中身: フォルダ・録音・楽譜・MIDI(隠しファイルは除く)。
        録音には、パス・大きさ・更新時刻が source.json と一致するプロジェクトの名前を付ける(一致しなければ SHA-1 は計算しない)"""
        d = os.path.abspath(os.path.expanduser(dir)) if dir else self.dir
        if not os.path.isdir(d):
            raise ValueError(f'フォルダがありません: {d}')
        try:
            children = sorted(os.scandir(d), key=lambda e: e.name.lower())
        except PermissionError:
            raise ValueError(f'このフォルダは読めません: {d}')
        idx = self._source_index()
        dirs, items = [], []
        for e in children:
            if e.name.startswith('.'):
                continue
            try:
                if e.is_dir():
                    dirs.append(e.name)
                    continue
                if not e.is_file():
                    continue
                ext = os.path.splitext(e.name)[1].lower()
                kind = ('audio' if ext in audio.AUDIO_EXTS else 'score' if ext in SCORE_EXTS
                        else 'midi' if ext in MIDI_EXTS else None)
                if kind is None:
                    continue
                st = e.stat()
            except OSError:
                continue
            item = dict(name=e.name, kind=kind, size=st.st_size, mtime=st.st_mtime)
            if kind == 'audio':
                for size, mtime, pname in idx.get(os.path.join(d, e.name), []):
                    if size == st.st_size and mtime is not None and abs(mtime - st.st_mtime) < 1e-3:
                        item['project'] = pname
                        break
            items.append(item)
        parent = os.path.dirname(d)
        return dict(dir=d, parent=parent if parent != d else None, dirs=dirs, files=items)

    def create(self, name, wav_src=None, data=None, midi_src=None):
        """録音(WAV のほか ffmpeg で読める形式)からプロジェクトを作り、採譜を始める。
        同じ録音(SHA-1 が同じ)のプロジェクトがあればそれを開く。元の録音の情報は source.json に残す。
        data(アップロード)の拡張子は name のものを使う。
        midi_src(任意): 出発点にする MIDI。start.mid に複製し(元は書き換えない)、元のパスなどを meta.json の
        "start" に残す。このときは、同じ録音で同じ MIDI を出発点にしたプロジェクトだけを開き直す"""
        ext = os.path.splitext(wav_src if data is None else name)[1].lower() or '.wav'
        if ext not in audio.AUDIO_EXTS:
            raise audio.ConvertError(f'対応していない録音の形式です({ext})。対応: ' + ' '.join(audio.AUDIO_EXTS))
        midi_info = None
        if midi_src is not None:
            midi_src = os.path.abspath(os.path.expanduser(midi_src))
            if not os.path.isfile(midi_src):
                raise ValueError(f'MIDI のファイルがありません: {midi_src}')
            try:
                sn, sp = start.read_start(midi_src)
            except Exception as e:
                raise ValueError(f'MIDI として読めません: {e}')
            if not len(sn):
                raise ValueError(f'MIDI に音符がありません: {midi_src}')
            st = os.stat(midi_src)
            midi_info = dict(path=midi_src, size=st.st_size, mtime=st.st_mtime, sha1=audio.sha1_file(midi_src),
                             n_notes=int(len(sn)), n_pedal=int(len(sp)))
        with tempfile.TemporaryDirectory() as tmpdir:
            if data is not None:
                src = os.path.join(tmpdir, 'upload' + ext)  # ffmpeg が形式を見分けられるよう拡張子を付ける
                with open(src, 'wb') as f:
                    f.write(data)
                info = dict(path=os.path.basename(name), size=len(data), mtime=None)
            else:
                src = wav_src
                st = os.stat(src)
                info = dict(path=os.path.abspath(src), size=st.st_size, mtime=st.st_mtime)
            sha1 = audio.sha1_file(src)
            found = self.find_by_sha1(sha1, info['size'], midi_info and midi_info['sha1'])
            if found:
                return found
            base, k = safe_name(name), 1
            name = base
            while os.path.exists(self.path(name, 'audio.wav')):
                k += 1
                name = f'{base}-{k}'
            d = self.path(name)
            made = not os.path.exists(d)
            os.makedirs(d, exist_ok=True)
            dst = os.path.join(d, 'audio.wav')  # 新しいフォルダ(または audio.wav のないフォルダ)にだけ書く
            try:
                converted = not (ext == '.wav' and audio.is_plain_wav(src))
                if converted:
                    audio.convert_to_wav(src, dst)
                else:
                    files.copy_file(src, dst)
                try:
                    x, sr = audio.load_wav(dst)  # 読めるかを先に確かめる
                except Exception as e:
                    raise ValueError(f'WAV として読めません(PCM 16/24/32bit のみ対応): {e}')
                files.write_text(os.path.join(d, 'source.json'), json.dumps(
                    dict(info, sha1=sha1, converted=converted), ensure_ascii=False, indent=1))
                if midi_info:
                    files.copy_file(midi_src, os.path.join(d, 'start.mid'))
                    self.update_meta(name, 'start', midi_info)
            except BaseException:
                if made:
                    shutil.rmtree(d, ignore_errors=True)
                else:
                    for p in (dst, os.path.join(d, 'start.mid')) if midi_info else (dst,):
                        if os.path.exists(p):
                            os.remove(p)
                raise
        self.jobs[name] = dict(state='queued', done=0, total=0, started=time.time(), message='順番待ち',
                               duration=len(x) / sr)
        threading.Thread(target=self._transcribe, args=(name,), daemon=True).start()
        return name

    def _transcribe(self, name, onset_threshold=None, cand_threshold=CAND_THRESHOLD, device=None,
                    reuse_output=False, merge=None, model=MODELS[0]):
        """採譜して model.npz を書く(裏のスレッドで動く。進み具合は self.jobs[name])。
        採譜し直すとき(T08):
          onset_threshold  発音のしきい値(None ならモデルの既定 0.3 のまま)。cand_threshold は見落としの候補の
          device           採譜モデルのデバイス(None なら今のまま)
          reuse_output     Kong を走らせず、model.npz のフレームごとの出力から、しきい値だけ変えて決め直す
          model            音符とペダルに使うモデル。transkun なら、Kong の出力は手がかりだけに使い、onset_threshold は使わない。
                           reuse_output で、前も Transkun なら音符は model.npz のまま、前が Kong なら Transkun だけ走らせる
          merge            新しい結果 dict(notes, cand, pedal) を受け、model.npz を書いたあとに呼ぶ関数を返す関数。
                           model.npz を書く前に呼ぶので、そこで失敗すれば何も書き換わらない
        model.npz がすでにあれば model.npz.bak に残してから置き換える。meta.json の前の "transcription" は
        "transcription_history" に積む"""
        job = self.jobs[name]

        class Progress(io.TextIOBase):
            def write(self, s):
                m = re.search(r'Segment (\d+) / (\d+)', s)
                if m:
                    job['done'], job['total'] = int(m.group(1)) + 1, int(m.group(2)) + 1
                return len(s)
        with self.lock:  # モデルは1つなので、採譜は1つずつ
            try:
                from piano_transcribe import kong
                npz = self.path(name, 'model.npz')
                stereo, sr = audio.load_wav(self.path(name, 'audio.wav'), mono=False)
                x = stereo.mean(1)
                extra = {}
                prev = self.read_meta(name).get('transcription')
                t0 = time.time()
                if reuse_output:
                    job.update(state='running', message='モデルの出力から決め直し中', started=time.time())
                    z = np.load(npz)
                    out = {k: z[k].astype(np.float32) for k in kong.OUTPUT_KEYS if k in z.files}
                    notes, pedal = kong.events_from_output(out, onset_threshold=onset_threshold or 0.3)
                    if base_model(z) == 'kong':
                        pedal = z['pedal']   # ペダルは発音のしきい値に関係しない
                    main = (z['notes'], z['pedal']) if model == base_model(z) == 'transkun' else None
                else:
                    main = None
                    if self.transcriber is None:
                        job.update(state='loading', message='採譜モデル(Kong)を読み込み中')
                        with contextlib.redirect_stdout(Progress()):
                            self.transcriber = kong.Transcriber(device=device)
                    elif device and getattr(self.transcriber, 'device', device) != device:
                        self.transcriber.to(device)
                    job.update(state='running', message='採譜中' if model == 'kong' else '採譜中(1/2 Kong: 録音の手がかり)',
                               started=time.time())
                    with contextlib.redirect_stdout(Progress()):
                        notes, pedal, out = self.transcriber.transcribe(x, sr, keep_output=True)
                    if model == 'kong' and onset_threshold not in (None, 0.3):   # 既定のしきい値ならモデルの結果のまま
                        notes, _ = kong.events_from_output(out, onset_threshold=onset_threshold)
                cand, _ = kong.events_from_output(out, onset_threshold=cand_threshold)
                if model == 'transkun':
                    if reuse_output:   # 換算と一致の判定には、既定のしきい値の Kong の音符を使う
                        notes, _ = kong.events_from_output(out)
                    kong_notes = notes
                    notes, pedal = main or self._transcribe_main(job, stereo, sr)
                    conv = combine.fit(notes, kong_notes)
                    cand = combine.to_base(cand, conv)
                    extra = dict(conv, base='transkun', kong_notes=combine.to_base(kong_notes, conv))
                cand = _new_candidates(cand, notes)
                after = merge(dict(notes=notes, cand=cand, pedal=pedal)) if merge else None
                files.backup(npz)
                with files.writing(npz, overwrite=True) as tmp, open(tmp, 'wb') as f:  # annotator 自身のファイル
                    np.savez_compressed(f, notes=notes, pedal=pedal, cand=cand, duration=len(x) / sr,
                                        **extra, **{k: v.astype(np.float16) for k, v in out.items()})
                self.outputs.pop(name, None)
                if reuse_output:
                    info = dict(prev or {}, at=time.strftime('%Y-%m-%d %H:%M:%S'),
                                elapsed_seconds=round(time.time() - t0, 2))
                else:
                    info = _transcription_info(self.transcriber, len(x) / sr, time.time() - t0)
                info.update(cand_threshold=cand_threshold, model=model, transkun=_transkun_version() if model == 'transkun' else None,
                            model_threshold=None if model == 'transkun' else onset_threshold or 0.3,
                            reused_output=bool(reuse_output), notes=len(notes), candidates=len(cand))
                if after:
                    info['retranscribe'] = after()
                if prev:
                    meta = self.read_meta(name)
                    self.update_meta(name, 'transcription_history', meta.get('transcription_history', []) + [prev])
                self.update_meta(name, 'transcription', info)
                if os.path.exists(self.path(name, 'start.mid')):
                    job.update(message='出発点の MIDI と録音のずれを推定中')
                    self.estimate_start_lag(name, notes)   # 採譜し直したときも推定し直す(保存の前なら、補正も選び直す)
                job.update(state='ready', message='完了')
            except Exception as e:  # 画面に理由を出す
                traceback.print_exc()
                job.update(state='error', message=f'{type(e).__name__}: {e}')

    def _transcribe_main(self, job, x, sr):
        """Transkun で音符とペダルを求める(x は [標本, チャンネル])。デバイスは transkun の既定(cuda > mps > cpu)"""
        from piano_transcribe import transkun
        if self.main is None:
            job.update(message='採譜モデル(Transkun)を読み込み中', done=0, total=0)
            self.main = transkun.Transcriber()
        job.update(state='running', message='採譜中(2/2 Transkun: 音符とペダル)', done=0, total=0)
        return self.main.transcribe(x, sr, lambda n, total: job.update(done=n, total=total))

    def retranscribe_info(self, name):
        """採譜し直す画面の既定値: 今のしきい値・デバイス、使えるデバイス、保存してある修正の件数"""
        from piano_transcribe import kong
        from piano_transcribe.annotator import retranscribe
        z = np.load(self.path(name, 'model.npz'))
        tr = self.read_meta(name).get('transcription') or {}
        pj = self.path(name, 'project.json')
        saved = json.load(open(pj, encoding='utf-8')) if os.path.exists(pj) else None
        base = self.start_base(name, z)
        edited = (retranscribe.summarize(saved, dict(notes=z['notes'], cand=z['cand'], pedal=z['pedal'])) if base is None
                  else retranscribe.summarize_start(saved, *base[:3]))
        return dict(model=base_model(z), models=list(MODELS), onset_threshold=tr.get('model_threshold') or 0.3,
                    cand_threshold=tr.get('cand_threshold', CAND_THRESHOLD),
                    device=(tr.get('device') or '').split(':')[0] or None, devices=kong.available_devices(),
                    has_output=all(k in z.files for k in ('reg_onset_output', 'frame_output', 'velocity_output')),
                    edits=edited, start=base is not None,
                    saved_mtime=os.path.getmtime(pj) if saved is not None else None)

    def retranscribe(self, name, body):
        """採譜し直す(T08)。body: model(空なら変えない), onset_threshold(Kong のときだけ), cand_threshold,
        device(Kong のデバイス。空なら変えない), keep(修正を残すか),
        base_mtime(読み込んだときの project.json の更新時刻。違えば FileExists), overwrite。
        デバイスを変えないときは、採譜モデルを走らせずに model.npz の出力から決め直す(速い)。
        project.json があれば、修正を残す(retranscribe.merge)か捨てる(新しい結果のまま)かして保存し直す
        (save と同じく project.json.bak を残す)"""
        from piano_transcribe.annotator import retranscribe
        name = safe_name(name)
        if not os.path.exists(self.path(name, 'model.npz')):
            raise ValueError('まだ採譜されていません')
        job = self.jobs.get(name)
        if job and job['state'] not in ('ready', 'error'):
            raise ValueError('採譜中です。終わってからやり直してください')
        th = lambda k, d: float(body[k]) if body.get(k) not in (None, '') else d
        onset, cand = th('onset_threshold', 0.3), th('cand_threshold', CAND_THRESHOLD)
        for v in (onset, cand):
            if not 0 < v < 1:
                raise ValueError(f'しきい値は 0 より大きく 1 より小さい値にしてください({v})')
        device = body.get('device') or None
        tr = self.read_meta(name).get('transcription') or {}
        reuse = device is None or device == (tr.get('device') or '').split(':')[0]   # 'mps:0' と 'mps' は同じ
        z = np.load(self.path(name, 'model.npz'))
        model = body.get('model') or base_model(z)
        if model not in MODELS:
            raise ValueError(f'採譜モデルは {"・".join(MODELS)} のどれかです: {model}')
        if reuse and 'reg_onset_output' not in z.files:
            raise ValueError('model.npz にフレームごとの出力がないので、デバイスを選んで採譜し直してください')
        if not reuse:
            from piano_transcribe import kong
            if device not in kong.available_devices():
                raise ValueError(f'このデバイスは使えません: {device}')
        pj = self.path(name, 'project.json')
        if os.path.exists(pj) and not body.get('overwrite'):
            base = body.get('base_mtime')
            if base is None or abs(float(base) - os.path.getmtime(pj)) > 1e-6:
                raise files.FileExists(pj, '別の画面で保存されています。読み直してから採譜し直してください', suggestion=None)
        keep = bool(body.get('keep', True))
        old = dict(notes=z['notes'], cand=z['cand'], pedal=z['pedal'])
        start_old = self.start_base(name, z)   # 出発点の MIDI があれば、音符のもとは MIDI のまま

        def merge(new):
            if not os.path.exists(pj):
                return lambda: dict(keep=keep, project=False)
            saved = json.load(open(pj, encoding='utf-8'))
            if start_old is not None:
                offered = self.start_base(name, new)[2]
                if keep:
                    proj, count = retranscribe.merge_start(saved, start_old[2], offered)
                else:
                    proj = retranscribe.fresh_start(*start_old[:2], offered)
                    count = dict(discarded=retranscribe.summarize_start(saved, *start_old[:3]))
            elif keep:
                proj, count = retranscribe.merge(saved, old, new)
            else:
                proj, count = retranscribe.fresh(new), dict(discarded=retranscribe.summarize(saved, old))

            def after():
                self.save(name, dict(proj, overwrite=True))   # project.json.bak・MIDI・"edits" も save と同じ
                return dict(count, keep=keep, project=True)
            return after
        self.jobs[name] = dict(state='queued', done=0, total=0, started=time.time(), message='順番待ち',
                               duration=float(z['duration']))
        threading.Thread(target=self._transcribe, args=(name,), daemon=True,
                         kwargs=dict(onset_threshold=onset, cand_threshold=cand, device=device,
                                     reuse_output=reuse, merge=merge, model=model)).start()
        return dict(name=name, reuse_output=reuse, model=model)

    def estimate_start_lag(self, name, model_notes):
        """出発点の MIDI と録音のずれを推定して meta.json の start.estimate に書く(失敗しても採譜は成功させる)。
        補正するかの選択(start.applied_lag)は、推定し直したら選び直す。ただし project.json を保存した後は
        変えない(保存した音符はすでに補正した、またはしない時刻になっている)"""
        try:
            sn, _ = start.read_start(self.path(name, 'start.mid'))
            est = start.estimate_lag(sn, model_notes)
        except Exception as e:
            traceback.print_exc()
            est = dict(lag=None, error=f'{type(e).__name__}: {e}')
        info = dict(self.read_meta(name).get('start') or {}, estimate=est)
        if not os.path.exists(self.path(name, 'project.json')):
            info['applied_lag'] = None
        info.setdefault('applied_lag', None)
        self.update_meta(name, 'start', info)
        return info

    def start_base(self, name, z):
        """出発点の MIDI のプロジェクトなら (音符, ペダル, 候補 [(id, 行)], meta の start)。でなければ None。
        音符とペダルは、補正すると選んだずれ(applied_lag)を引いたもの"""
        p = self.path(name, 'start.mid')
        if not os.path.exists(p):
            return None
        info = self.read_meta(name).get('start') or {}
        sn, sp = start.shifted(*start.read_start(p), info.get('applied_lag') or 0.0)
        return sn, sp, start.candidates(sn, z['notes'], z['cand']), info

    def set_start_lag(self, name, apply):
        """推定したずれで補正するか(apply)を meta.json の start.applied_lag に残す(補正しないなら 0)。
        project.json を保存した後は変えない(保存した音符はすでにどちらかの時刻になっている)"""
        if not os.path.exists(self.path(name, 'start.mid')):
            raise ValueError('このプロジェクトは MIDI を出発点にしていません')
        if os.path.exists(self.path(name, 'project.json')):
            raise ValueError('保存した後は、ずれの補正を変えられません')
        info = self.read_meta(name).get('start') or {}
        lag = (info.get('estimate') or {}).get('lag')
        if apply and lag is None:
            raise ValueError('ずれを推定できなかったので、補正できません')
        info['applied_lag'] = float(lag) if apply else 0.0
        self.update_meta(name, 'start', info)
        return info

    def read_meta(self, name):
        p = self.path(name, 'meta.json')
        if not os.path.exists(p):
            return {}
        try:
            return json.load(open(p, encoding='utf-8'))
        except ValueError:
            return {}

    def update_meta(self, name, key, value):
        """meta.json の項目 key だけを置き換える(ほかの項目は残す)。meta.json は annotator 自身のファイル"""
        meta = self.read_meta(name)
        meta[key] = value
        files.write_text(self.path(name, 'meta.json'), json.dumps(meta, ensure_ascii=False, indent=1), overwrite=True)
        return meta

    # 書き出しの種類ごとの設定: (meta.json の項目, 名前の末尾, 拡張子)。
    # 名前の末尾 _annotated は、このアプリで書き出したことを示す(元からあるファイル、例えば PEDB の
    # Disklavier の MIDI <録音の名前>.mid と名前がぶつからないようにする)
    EXPORTS = dict(midi=('exports', '_annotated', ('.mid', '.midi')),
                   mix=('mix_exports', '_annotated_mix', ('.wav',)),
                   view=('view_exports', '_annotated_view', ('.html', '.htm')))

    def export_default(self, name, kind='midi'):
        """書き出し先の既定。前回の書き出し先 > 元の録音の隣の <録音の名前>_annotated.mid
        (合成音源は <録音の名前>_annotated_mix.wav、共有用 HTML は <録音の名前>_annotated_view.html) >
        (元の場所が分からない・なくなったときは)プロジェクトのフォルダの <名前>_annotated.mid など。
        プロジェクトのフォルダの <名前>.mid は「保存」の MIDI なので使わない"""
        key, tail, exts = self.EXPORTS[kind]
        exports = self.read_meta(name).get(key) or []
        if exports and exports[-1].get('path'):
            return exports[-1]['path']
        try:
            src = json.load(open(self.path(name, 'source.json'), encoding='utf-8')).get('path') or ''
        except (OSError, ValueError):
            src = ''
        if os.path.isabs(src) and os.path.isdir(os.path.dirname(src)):  # アップロードはファイル名だけ
            return os.path.splitext(src)[0] + tail + exts[0]
        return self.path(name, safe_name(name) + tail + exts[0])

    def export_target(self, raw, kind='midi'):
        """書き出し先のパスの確かめ(絶対パス・拡張子を補う・フォルダがあるか)。問題があれば ValueError(フォルダは作らない)"""
        exts = self.EXPORTS[kind][2]
        path = os.path.expanduser(str(raw or '').strip())
        if not path:
            raise ValueError('書き出し先のパスがありません')
        if not os.path.isabs(path):
            raise ValueError(f'書き出し先は絶対パスで指定してください: {path}')
        if os.path.splitext(path)[1].lower() not in exts:
            path += exts[0]
        if not os.path.isdir(os.path.dirname(path)):
            raise ValueError(f'書き出し先のフォルダがありません: {os.path.dirname(path)}')
        if os.path.isdir(path):
            raise ValueError(f'書き出し先がフォルダです: {path}')
        return path

    def written_by_app(self, path):
        """path が、このアプリが書き出したファイル(どれかのプロジェクトの meta.json の書き出しの記録にある)か"""
        path = os.path.abspath(path)
        for name in os.listdir(self.root):
            if not os.path.isdir(os.path.join(self.root, name)):
                continue
            meta = self.read_meta(name)
            for key, _, _ in self.EXPORTS.values():
                if any(os.path.abspath(r.get('path') or '') == path for r in meta.get(key) or []):
                    return True
        return False

    def check_export(self, path, overwrite):
        """書き出し先にファイルがあれば FileExists(409)。上書きできるのは、このアプリが前に書き出したファイルだけ
        (元からあるファイル、例えば録音と同時に記録した MIDI は、overwrite が真でも上書きしない)。
        応答の overwritable で、画面は「上書き」を出すかを決める。書き込んでよければ、files に渡す overwrite を返す"""
        if not os.path.exists(path):
            return False
        ours = self.written_by_app(path)
        if overwrite and ours:
            return True
        msg = None if ours else f'このアプリが書き出したファイルではないので、上書きできません(別名か、別の場所に書き出してください): {path}'
        raise files.FileExists(path, msg, extra=dict(overwritable=ours))

    def record_export(self, name, kind, rec):
        """書き出したパスを meta.json に足す。記録に失敗しても、書き出しは成功させる"""
        key = self.EXPORTS[kind][0]
        try:
            self.update_meta(name, key, (self.read_meta(name).get(key) or []) + [rec])
        except Exception:
            traceback.print_exc()

    def export_midi(self, name, body):
        """画面の今の音符とペダル(保存していない変更も含む)を、指定のパスに MIDI として書き出す。
        project.json は触らない。フォルダがなければ ValueError(作らない)。拡張子が .mid/.midi でなければ .mid を付ける。
        すでにファイルがあれば FileExists(overwrite が真なら置き換える)。書き出したパスは meta.json の "exports" に足す"""
        path = self.export_target(body.get('path'))
        notes = [(n['on'], n['off'], n['pitch'], n['vel']) for n in body.get('notes', [])]
        with files.writing(path, overwrite=self.check_export(path, bool(body.get('overwrite')))) as tmp:
            midi.write_midi(tmp, notes, body.get('pedal', []))
        rec = dict(path=path, at=time.strftime('%Y-%m-%d %H:%M:%S'), notes=len(notes))
        self.record_export(name, 'midi', rec)
        return rec

    def export_mix(self, name, raw, path, overwrite=False):
        """ブラウザで合成した合成音源(録音 + MIDI の合成音。WAV のバイト列)を、指定のパスに書く。
        WAV として読めなければ ValueError。拡張子が .wav でなければ .wav を付ける。書き出したパスは meta.json の "mix_exports" に足す"""
        path = self.export_target(path, 'mix')
        try:
            with wave.open(io.BytesIO(raw)) as w:
                sr, frames = w.getframerate(), w.getnframes()
        except (wave.Error, EOFError):
            raise ValueError('WAV として読めません')
        files.write_bytes(path, raw, overwrite=self.check_export(path, overwrite))
        rec = dict(path=path, at=time.strftime('%Y-%m-%d %H:%M:%S'), seconds=round(frames / sr, 3), sr=sr)
        self.record_export(name, 'mix', rec)
        return rec

    def export_view(self, name, body):
        """画面の今の状態(保存していない変更も含む)から、共有用 HTML(見るだけの1枚の HTML。view.py)を書き出す。
        楽譜があれば、今の音符で照合し直して違いと楽譜2つの SVG を入れる。body の include_audio が真なら録音も埋め込む
        (ffmpeg があれば mp3)。project.json は触らない。すでにファイルがあれば FileExists(overwrite が真なら置き換える)。
        書き出したパスは meta.json の "view_exports" に足す"""
        path = self.export_target(body.get('path'), 'view')
        notes = body.get('notes') or []
        if not notes:
            raise ValueError('音がありません')
        overwrite = self.check_export(path, bool(body.get('overwrite')))   # 重い組み立ての前に確かめる
        judg = body.get('judgments') or {}
        data = dict(name=safe_name(name), duration=float(np.load(self.path(name, 'model.npz'))['duration']),
                    notes=notes, pedal=body.get('pedal', []), judgments=judg,
                    onset=view.onset_summary(body.get('onset_checks')))
        extra = [('音の数', len(notes))]
        if os.path.exists(self.path(name, 'score.xml')):
            res = self.compare(name, [dict(id=n['id'], on=n['on'], off=n['off'], pitch=n['pitch'], vel=n['vel'])
                                      for n in notes])
            data.update(diffs=res['diffs'], measures=res['measures'], original_svg=res['original_svg'],
                        performance_svg=res['performance_svg'])
            extra.append(('楽譜との違い', f"{len(res['diffs'])} 件(判定済み {sum(1 for d in res['diffs'] if d['key'] in judg)})"))
        audio = view.embed_audio(self.path(name, 'audio.wav')) if body.get('include_audio') else None
        data['audio'] = audio
        data['info'] = view.info_rows(self.read_meta(name), extra)
        if body.get('dirty'):
            data['note'] = '保存していない変更を含みます。'
        html = view.build(data)
        files.write_text(path, html, overwrite=overwrite)
        rec = dict(path=path, at=time.strftime('%Y-%m-%d %H:%M:%S'), notes=len(notes), bytes=len(html.encode('utf-8')),
                   audio=audio['format'] if audio else None)
        self.record_export(name, 'view', rec)
        return rec

    def status(self, name):
        name = safe_name(name)
        job = self.jobs.get(name)
        if job is None:
            return dict(state='ready' if os.path.exists(self.path(name, 'model.npz')) else 'missing')
        return dict(job, elapsed=time.time() - job['started'])

    def output(self, name):
        name = safe_name(name)
        if name not in self.outputs:
            z = np.load(self.path(name, 'model.npz'))
            self.outputs[name] = {k: z[k].astype(np.float32) for k in z.files
                                  if k not in NOT_OUTPUT}
            while len(self.outputs) > 2:
                self.outputs.pop(next(iter(self.outputs)))
        return self.outputs[name]

    def audio(self, name):
        name = safe_name(name)
        if name not in self.audios:
            self.audios[name] = audio.load_wav(self.path(name, 'audio.wav'))
            while len(self.audios) > 2:
                self.audios.pop(next(iter(self.audios)))
        return self.audios[name]

    def load(self, name):
        z = np.load(self.path(name, 'model.npz'))
        to_notes = lambda a, pre, src: [dict(id=f'{pre}{i}', on=float(r[0]), off=float(r[1]), pitch=int(r[2]),
                                             vel=int(round(r[3])), src=src) for i, r in enumerate(a)]
        res = dict(name=safe_name(name), duration=float(z['duration']), base=base_model(z),
                   model_notes=to_notes(z['notes'], 'm', 'model'),
                   candidates=to_notes(z['cand'], 'c', 'cand'),
                   model_pedal=[[float(a), float(b)] for a, b in z['pedal']])
        base = self.start_base(name, z)
        if base is not None:  # 出発点の MIDI: 画面の最初の音符・ペダル・候補はこちら
            sn, sp, cands, info = base
            res['start'] = dict(info, notes=to_notes(sn, 'i', 'start'), pedal=[[float(a), float(b)] for a, b in sp],
                                candidates=[dict(to_notes([r], '', 'cand')[0], id=i) for i, r in cands])
        pj = self.path(name, 'project.json')
        res['saved_mtime'] = None
        if os.path.exists(pj):
            res['saved'] = json.load(open(pj, encoding='utf-8'))
            res['saved_mtime'] = os.path.getmtime(pj)  # 保存のときに base_mtime として送り返す
        sx = self.path(name, 'score.xml')
        res['score'] = os.path.exists(sx)
        res.update(viewer_url=self.viewer_url, score_file=sx, midi_file=self.path(name, safe_name(name) + '.mid'))
        res['meta'] = self.read_meta(name)
        res['export_default'] = self.export_default(name)
        res['mix_default'] = self.export_default(name, 'mix')
        res['view_default'] = self.export_default(name, 'view')
        wav = self.path(name, 'audio.wav')
        res['view_info'] = dict(audio_bytes=os.path.getsize(wav) if os.path.exists(wav) else 0,
                                ffmpeg=shutil.which('ffmpeg') is not None)
        if res['score'] and os.path.exists(sx + '.name'):
            res['score_name'] = open(sx + '.name', encoding='utf-8').read().strip()
        return res

    def set_score(self, name, data=None, path=None, label=None, overwrite=False):
        """楽譜(MusicXML)をプロジェクトに登録する。読めるかを先に確かめる。
        score.xml がすでにあれば、中身が同じなら名前だけ更新し、違えば overwrite=True でなければ FileExists"""
        from music_io import musicxml
        if path is not None:
            path = os.path.expanduser(path)
            if not os.path.isfile(path):
                raise ValueError(f'楽譜のファイルがありません: {path}')
            data = open(path, 'rb').read()
        if data and data[:2] == b'PK':
            data = musicxml.extract_mxl(data)
        dst = self.path(name, 'score.xml')
        replaced = False
        if os.path.exists(dst) and open(dst, 'rb').read() == data:
            overwrite = True  # 同じ楽譜を指定し直しただけ
        elif os.path.exists(dst):
            replaced = overwrite  # 違う楽譜への差し替え(確かめた後)
        if not overwrite and os.path.exists(dst):
            old = open(dst + '.name', encoding='utf-8').read().strip() if os.path.exists(dst + '.name') else 'score.xml'
            raise files.FileExists(dst, f'楽譜がすでに指定されています({old})。差し替えると、前の楽譜に対する判定は履歴に移り、画面の判定は空になります', suggestion=None)
        with files.writing(dst, overwrite=overwrite) as tmp:
            with open(tmp, 'wb') as f:
                f.write(data)
            try:
                _, notes, _, measures = musicxml.read(tmp)
            except Exception as e:
                raise ValueError(f'MusicXML として読めません: {e}')
        old_label = open(dst + '.name', encoding='utf-8').read().strip() if os.path.exists(dst + '.name') else 'score.xml'
        files.write_text(dst + '.name', label or os.path.basename(path or 'score.xml'), overwrite=True)
        res = dict(notes=len(notes), measures=len(measures))
        if replaced:
            res.update(self._move_judgments(name, old_label))
        return res

    def _move_judgments(self, name, old_label):
        """楽譜を差し替えたので、前の楽譜に対する判定を project.json の judgments_history に移し、judgments を空にする。
        判定がなければ何もしない。project.json は前のものを .bak に残す。戻り値は画面に返す内容(judgments_history, saved_mtime)"""
        pj = self.path(name, 'project.json')
        if not os.path.exists(pj):
            return {}
        d = json.load(open(pj, encoding='utf-8'))
        hist = list(d.get('judgments_history') or [])
        if d.get('judgments'):
            hist.append(dict(score_name=old_label, replaced_at=time.strftime('%Y-%m-%d %H:%M:%S'),
                             judgments=d['judgments']))
            d['judgments'] = {}
            d['judgments_history'] = hist
            files.backup(pj)
            files.write_text(pj, json.dumps(d, ensure_ascii=False), overwrite=True)
        return dict(judgments_history=hist, saved_mtime=os.path.getmtime(pj))

    def compare(self, name, notes):
        """楽譜と照合して、違い・提案・小節の時刻・音符の対応・楽譜2つと1段の楽譜の SVG を返す"""
        from alignment import notation
        from piano_transcribe.annotator import score
        xml = self.path(name, 'score.xml')
        if not os.path.exists(xml):
            raise ValueError('楽譜が指定されていません')
        t0 = time.time()
        res = score.analyze(xml, notes, self.output(name))
        orig = res.pop('original_xml')
        svgs = self.render_thread.submit(notation.render_svgs, [orig, res.pop('performance_xml')]).result()
        ms = res['measures']
        span = ms[-1]['t1'] - ms[0]['t0'] if ms else 0
        strip = self.render_thread.submit(score.render_strip, orig, span, (xml, os.path.getmtime(xml))).result()
        res.update(original_svg=svgs[0], performance_svg=svgs[1], strip_svg=strip, seconds=round(time.time() - t0, 2))
        return res

    def audio_sha1(self, name):
        """録音の識別(source.json の SHA-1。なければ None。古いプロジェクトでも audio.wav を読み直しはしない)"""
        try:
            return json.load(open(self.path(name, 'source.json'), encoding='utf-8')).get('sha1')
        except (OSError, ValueError):
            return None

    def save(self, name, body):
        """project.json と MIDI を保存する。body の base_mtime(読み込んだときの saved_mtime)が
        今の project.json の更新時刻と違えば FileExists(overwrite が真なら確かめずに保存する)。
        body の auto が真なら自動保存: project.json だけを書く(.bak も MIDI も作らない)。meta.json の edits は更新する"""
        body = dict(body)
        auto = bool(body.pop('auto', False))
        base, overwrite = body.pop('base_mtime', None), bool(body.pop('overwrite', False))
        pj = self.path(name, 'project.json')
        if os.path.exists(pj) and not overwrite:
            now = os.path.getmtime(pj)
            if base is None or abs(float(base) - now) > 1e-6:
                saved_at = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(now))
                raise files.FileExists(pj, f'別の画面で保存されています({saved_at})', suggestion=None)
        body['saved_at'] = time.strftime('%Y-%m-%d %H:%M:%S')
        if 'onset_checks' in body:  # 消した音の確認を落とし、音高・ベロシティ・録音の識別を補い、確認の後に動いた音に印を付ける
            body['onset_checks'] = onset_eval.normalize_checks(body['onset_checks'], body['notes'], self.audio_sha1(name))
        if not auto:
            files.backup(pj)
        files.write_text(pj, json.dumps(body, ensure_ascii=False), overwrite=True)
        mid = self.path(name, safe_name(name) + '.mid')
        if not auto:
            notes = [(n['on'], n['off'], n['pitch'], n['vel']) for n in body['notes']]
            with files.writing(mid, overwrite=True) as tmp:  # annotator 自身が作る MIDI なので更新してよい
                midi.write_midi(tmp, notes, body.get('pedal', []))
        counts = None
        try:  # 件数の記録に失敗しても、保存は成功させる
            z = np.load(self.path(name, 'model.npz'))
            base = self.start_base(name, z)
            if base is None:  # モデルの出力と比べる
                counts = edits.count_edits(body['notes'], body.get('candidates', []), z['notes'], z['cand'],
                                           body.get('judgments'), body.get('onset_checks'))
            else:  # 出発点の MIDI(ずれの補正の後)と比べる
                counts = edits.count_edits(body['notes'], body.get('candidates', []), base[0], [],
                                           body.get('judgments'), body.get('onset_checks'),
                                           base_prefix='i', cand_ids=[i for i, _ in base[2]])
                counts['base'] = 'start'
            counts['saved_at'] = body['saved_at']
            self.update_meta(name, 'edits', counts)
            if body.get('onset_checks') is not None:
                self.update_meta(name, 'onset_eval', dict(onset_eval.meta_summary(body['onset_checks']),
                                                          saved_at=body['saved_at']))
        except Exception:
            traceback.print_exc()
        return dict(edits=counts, saved_at=body['saved_at'], saved_mtime=os.path.getmtime(pj),
                    midi=None if auto else (mid if os.path.relpath(mid).startswith('..') else os.path.relpath(mid)))


def _transcription_info(transcriber, seconds, elapsed):
    """meta.json の "transcription"(採譜のときの条件)。版や重みが分からないものは None"""
    import platform
    info = dict(at=time.strftime('%Y-%m-%d %H:%M:%S'), audio_seconds=round(seconds, 2),
                elapsed_seconds=round(elapsed, 2), cand_threshold=CAND_THRESHOLD,
                model_threshold=0.3,  # kong.events_from_output の既定(モデル本来の発音のしきい値)
                python=platform.python_version(), numpy=np.__version__,
                torch=None, device=None, checkpoint=None, checkpoint_bytes=None)
    try:
        import torch
        info['torch'] = torch.__version__
    except Exception:
        pass
    try:
        info['device'] = str(next(transcriber.pt.model.parameters()).device)
    except Exception:
        pass
    # 特徴量の STFT の求め方(T60。conv / torch)と、一度に送る区間の数
    info['stft'] = getattr(transcriber, 'stft', None)
    info['batch'] = getattr(transcriber, 'batch', None)
    try:
        from piano_transcribe import kong
        ck = kong.checkpoint_path()
        info.update(checkpoint=os.path.basename(ck), checkpoint_bytes=os.path.getsize(ck))
    except Exception:
        pass
    return info


def _transkun_version():
    from importlib import metadata
    try:
        return metadata.version('transkun')
    except metadata.PackageNotFoundError:
        return None


def _new_candidates(cand, notes, tol=0.05):
    """しきい値を下げて得た音のうち、すでにある音(同じ音高で発音±50ms)でないもの"""
    keep = []
    for c in cand:
        same = notes[notes[:, 2] == c[2], 0]
        if not len(same) or np.min(np.abs(same - c[0])) > tol:
            keep.append(c)
    return np.array(keep).reshape(-1, 4)


def make_handler(store, extra_hosts=()):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _send(self, code, body, ctype='application/json; charset=utf-8', headers=None):
            if isinstance(body, (dict, list)):
                body = json.dumps(body, ensure_ascii=False).encode('utf-8')
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _body(self):
            n = int(self.headers.get('Content-Length') or 0)
            return self.rfile.read(n) if n else b''

        def _overwrite(self, q, body=None):
            """上書きの指定。JSON の本文なら "overwrite": true、生のバイト列の本文なら ?overwrite=1"""
            if isinstance(body, dict):
                return bool(body.get('overwrite'))
            return q.get('overwrite', [''])[0] in ('1', 'true')

        def _route(self):
            u = urllib.parse.urlparse(self.path)
            parts = [urllib.parse.unquote(p) for p in u.path.strip('/').split('/') if p]
            return parts, urllib.parse.parse_qs(u.query)

        def _host_ok(self):
            # DNS リバインディング対策: Host ヘッダが localhost・IP・--host の名前以外なら 403
            if webutil.host_allowed(self.headers.get('Host', ''), extra_hosts):
                return True
            self._send(403, {'error': webutil.HOST_ERROR})
            return False

        def do_GET(self):
            if not self._host_ok():
                return
            try:
                parts, q = self._route()
                if not parts or parts[0] != 'api':
                    f = os.path.normpath(os.path.join(STATIC, *(parts or ['index.html'])))
                    if not f.startswith(STATIC) or not os.path.isfile(f):
                        return self._send(404, {'error': 'not found'})
                    ctype = mimetypes.guess_type(f)[0] or 'application/octet-stream'
                    if ctype.startswith('text/') or ctype.endswith('javascript'):
                        ctype += '; charset=utf-8'
                    return self._send(200, open(f, 'rb').read(), ctype)
                if parts == ['api', 'browse']:
                    return self._send(200, store.browse(q.get('dir', [''])[0].strip() or None))
                if parts == ['api', 'projects']:
                    return self._send(200, store.list())
                if parts == ['api', 'upload_check']:
                    return self._send(200, store.upload_check(q.get('name', ['upload'])[0], int(q.get('size', ['-1'])[0])))
                if len(parts) >= 3 and parts[1] == 'projects':
                    name = parts[2]
                    sub = parts[3] if len(parts) > 3 else ''
                    if sub == 'status':
                        return self._send(200, store.status(name))
                    if sub == 'retranscribe':
                        return self._send(200, store.retranscribe_info(name))
                    if sub == '':
                        return self._send(200, store.load(name))
                    if sub == 'audio':
                        return self._send(200, open(store.path(name, 'audio.wav'), 'rb').read(), 'audio/wav')
                    if sub == 'roll':
                        img = refine.roll_image(store.output(name))
                        return self._send(200, img.tobytes(), 'application/octet-stream',
                                          {'X-Frames': str(img.shape[0]), 'X-Keys': str(img.shape[1]), 'X-Fps': '100'})
                    if sub == 'spectrogram':
                        # 濃淡は周波数の段(低い順)ごとに X-Frames バイトずつ。フレーム i の中心は X-Start + i * X-Hop 秒、
                        # 段 j の中心周波数は X-Fmin * 2 ** (j / X-Bins-Per-Octave) Hz
                        x, sr = store.audio(name)
                        num = lambda k, d: float(q.get(k, [d])[0])
                        sp = onset_check.spectrogram(x, sr, num('start', 0), num('end', 1), num('hop', 0.002))
                        img = sp['image']
                        return self._send(200, img.tobytes(), 'application/octet-stream', {
                            'X-Frames': str(img.shape[1]), 'X-Bins': str(img.shape[0]),
                            'X-Start': repr(sp['start']), 'X-Hop': repr(sp['hop']),
                            'X-Fmin': repr(sp['f_min']), 'X-Fmax': repr(sp['f_max']),
                            'X-Bins-Per-Octave': str(sp['bins_per_octave']), 'X-Window': repr(sp['window']),
                            'X-Db-Max': repr(sp['db_max']), 'X-Sample-Rate': str(sr)})
                    if sub == 'refine_pedal':  # ペダルの再調整ができるか(モデルのペダルの出力があるか)
                        return self._send(200, {'available': refine.has_pedal_output(store.output(name))})
                    if sub == 'midi':
                        p = store.path(name, safe_name(name) + '.mid')
                        return self._send(200, open(p, 'rb').read(), 'audio/midi',
                                          {'Content-Disposition': f'attachment; filename="{safe_name(name)}.mid"'})
                    if sub == 'analysis':  # 楽譜分析(調・和声・終止・句)の推定の一覧と中身(T36。T40 で読むだけ)
                        arg = lambda k: (q.get(k, [''])[0] or None)
                        return self._send(200, analysis.get(store.path(name), arg('source'), arg('compare'),
                                                            store.analysis_dir))
                self._send(404, {'error': 'not found'})
            except files.FileExists as e:
                self._send(409, e.to_json())
            except ValueError as e:
                self._send(400, {'error': str(e)})
            except FileNotFoundError as e:
                self._send(404, {'error': str(e)})
            except Exception as e:
                traceback.print_exc()
                self._send(500, {'error': f'{type(e).__name__}: {e}'})

        def do_POST(self):
            if not self._host_ok():
                return
            try:
                parts, q = self._route()
                if parts == ['api', 'upload']:
                    name = q.get('name', ['upload'])[0]
                    return self._send(200, {'name': store.create(name, data=self._body())})
                if parts == ['api', 'open']:
                    body = json.loads(self._body() or b'{}')
                    path = os.path.expanduser(body['path'])
                    if not os.path.isfile(path):
                        return self._send(400, {'error': f'ファイルがありません: {path}'})
                    midi_path = (body.get('midi') or '').strip() or None
                    name = store.create(body.get('name') or path, wav_src=path, midi_src=midi_path)
                    if body.get('score'):
                        try:
                            store.set_score(name, path=body['score'], overwrite=self._overwrite(q, body))
                        except files.FileExists as e:
                            e.extra['name'] = name  # やめたときも、楽譜はそのままでプロジェクトを開けるように
                            raise
                    return self._send(200, {'name': name})
                if len(parts) == 4 and parts[1] == 'projects' and parts[3] == 'score':
                    raw = self._body()
                    if raw[:1] == b'{':
                        b = json.loads(raw)
                        return self._send(200, store.set_score(parts[2], path=b['path'], overwrite=self._overwrite(q, b)))
                    return self._send(200, store.set_score(parts[2], data=raw, label=q.get('name', [None])[0],
                                                           overwrite=self._overwrite(q)))
                if len(parts) == 4 and parts[1] == 'projects' and parts[3] == 'export_mix':
                    # 本文は合成した WAV の生のバイト列。書き出し先は ?path=、別名は ?rename=、上書きは ?overwrite=1
                    path = q.get('rename', q.get('path', ['']))[0]
                    return self._send(200, store.export_mix(parts[2], self._body(), path, self._overwrite(q)))
                if len(parts) == 4 and parts[1] == 'projects':
                    name, sub = parts[2], parts[3]
                    body = json.loads(self._body() or b'{}')
                    if sub == 'compare':
                        return self._send(200, store.compare(name, body['notes']))
                    if sub == 'refine':
                        out = store.output(name)
                        for n in body['notes']:   # Transkun の音は、離鍵(鍵を離した時刻)を残す
                            n['keep_dur'] = 'kong_notes' in out and n.get('src') == 'model'
                        res = refine.refine_notes(out, body['notes'], body['ids'])
                        return self._send(200, res)
                    if sub == 'onset_candidates':
                        x, sr = store.audio(name)
                        res = onset_check.candidates_for_notes(x, sr, store.output(name), body['notes'], body['ids'],
                                                               float(body.get('search', 0.15)))
                        return self._send(200, dict(methods=onset_check.METHODS, labels=onset_check.METHOD_LABELS,
                                                    notes=res))
                    if sub == 'refine_pedal':
                        out = store.output(name)
                        if not refine.has_pedal_output(out):
                            raise ValueError('モデルのペダルの出力がありません')
                        return self._send(200, refine.refine_pedal(out, body['spans']))
                    if sub == 'save':
                        return self._send(200, store.save(name, body))
                    if sub == 'start_lag':  # 出発点の MIDI のずれを補正するか({apply: true/false})
                        return self._send(200, store.set_start_lag(name, bool(body.get('apply'))))
                    if sub == 'export_view':
                        if body.get('rename'):
                            body['path'] = body['rename']
                        return self._send(200, store.export_view(name, body))
                    if sub == 'export':
                        if body.get('rename'):  # 画面の「別名で書き出す」(409 の suggestion)
                            body['path'] = body['rename']
                        return self._send(200, store.export_midi(name, body))

                    if sub == 'retranscribe':
                        return self._send(200, store.retranscribe(name, body))
                    if sub == 'analysis_migrate':  # プロジェクトの harmony.tsv(T36)を楽譜ごとの分析の TSV へ移す(T40)
                        return self._send(200, analysis.migrate(store.path(name), body, store.analysis_dir))
                self._send(404, {'error': 'not found'})
            except files.FileExists as e:
                self._send(409, e.to_json())
            except ValueError as e:
                self._send(400, {'error': str(e)})
            except ImportError as e:
                self._send(400, {'error': f'楽譜の機能には music21 と verovio が必要です(uv sync --locked --all-extras): {e}'})
            except Exception as e:
                traceback.print_exc()
                self._send(500, {'error': f'{type(e).__name__}: {e}'})
    return Handler


def serve(port=8765, projects='output/annotator', host='127.0.0.1', dir=None, open_browser=True, browser=None,
          viewer_url='http://127.0.0.1:8766/'):
    store = Store(projects, dir, viewer_url)
    httpd = webutil.bind_server(ThreadingHTTPServer, host, port, make_handler(store, extra_hosts=(host,)))
    url = f'http://{host}:{port}/'
    print(f'採譜の確認・修正: {url}  (プロジェクト: {store.root})  終了は Ctrl+C', flush=True)
    if open_browser:
        webutil.open_browser_later(url, browser)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
