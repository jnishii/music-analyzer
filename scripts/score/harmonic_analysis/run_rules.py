"""harmonic_analysis の規則(FB2lyrics.py の Algorithm A〜E)を作業用のコピーで動かす(T53)

**専用の環境で動かす**(Python 3.8 + music21 5.1.0。docs/score_analysis/harmonic_analysis.md)。リポジトリの .venv では動かない。
harmonic_analysis のコードは prepare_work.py で写した作業のフォルダから読み込む(このリポジトリには入れない)。

FB2lyrics.py の __main__ と同じ順に呼ぶ:
    extract: extract_FB_as_lyrics(数字付き低音を歌詞にした *_lyric.xml を作る)
    align:   lyrics_to_chordify(False, False, False, translate_chord='N')(*_FB_align.xml)
    A〜D:    lyrics_to_chordify(A: F,F,F / B: T,F,F / C: T,T,F / D: T,T,T)
    E:       lyrics_to_chordify(False, True, False, algorithm_e=True)(元のコードでコメントにして止めてあるもの)
結果は <作業>/Bach_chorale_FB/FB_source/musicXML_master/BCMCL/ に書かれる(Algorithm_*_all_chords.txt と Algorithm_*/*.xml)。

matplotlib は Agg にし、plt.show は何もしない(元のコードは分布の図を窓で開く)。

使い方:
    <専用の環境>/bin/python scripts/score/harmonic_analysis/run_rules.py --work <作業のフォルダ> [--steps extract,align,A,B,C,D,E]
"""

import argparse
import contextlib
import os
import sys
import time

import matplotlib

matplotlib.use('Agg')
import matplotlib.pyplot as plt  # noqa: E402

plt.show = lambda *a, **k: plt.close('all')

ALGORITHMS = {
    'A': (False, False, False),
    'B': (True, False, False),
    'C': (True, True, False),
    'D': (True, True, True),
}


def main():
    ap = argparse.ArgumentParser(description='FB2lyrics.py の Algorithm A〜E を動かす')
    ap.add_argument('--work', required=True, help='prepare_work.py で作った作業のフォルダ')
    ap.add_argument('--steps', default='extract,align,A,B,C,D', help='する手順(カンマ区切り。extract,align,A,B,C,D,E)')
    ap.add_argument('--input', default=None,
                    help='歌詞の楽譜のフォルダ(既定: <作業>/Bach_chorale_FB/FB_source/musicXML_master。write_fb.py の出力を渡すと推定した数字から和音名を付ける)')
    ap.add_argument('--log', default=None, help='元のコードの print をここに書く(既定: <作業>/run_<手順>.log)')
    args = ap.parse_args()

    work = os.path.abspath(args.work)
    os.chdir(work)  # 元のコードは作業のフォルダからの相対パスを使う
    sys.path.insert(0, work)
    import FB2lyrics as fb  # noqa: E402  (読み込むと suspension.txt を開く)

    path = os.path.abspath(args.input) if args.input else os.path.join('.', 'Bach_chorale_FB', 'FB_source', 'musicXML_master')
    no_instrument = False
    # 元のコードはこのフォルダを extract で作る前提(--input で extract を飛ばすときのため)
    os.makedirs(os.path.join('Bach_chorale_FB', 'FB_source', 'translated_midi'), exist_ok=True)
    for step in [s.strip() for s in args.steps.split(',') if s.strip()]:
        t0 = time.time()
        log = args.log or os.path.join(path if args.input else work, f'run_{step}.log')
        with open(log, 'w') as f, contextlib.redirect_stdout(f):
            if step == 'extract':
                fb.extract_FB_as_lyrics(path, no_instrument)
            elif step == 'align':
                # 和音名を付けないので、最後の統計で 0 で割って止まる(元の __main__ でも同じ)。
                # *_FB_align.xml はその前に書き終えているので、この例外だけは無視する
                try:
                    fb.lyrics_to_chordify(False, False, False, path, no_instrument, translate_chord='N')
                except ZeroDivisionError:
                    print('(統計の 0 での割り算を無視した)')
            elif step in ALGORITHMS:
                fb.lyrics_to_chordify(*ALGORITHMS[step], path, no_instrument)
            elif step == 'E':
                fb.lyrics_to_chordify(False, True, False, path, no_instrument, True)
            else:
                sys.exit(f'知らない手順: {step}')
        fb.f_sus.flush()
        print(f'{step}: {time.time() - t0:.0f} 秒(記録 {log})', flush=True)


if __name__ == '__main__':
    main()
