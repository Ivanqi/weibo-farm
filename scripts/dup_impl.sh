#!/usr/bin/env bash
# 重复实现扫描（R47 的判据）。用法见 scripts/dup_impl.py 顶部注释。
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck disable=SC1091
source scripts/env.sh >/dev/null 2>&1
exec "$PY" -u -m scripts.dup_impl "$@"
