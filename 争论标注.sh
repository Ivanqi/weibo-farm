#!/usr/bin/env bash
# 争论地图标注入口（2026-12-10）
#
# 为什么要有这个壳：本机 PATH 里的 `python` 是 WindowsApps 的空壳，
# 直接 `python -m scripts.debate_label` 会「没反应、退出码 0」。
# 一律走这个脚本，它 source env.sh 拿到 harness python。
set -euo pipefail
cd "$(dirname "$0")"
# shellcheck disable=SC1091
source scripts/env.sh
exec "$PY" -u -m scripts.debate_label "$@"
