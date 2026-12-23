#!/usr/bin/env bash
# 早期风险预测研究线盲审标注（独立于生产卡）。
#
# 五个键：1 不实  2 误导/部分不实  3 属实  4 未核实  5 不可核查
#         s 保存退出  u 撤销上一条  k 看规范  n 跳过（不落盘）
#
# 1/2/3 必须填可复核的证据 URL；4/5 可空。默认从中断处继续，
# 本地结果写到 data/early_audit_labels.jsonl。
#
# 用法：
#   bash 早期研究标注.sh
#   bash 早期研究标注.sh --stat
#   bash 早期研究标注.sh --guide
#   bash 早期研究标注.sh --limit 30
#   bash 早期研究标注.sh --annotator 你的名字
#
# 标完导入（先预览，再 --write 才写研究集合）：
#   "$PY" -u -m scripts.early_research audit-label --input data/early_audit_labels.jsonl
#   "$PY" -u -m scripts.early_research audit-label --input data/early_audit_labels.jsonl --write
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/env.sh
exec "$PY" -u -m scripts.label_early_research "$@"
