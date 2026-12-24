"""为 ``scripts/`` 下的 Python 入口自动补记一次使用次数。

不逐个改写 491 个脚本：根目录与 ``scripts/`` 下的 ``sitecustomize`` 在解释器
启动时识别当前入口；退出时由 :class:`AutoUsageRecorder` 调用
``script_usage.auto_record_usage``。显式继承 ``ScriptUsageInterface`` 并调用
``record_usage`` 的脚本不会被重复计数。
"""
from __future__ import annotations

import atexit
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = (ROOT / "scripts").resolve()


def _argv_parts(argv=None) -> list[str]:
    if argv is not None:
        return [str(x) for x in argv]
    raw = getattr(sys, "orig_argv", None)
    if raw:
        return [str(x) for x in raw[1:]]
    return [str(x) for x in sys.argv[1:]]


def detect_target(argv=None, *, cwd=None) -> tuple[str, str] | None:
    """从解释器参数识别 ``(scripts/xxx.py, module)``；不匹配返回 None。"""
    parts = _argv_parts(argv)
    base = Path(cwd).resolve() if cwd else Path.cwd()
    i = 0
    while i < len(parts):
        arg = parts[i]
        if arg == "-m":
            mod = parts[i + 1] if i + 1 < len(parts) else ""
            if not mod.startswith("scripts."):
                return None
            path = (ROOT / (mod.replace(".", "/") + ".py")).resolve()
            try:
                rel = path.relative_to(SCRIPTS)
            except ValueError:
                return None
            if not path.is_file():
                return None
            return "scripts/" + rel.as_posix(), mod
        if arg in ("-c", "-"):
            return None
        if arg.endswith(".py"):
            path = Path(arg)
            if not path.is_absolute():
                path = base / path
            path = path.resolve()
            try:
                rel = path.relative_to(SCRIPTS)
            except ValueError:
                return None
            if path.suffix != ".py" or not path.is_file():
                return None
            return "scripts/" + rel.as_posix(), "__main__"
        i += 1
    return None


class AutoUsageRecorder:
    """退出时补记一次的轻量对象；只计进程启动的那一个入口脚本。"""

    def __init__(self, target: str, module: str):
        self.target = target
        self.module = module
        self._done = False

    def record(self) -> int:
        if self._done:
            return 0
        self._done = True
        try:
            from src import script_usage as SU
            return SU.auto_record_usage(self.target, module=self.module)
        except Exception as exc:  # 计数失败不能影响被统计的脚本退出
            try:
                from src import safe
                safe.skip(__file__, exc, "auto usage")
            except Exception:
                pass
            return 0


_RECORDER: AutoUsageRecorder | None = None


def install(argv=None, *, cwd=None):
    """安装自动补记钩子；已安装、非 scripts 入口或 WF_USAGE_DISABLE=1 时返回 None。"""
    global _RECORDER
    if _RECORDER is not None:
        return _RECORDER
    if os.environ.get("WF_USAGE_DISABLE") == "1":
        return None
    hit = detect_target(argv, cwd=cwd)
    if not hit:
        return None
    rec = AutoUsageRecorder(*hit)
    atexit.register(rec.record)
    _RECORDER = rec
    return rec
