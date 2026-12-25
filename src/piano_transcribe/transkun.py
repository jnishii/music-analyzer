"""採譜モデル Transkun V2(Yan & Duan 2024, Yujia-Yan/Transkun)の呼び出し

楽譜を使わずに、録音だけから音符(発音・離鍵・ベロシティ)とダンパーペダルを推定する。Kong(kong.py)との比較用。
重みはパッケージに同梱のもの(MAESTRO で学習、データ拡張あり)。離鍵は、ペダルで伸ばさない「鍵を離した時刻」で学習されている。

必要なもの
  uv sync --all-extras
"""
import os

import numpy as np

from music_io import audio

DAMPER = -64  # 出力の音高の欄での、ダンパーペダル(CC64)の印


class Transcriber:
    def __init__(self, device='cpu'):
        import moduleconf
        import torch
        import transkun
        d = os.path.join(os.path.dirname(transkun.__file__), 'pretrained')
        conf = moduleconf.parseFromFile(os.path.join(d, '2.0.conf'))['Model']
        self.device = device
        self.model = conf.module.TransKun(conf=conf.config).to(device)
        ck = torch.load(os.path.join(d, '2.0.pt'), map_location=device)
        self.model.load_state_dict(ck.get('best_state_dict', ck.get('state_dict')), strict=False)
        self.model.eval()

    def transcribe(self, x, sr):
        """x は [標本] か [標本, チャンネル]。戻り値は kong.Transcriber.transcribe と同じ形
        (音符の配列 [発音秒, 離鍵秒, 音高, ベロシティ], ペダル区間の配列 [踏んだ秒, 離した秒])"""
        import soxr
        import torch
        x = np.asarray(x, np.float32)
        x = x[:, None] if x.ndim == 1 else x
        if sr != self.model.fs:
            x = soxr.resample(x, sr, self.model.fs)
        with torch.no_grad():
            ev = self.model.transcribe(torch.from_numpy(x).to(self.device), discardSecondHalf=False)
        notes = np.array(sorted((e.start, e.end, e.pitch, e.velocity) for e in ev if e.pitch > 0), float).reshape(-1, 4)
        pedal = np.array(sorted((e.start, e.end) for e in ev if e.pitch == DAMPER), float).reshape(-1, 2)
        return notes, pedal
