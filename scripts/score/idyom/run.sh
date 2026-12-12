#!/bin/sh
# IDyOM の Lisp スクリプトを動かす(T47。T62 でスクリプトは idyom-bridge の src/idyom_bridge/lisp/ に移した)
#   scripts/score/idyom/run.sh <スクリプト(init-db・import・analyse・select・evaluate・events)> [key=value ...]
# 中身は idyom-bridge の lisp/run.sh をそのまま呼ぶ(環境変数・引数は同じ。docs/score_analysis/idyom.md の 2 節)
set -e
here=$(cd "$(dirname "$0")" && pwd)
py="$here/../../../.venv/bin/python"
[ -x "$py" ] || py=python3
run=$("$py" -c 'import idyom_bridge.core as c; print(c.RUN_SH)')
exec sh "$run" "$@"
