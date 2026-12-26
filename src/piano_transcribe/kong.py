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
# 結果はまとめ方によらず同じ(出力の差は 4e-6 以下、音符は一致)。環境変数 KONG_BATCH で変えられる。
# mps は T60 で 8 -> 16(torch.stft と合わせて。363.7 秒の録音で 8: 28.0 秒・確保 4.7GB、16: 20.1 秒・8.1GB、
# 32: 16.2 秒・15.9GB。主記憶 32GB の機械で 16 を上限にした。docs/development/mac_speed.md の 9.2)
BATCH = {'cuda': 8, 'mps': 16, 'cpu': 1}


def _kind(device):
    """'mps:0' -> 'mps'"""
    return str(device).split(':')[0]


def batch_size(device):
    env = os.environ.get('KONG_BATCH')
    if env:
        return max(1, int(env))
    return BATCH.get(_kind(device), 1)


# 特徴量(STFT のパワー)の求め方。'conv' = パッケージのまま(torchlibrosa の Conv1d による DFT。核の長さ 2048)、
# 'torch' = torch.stft(T60)。MPS では大きな核の Conv1d が遅く、torch.stft にすると M2 Pro の 122.8 秒の録音で
# モデルの時間が 24.2 -> 10.5 秒になる(フレームごとの出力の差は 1e-4 程度の丸め。docs/development/mac_speed.md)。
# CPU では速さが変わらないので元のまま。CUDA は確かめていないので元のまま。環境変数 KONG_STFT(conv / torch)で変えられる
STFT = {'mps': 'torch'}


def stft_method(device):
    env = os.environ.get('KONG_STFT')
    if env:
        if env not in ('conv', 'torch'):
            raise ValueError(f'KONG_STFT は conv か torch: {env}')
        return env
    return STFT.get(_kind(device), 'conv')


