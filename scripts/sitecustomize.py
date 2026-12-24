"""scripts 目录启动钩子：覆盖 python scripts/xxx.py 的直接执行计数。"""
from __future__ import annotations

import sys
from pathlib import Path

_root = str(Path(__file__).resolve().parent.parent)
if _root not in sys.path:
    sys.path.insert(0, _root)

try:
    from src import script_usage_auto as _sua
    _sua.install()
except Exception as _exc:
    try:
        from src import safe as _safe
        _safe.skip(__file__, _exc, "sitecustomize scripts")
    except Exception:
        pass
