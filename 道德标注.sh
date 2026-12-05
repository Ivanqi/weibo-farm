#!/usr/bin/env bash
# 道德资产种子集标注（23 条正/边界 + 20 条负样本）
#
# 为什么要有这个脚本：直接敲 `python -m scripts.moral_seeds` 会**静默什么都不做**——
# PATH 里的 python 是 WindowsApps 的空壳（C:\Users\dell\AppData\Local\Microsoft\WindowsApps\python），
# 它不报错、不输出、退出码 0。必须用 harness 自带的解释器（env.sh 里的 $PY）。
#
# 用法：
#   bash 道德标注.sh                # 列表
#   bash 道德标注.sh --label        # 逐条标（1 算 / 0 不算 / 2 边界 / s 跳 / q 退）
#   bash 道德标注.sh --bulk pos=算  # 整组打同一判定
#   bash 道德标注.sh --set 5=不算 9=边界
#   bash 道德标注.sh --stat         # 算精确率 / 误收率
#   bash 道德标注.sh --show 3       # 看第 3 条详情（带链接）
set -euo pipefail
cd "$(dirname "$0")"
source scripts/env.sh
exec "$PY" -u -m scripts.moral_seeds "$@"
