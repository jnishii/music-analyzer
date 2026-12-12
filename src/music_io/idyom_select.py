"""観点の自動選択を並べて動かす(T58。T62 で idyom-bridge の idyom_bridge/select.py に移した)

このリポジトリの呼び出し(scripts/score/idyom_analyze.py)と検査のために、そのまま見せる。
"""
from idyom_bridge.select import (  # noqa: F401
    DEFAULT_WORKER_HEAP_MB, MEMORY_SHARE, Search, combinations, default_workers, lisp_list, physical_memory_mb, select)
