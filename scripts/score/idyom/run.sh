#!/bin/sh
# IDyOM の Lisp スクリプトを動かす(T47)。~/.sbclrc は読まない
#   scripts/score/idyom/run.sh <スクリプト(init-db・import・analyse・events)> [key=value ...]
# 環境変数: IDYOM_ENV(Quicklisp と IDyOM の場所)、IDYOM_DB(データベース。既定 output/idyom/idyom.sqlite)、
#           IDYOM_ROOT(作業のフォルダ。既定は IDYOM_DB のフォルダ)、IDYOM_HEAP_MB(SBCL のヒープ。既定 8192)。くわしくは init.lisp と docs/score_analysis/idyom.md
set -e
here=$(cd "$(dirname "$0")" && pwd)
name=$1
shift
case "$name" in
  *.lisp) script=$name ;;
  *) script="$here/$name.lisp" ;;
esac
# SBCL の既定のヒープ(1GB)では和声(h-cpitch)の予測で足りない。IDYOM_HEAP_MB で変える(MB)
exec sbcl --dynamic-space-size "${IDYOM_HEAP_MB:-8192}" --noinform --non-interactive --no-userinit \
  --load "$here/init.lisp" --load "$script" --end-toplevel-options "$@"
