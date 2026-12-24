"""项目根启动钩子：覆盖 python -m scripts.xxx 的入口计数。"""
from __future__ import annotations

try:
    from src import script_usage_auto as _sua
    _sua.install()
except Exception as _exc:
    try:
        from src import safe as _safe
        _safe.skip(__file__, _exc, "sitecustomize")
    except Exception:
        pass
