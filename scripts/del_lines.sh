#!/usr/bin/env bash
# 删行数闸门（R48）。用法见 scripts/del_lines.py 顶部注释。
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck disable=SC1091
source scripts/env.sh >/dev/null 2>&1
exec "$PY" -u -m scripts.del_lines "$@"
