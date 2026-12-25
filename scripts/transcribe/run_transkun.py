#!/usr/bin/env python3
"""PEDB の録音を採譜モデル Transkun V2 で採譜して保存する(比較は compare_models.py)

使い方: uv run python scripts/transcribe/run_transkun.py [--data ...] [--out output/transcription] [--jobs 4] [演奏名 ...]
出力: <out>/transkun/<演奏名>.npz(notes, pedal。kong/ と同じ形)。すでにある演奏は飛ばす。
CPU・2スレッドで実時間の約4倍速。1つの処理に約2〜3GBのメモリを使う。
"""
import argparse
import concurrent.futures
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'src'))
from music_io import audio, pedb  # noqa: E402

THREADS = 2
_model = None


def run(wav, path):
    global _model
    if _model is None:
        import torch
        from piano_transcribe import transkun
        torch.set_num_threads(THREADS)
        _model = transkun.Transcriber(device='cpu')  # 複数のプロセスで並べるので CPU
    t = time.time()
    x, sr = audio.load_wav(wav, mono=False)
    notes, pedal = _model.transcribe(x, sr)
    tmp = path[:-4] + '.tmp.npz'  # 途中で止めても壊れたファイルを残さない
    np.savez(tmp, notes=notes, pedal=pedal)
    os.replace(tmp, path)
    return len(x) / sr, time.time() - t


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('perfs', nargs='*')
    ap.add_argument('--data')
    ap.add_argument('--out', default='output/transcription')
    ap.add_argument('--jobs', type=int, default=4)
    a = ap.parse_args()
    root = pedb.data_dir(a.data)
    out = os.path.join(a.out, 'transkun')
    os.makedirs(out, exist_ok=True)
    todo = [(p, pedb.perf_files(root, p)['wav']) for p in a.perfs or pedb.list_performances(root)
            if not os.path.exists(os.path.join(out, p + '.npz'))]
    todo.sort(key=lambda x: -os.path.getsize(x[1]))  # 長いものから始めて、終わりをそろえる
    report = lambda n, p, r: print(f'[{n}/{len(todo)}] {p:22s} 録音 {r[0]:.0f}秒 -> 計算 {r[1]:.0f}秒', flush=True)
    if a.jobs == 1:
        for n, (p, w) in enumerate(todo, 1):
            report(n, p, run(w, os.path.join(out, p + '.npz')))
    else:
        with concurrent.futures.ProcessPoolExecutor(a.jobs) as ex:
            fs = {ex.submit(run, w, os.path.join(out, p + '.npz')): p for p, w in todo}
            for n, f in enumerate(concurrent.futures.as_completed(fs), 1):
                report(n, fs[f], f.result())
