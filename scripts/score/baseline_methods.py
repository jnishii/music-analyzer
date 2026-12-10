"""依存を増やさない「物差し」の手法(T37): 句の境界は LBDM、調・和声は music21 の機能の組み合わせ

中身は src/score_analysis/baselines.py に移した(T44。楽曲分析アプリから走らせるため)。ここは今までの名前で使えるようにする薄い入口。
式・設定の説明は score_analysis/baselines.py と docs/score_analysis/methods.md
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'src'))
from score_analysis import baselines  # noqa: E402
from score_analysis.baselines import (LBDM_P, M21_P, TRIAD, TYPES, _beat_len, _beat_roman, _change, _thin,  # noqa: E402,F401
                                      _to_roman, lbdm_phrases, lbdm_profile, lbdm_rows, lbdm_strength, music21_rows,
                                      simple_picker)

__doc__ += '\n' + (baselines.__doc__ or '')
