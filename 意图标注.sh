#!/usr/bin/env bash
# 意图核验集标注（人标 100~150 条，用来给 models/intent_clf 报 P/R）
#
#   bash 意图标注.sh            # 继续标
#   bash 意图标注.sh --stat     # 进度与分布
#   bash 意图标注.sh --guide    # 判定标准
#   bash 意图标注.sh --all      # 重标
#
# 键位：1~8 选标签 / 0 判不出 / s 跳过 / u 撤销 / q 退出
set -euo pipefail
cd "$(dirname "$0")"
# shellcheck disable=SC1091
source scripts/env.sh

if [ ! -f data/intent/val_tasks.tsv ]; then
  echo "→ 先抽任务（与训练集不重叠，150 条）"
  "$PY" -u -m scripts.build_intent_val
fi

exec "$PY" -u -m scripts.label_intent "$@"
