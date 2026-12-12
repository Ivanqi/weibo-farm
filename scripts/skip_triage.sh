#!/usr/bin/env bash
# 被吞异常分诊（src/safe.py 的消费者）。用法见 scripts/skip_triage.py 顶部注释。
# PATH 里的 python 是 WindowsApps 空壳，必须走 env.sh 里的 $PY。
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck disable=SC1091
source scripts/env.sh >/dev/null 2>&1
exec "$PY" -u -m scripts.skip_triage "$@"
