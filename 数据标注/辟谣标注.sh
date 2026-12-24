#!/usr/bin/env bash
# 否认型标注启动器（150 条）。
#
# 为什么需要这个文件：本机 PATH 里的 `python` 是 WindowsApps 的假壳 ——
# 跑起来不报错、不输出、直接退出，看起来像「执行没反应」。
#
# 用法：
#   bash 辟谣标注.sh              从中断处接着标（推荐）
#   bash 辟谣标注.sh --stat       进度 + 分布
#   bash 辟谣标注.sh --guide      看判断规范
#   bash 辟谣标注.sh --all        从头重标
#   bash 辟谣标注.sh --limit 30   先标 30 条试手感
#
# 五个键：1 不是否认  2 不太像  3 证据不足  4 弱否认  5 强否认
#         s 保存退出   u 回退上一条   k 看规范
#
# 标完的文件：data/denial/labels.jsonl（每 10 条自动落盘）
set -euo pipefail
cd "$(dirname "$0")"
source scripts/env.sh
exec "$PY" -u -m scripts.label_denial "$@"
