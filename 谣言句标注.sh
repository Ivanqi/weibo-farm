#!/usr/bin/env bash
# 谣言句子标注（判一句是不是「可核查的事实主张」）
cd "$(dirname "$0")" || exit 1
source scripts/env.sh
exec "$PY" -u -m scripts.label_rumor_sent "$@"
