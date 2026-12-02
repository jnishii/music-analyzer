"""高解像度ピアノ採譜モデル(Kong ら 2021, bytedance/piano_transcription)の呼び出し

楽譜を使わずに、録音だけから音符(発音・離鍵・ベロシティ)とダンパーペダルを推定する。
MAESTRO(Disklavier の演奏)で学習済みのモデル。入力は 16kHz のモノラル。

必要なもの
  uv sync --locked --extra transcribe
  重み: 環境変数 KONG_CHECKPOINT か models/CRNN_note_F1=0.9677_pedal_F1=0.9186.pth
        (https://zenodo.org/record/4034264 から取得。git の管理外)
"""
import contextlib
import functools
import os

import numpy as np

from music_io import audio

SR = 16000
DEFAULT_CHECKPOINT = 'models/CRNN_note_F1=0.9677_pedal_F1=0.9186.pth'
CHECKPOINT_URL = 'https://zenodo.org/record/4034264/files/CRNN_note_F1%3D0.9677_pedal_F1%3D0.9186.pth?download=1'


def checkpoint_path(path=None):
    p = path or os.environ.get('KONG_CHECKPOINT') or DEFAULT_CHECKPOINT
    if not os.path.exists(p) or os.path.getsize(p) < 1.6e8:
        # 見つからないときにパッケージが勝手に wget でホームに落とすのを避ける
        raise FileNotFoundError(f'採譜モデルの重みがありません: {p}\n  curl -L -o "{p}" "{CHECKPOINT_URL}"')
    return p


def default_device():
    """使えるうちで速いデバイス: NVIDIA の GPU(cuda)> Apple の GPU(mps)> CPU"""
    import torch
    if torch.cuda.is_available():
        return 'cuda'
    return 'mps' if torch.backends.mps.is_available() else 'cpu'


# モデルに一度に送る区間(10秒ずつ)の数。GPU では1区間ずつ送ると転送の待ちが大きく、CPU より遅くなる
# (M2 Pro、96秒の録音: mps で1区間ずつ 48秒、8区間ずつ 18秒、CPU 35秒。CPU はまとめても変わらない)。
# 結果はまとめ方によらず同じ(出力の差は 4e-6 以下、音符は一致)。環境変数 KONG_BATCH で変えられる
BATCH = {'cuda': 8, 'mps': 8, 'cpu': 1}


def batch_size(device):
    env = os.environ.get('KONG_BATCH')
    if env:
        return max(1, int(env))
    return BATCH.get(str(device).split(':')[0], 1)


def available_devices():
    """このマシンで使えるデバイス(torch がなければ空)"""
    try:
        import torch
    except ImportError:
        return []
    out = ['cpu']
    if torch.backends.mps.is_available():
        out.append('mps')
    if torch.cuda.is_available():
        out.append('cuda')
    return out


@contextlib.contextmanager
def _full_torch_load():
    """重みファイルは numpy の値も含むため、torch 2.6 以降の既定(weights_only=True)では読めない"""
    import torch
    orig = torch.load
    torch.load = functools.partial(orig, weights_only=False)
    try:
        yield
    finally:
        torch.load = orig


