#!/usr/bin/env bash
# 解释框架标注（2026-12-10）。为什么包一层：PATH 里的 python 是 WindowsApps 空壳
# （不报错、不输出、退出码 0），直接 `python -m scripts.framework_label` 会「没反应」。
set -euo pipefail
cd "$(dirname "$0")"
# shellcheck source=scripts/env.sh
source scripts/env.sh
exec "$PY" -u -m scripts.framework_label "$@"
