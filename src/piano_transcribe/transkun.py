"""採譜モデル Transkun V2(Yan & Duan 2024, Yujia-Yan/Transkun)の呼び出し

楽譜を使わずに、録音だけから音符(発音・離鍵・ベロシティ)とダンパーペダルを推定する。採譜の基本に使うモデル
(PEDB で Kong より正確。docs/transcription/transkun_evaluation.md)。フレームごとの出力は返さないので、必要なら Kong と併用する(combine.py)。
重みはパッケージに同梱のもの(MAESTRO で学習、データ拡張あり)。離鍵は、ペダルで伸ばさない「鍵を離した時刻」で学習されている。

必要なもの
  uv sync --all-extras
"""
import math
import os

import numpy as np

from music_io import audio

DAMPER = -64  # 出力の音高の欄での、ダンパーペダル(CC64)の印


def default_device():
    """cuda > mps > cpu"""
    import torch
    return 'cuda' if torch.cuda.is_available() else 'mps' if torch.backends.mps.is_available() else 'cpu'


def _split_for_mps(model):
    """mps では、本体(Transformer)だけを GPU で動かし、特徴量(4096 点の FFT)と復号(区間の経路を1フレームずつ求める)は CPU で動かす
    (どちらも mps のほうが遅い。docs/development/mac_speed.md の 10 節)。録音は CPU に置いたまま model.transcribe に渡す"""
    import torch

    class CpuFeature(torch.nn.Module):
        def __init__(self, feature):
            super().__init__()
            self.feature, self.nChannel = feature.to('cpu'), feature.nChannel

        def forward(self, frames):
            return self.feature(frames).to('mps')

    model.framewiseFeatureExtractor = CpuFeature(model.framewiseFeatureExtractor)
    process = model.processFramesBatch

    def cpu_decode(frames):
        crf, ctx = process(frames)
        return type(crf)(crf.score.cpu(), crf.noiseScore.cpu()), ctx
    model.processFramesBatch = cpu_decode


class Transcriber:
    def __init__(self, device=None):
        """device を省くと default_device()。結果はデバイスによらず同じ(時刻の差は 0.1ms 未満)"""
        import moduleconf
        import torch
        import transkun
        d = os.path.join(os.path.dirname(transkun.__file__), 'pretrained')
        conf = moduleconf.parseFromFile(os.path.join(d, '2.0.conf'))['Model']
        self.device = device = str(device or default_device())
        self.model = conf.module.TransKun(conf=conf.config).to(device)
        ck = torch.load(os.path.join(d, '2.0.pt'), map_location=device)
        self.model.load_state_dict(ck.get('best_state_dict', ck.get('state_dict')), strict=False)
        self.model.eval()
        self.on_mps = device.startswith('mps')
        if self.on_mps:
            _split_for_mps(self.model)

    def transcribe(self, x, sr, progress=None):
        """x は [標本] か [標本, チャンネル]。戻り値は kong.Transcriber.transcribe と同じ形
        (音符の配列 [発音秒, 離鍵秒, 音高, ベロシティ], ペダル区間の配列 [踏んだ秒, 離した秒])。
        progress(済んだ区間, 全区間) は1区間ごとに呼ばれる"""
        import soxr
        import torch
        x = np.asarray(x, np.float32)
        x = x[:, None] if x.ndim == 1 else x
        if sr != self.model.fs:
            x = soxr.resample(x, sr, self.model.fs)
        m = self.model
        if progress:   # パッケージは進み具合を知らせないので、1区間ごとに呼ばれる処理を包んで数える
            pad = math.ceil((m.segmentSizeInSecond - m.segmentHopSizeInSecond) * m.fs)
            step = math.ceil(m.segmentHopSizeInSecond * m.fs / m.hopSize) * m.hopSize
            total, done, orig = math.ceil((len(x) + 2 * pad) / step), 0, m.transcribeFrames

            def counted(*args, **kw):
                nonlocal done
                r = orig(*args, **kw)
                done += 1
                progress(done, total)
                return r
            m.transcribeFrames = counted
        try:
            with torch.no_grad():
                ev = m.transcribe(torch.from_numpy(x).to('cpu' if self.on_mps else self.device), discardSecondHalf=False)
        finally:
            if progress:
                del m.transcribeFrames
            if self.on_mps:
                torch.mps.empty_cache()   # 1区間で約 3GB 確保する。annotator はモデルを持ち続けるので返す
        notes = np.array(sorted((e.start, e.end, e.pitch, e.velocity) for e in ev if e.pitch > 0), float).reshape(-1, 4)
        pedal = np.array(sorted((e.start, e.end) for e in ev if e.pitch == DAMPER), float).reshape(-1, 2)
        return notes, pedal