class Transcriber:
    def __init__(self, checkpoint=None, device=None):
        import torch
        from piano_transcription_inference import PianoTranscription
        device = device or default_device()
        with _full_torch_load():
            self.pt = PianoTranscription(checkpoint_path=checkpoint_path(checkpoint), device=torch.device('cpu'))
        # パッケージは cuda 以外では CPU に置いたままにするので、ここで移す
        self.pt.model.to(device)
        self.pt.model.eval()

    @property
    def device(self):
        return str(next(self.pt.model.parameters()).device)

    def to(self, device):
        """モデルを別のデバイスに移す(重みを読み直さない)"""
        self.pt.model.to(device)
        return self

    def transcribe(self, x, sr, keep_output=False):
        """戻り値: (音符の配列 [発音秒, 離鍵秒, 音高, ベロシティ], ペダル区間の配列 [踏んだ秒, 離した秒])
        keep_output=True なら、フレームごとの出力(OUTPUT_KEYS、100フレーム/秒 × 88鍵)も3つ目に返す"""
        y = audio.resample(np.asarray(x, np.float32), sr, SR)
        output = self.output(y)
        notes, pedal = self.postprocess(output)
        if keep_output:
            return notes, pedal, {k: np.asarray(output[k], np.float32) for k in OUTPUT_KEYS}
        return notes, pedal

    def output(self, y):
        """16kHz の音から、フレームごとの出力を求める。PianoTranscription.transcribe と同じ区切り方(10秒の区間を半分ずつ重ねる)で、
        区間をデバイスに応じてまとめてモデルに送る。進み具合は「Segment <済んだ区間> / <区間の数>」を標準出力に書く
        (annotator のサーバーが読む)"""
        import torch
        pt = self.pt
        a = np.asarray(y, np.float32)[None, :]
        n = a.shape[1]
        pad = int(np.ceil(n / pt.segment_samples)) * pt.segment_samples - n
        segs = pt.enframe(np.concatenate((a, np.zeros((1, pad), np.float32)), axis=1), pt.segment_samples)
        dev = next(pt.model.parameters()).device
        bs = batch_size(dev)
        parts = {}
        with torch.no_grad():
            pt.model.eval()
            for i in range(0, len(segs), bs):
                print(f'Segment {i} / {len(segs)}', flush=True)
                out = pt.model(torch.as_tensor(np.asarray(segs[i:i + bs], np.float32), device=dev))
                for k, v in out.items():
                    parts.setdefault(k, []).append(v.data.cpu().numpy())
        print(f'Segment {len(segs)} / {len(segs)}', flush=True)
        return {k: pt.deframe(np.concatenate(v, axis=0))[:n] for k, v in parts.items()}

    def postprocess(self, output):
        """フレームごとの出力 -> (音符, ペダル)。PianoTranscription と同じしきい値"""
        from piano_transcription_inference.utilities import RegressionPostProcessor
        pt = self.pt
        pp = RegressionPostProcessor(pt.frames_per_second, classes_num=pt.classes_num, onset_threshold=pt.onset_threshold,
                                     offset_threshold=pt.offset_threshod, frame_threshold=pt.frame_threshold,
                                     pedal_offset_threshold=pt.pedal_offset_threshold)
        return _events_to_arrays(*pp.output_dict_to_midi_events(output))


FPS = 100  # フレームごとの出力の時間解像度
OUTPUT_KEYS = ['reg_onset_output', 'reg_offset_output', 'frame_output', 'velocity_output',
               'reg_pedal_onset_output', 'reg_pedal_offset_output', 'pedal_frame_output']


def _events_to_arrays(note_events, pedal_events):
    notes = np.array(sorted((e['onset_time'], e['offset_time'], e['midi_note'], e['velocity'])
                            for e in note_events)).reshape(-1, 4)
    pedal = np.array(sorted((e['onset_time'], e['offset_time']) for e in pedal_events or [])).reshape(-1, 2)
    return notes, pedal


def events_from_output(output, onset_threshold=0.3, offset_threshold=0.3, frame_threshold=0.1):
    """フレームごとの出力から、しきい値を変えて音符とペダルを取り出し直す(モデルの再計算は不要)。
    しきい値を下げると、見落とされた弱い音の候補が得られる。
    既定のしきい値は Transcriber(PianoTranscription)と同じなので、同じ出力からは同じ音符が得られる。
    ペダルの出力(reg_pedal_* と pedal_frame_output)がなければ、ペダルは空で返す"""
    from piano_transcription_inference.utilities import RegressionPostProcessor
    pp = RegressionPostProcessor(FPS, classes_num=88, onset_threshold=onset_threshold, offset_threshold=offset_threshold,
                                 frame_threshold=frame_threshold, pedal_offset_threshold=0.2)
    note_events, pedal_events = pp.output_dict_to_midi_events({k: np.asarray(v, np.float32) for k, v in output.items()})
    return _events_to_arrays(note_events, pedal_events)