def _torch_spectrogram(spec):
    """torchlibrosa の Spectrogram(spec)と同じ値を torch.stft で求める部品(窓・中心・reflect・パワーを同じに)"""
    import torch

    class TorchSpectrogram(torch.nn.Module):
        def __init__(self):
            super().__init__()
            s = spec.stft
            self.n_fft, self.hop = s.n_fft, s.hop_length
            self.power = spec.power
            # 窓は Conv1d の重みから取り出す(周波数 0 の実部の核 = 窓そのもの。torchlibrosa と同じ float32 の値)
            self.register_buffer('window', s.conv_real.weight.data[0, 0].detach().clone())
            assert s.center and s.pad_mode == 'reflect'

        def forward(self, x):
            X = torch.stft(x, self.n_fft, self.hop, window=self.window, center=True, pad_mode='reflect',
                           return_complex=True)
            p = X.real ** 2 + X.imag ** 2          # (区間, 周波数, フレーム)
            if self.power != 2.0:
                p = p ** (self.power / 2.0)
            return p.transpose(1, 2)[:, None, :, :]   # torchlibrosa と同じ (区間, 1, フレーム, 周波数)

    return TorchSpectrogram().to(spec.stft.conv_real.weight.device)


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
    """stft: 特徴量の STFT の求め方('conv' / 'torch')。None ならデバイスごとの既定(stft_method)。
    デバイスを移すと(to)、stft を指定していなければ移した先の既定に切り替える。
    batch: モデルに一度に送る区間の数。None ならデバイスごとの既定(batch_size)"""

    def __init__(self, checkpoint=None, device=None, stft=None, batch=None):
        import torch
        from piano_transcription_inference import PianoTranscription
        device = device or default_device()
        with _full_torch_load():
            self.pt = PianoTranscription(checkpoint_path=checkpoint_path(checkpoint), device=torch.device('cpu'))
        # パッケージは cuda 以外では CPU に置いたままにするので、ここで移す
        self.pt.model.to(device)
        self.pt.model.eval()
        # (部分モデル, パッケージのままの STFT の部品)。torch.stft の部品と差し替えても元に戻せるように持っておく
        self._specs = [(m, m.spectrogram_extractor) for m in (self.pt.model.note_model, self.pt.model.pedal_model)]
        self._stft_fixed = stft
        self._batch_fixed = batch
        self._set_stft(device)

    def _set_stft(self, device):
        """特徴量の STFT の部品を、指定かデバイスの既定に合わせて差し替える(使っていない側の部品もデバイスを移す)"""
        method = self._stft_fixed or stft_method(device)
        if method not in ('conv', 'torch'):
            raise ValueError(f'stft は conv か torch: {method}')
        for m, conv in self._specs:
            conv.to(device)
            m.spectrogram_extractor = conv if method == 'conv' else _torch_spectrogram(conv)
        self.stft = method

    @property
    def batch(self):
        """モデルに一度に送る区間の数(指定がなければ今のデバイスの既定)"""
        return self._batch_fixed or batch_size(self.device)

    @property
    def device(self):
        return str(next(self.pt.model.parameters()).device)

    def to(self, device):
        """モデルを別のデバイスに移す(重みを読み直さない)"""
        self.pt.model.to(device)
        self._set_stft(device)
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
        bs = self.batch
        parts = {}
        with torch.no_grad():
            pt.model.eval()
            for i in range(0, len(segs), bs):
                print(f'Segment {i} / {len(segs)}', flush=True)
                out = pt.model(torch.as_tensor(np.asarray(segs[i:i + bs], np.float32), device=dev))
                for k, v in out.items():
                    parts.setdefault(k, []).append(v.data.cpu().numpy())
        if dev.type == 'mps':
            # まとめて送ると GPU と共有の主記憶を多く確保する(16 区間ずつで約 8GB)。annotator はモデルを持ち続けるので、
            # 確保したままの領域を返す
            torch.mps.empty_cache()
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

    class PostProcessor(RegressionPostProcessor):
        def get_binarized_output_from_regression(self, *args, **kw):
            with np.errstate(invalid='ignore'):   # 頂上の 3 フレームが同じ値だと 0/0 になる。山の中央なのでずらさない
                peak, shift = super().get_binarized_output_from_regression(*args, **kw)
            return peak, np.nan_to_num(shift, nan=0.0)

    pp = PostProcessor(FPS, classes_num=88, onset_threshold=onset_threshold, offset_threshold=offset_threshold,
                       frame_threshold=frame_threshold, pedal_offset_threshold=0.2)
    note_events, pedal_events = pp.output_dict_to_midi_events({k: np.asarray(v, np.float32) for k, v in output.items()})
    notes, pedal = _events_to_arrays(note_events, pedal_events)
    return _merge_split_peaks(notes), pedal


def _merge_split_peaks(notes, tol=0.015):
    """1つの発音の山から2つ以上取り出された音を、1つにまとめる(発音は平均、離鍵とベロシティは最後まで続く音のもの)。
    float16 で保存した出力(model.npz、kong_frames)では、山の頂上の隣り合うフレームが丸めで同じ値になることがあり、
    取り出しの規則(両側で単調)がそれぞれを山と数えて、長さがほぼ 0 の音ができる。別々の山は 3 フレーム以上離れるので、
    tol 以内の並びは同じ山"""
    if not len(notes):
        return notes
    order = np.lexsort((notes[:, 0], notes[:, 2]))
    s = notes[order]
    split = (np.diff(s[:, 2]) == 0) & (np.diff(s[:, 0]) < tol)
    if not split.any():
        return notes
    out = []
    for g in np.split(s, np.where(~split)[0] + 1):
        n = g[np.argmax(g[:, 1])].copy()
        n[0] = g[:, 0].mean()
        out.append(n)
    out = np.array(out)
    return out[np.lexsort((out[:, 3], out[:, 2], out[:, 1], out[:, 0]))]
