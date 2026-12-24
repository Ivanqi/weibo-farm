#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
source scripts/env.sh
exec "$PY" -u -m scripts.label_polarity "$@"
