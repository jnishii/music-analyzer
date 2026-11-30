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
    import torch
    return 'mps' if torch.backends.mps.is_available() else 'cpu'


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
        import torch
        y = audio.resample(np.asarray(x, np.float32), sr, SR)
        with torch.no_grad():
            d = self.pt.transcribe(y, None)
        notes, pedal = _events_to_arrays(d['est_note_events'], d['est_pedal_events'])
        if keep_output:
            return notes, pedal, {k: np.asarray(d['output_dict'][k], np.float32) for k in OUTPUT_KEYS}
        return notes, pedal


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
