"""脚本使用次数：继承接口即可计数，缓冲后批量原子写入 MongoDB。

脚本入口用法：

    from src.script_usage import ScriptUsageInterface

    class MyScript(ScriptUsageInterface):
        pass

    MyScript.record_usage()            # 记 1 次
    MyScript.record_usage(5)           # 记 5 次
    MyScript.record_usage(flush=True)  # 立刻写库

脚本路径默认从类所在模块推导：``scripts.foo`` → ``scripts/foo.py``；
直接运行 ``python scripts/foo.py`` 时从 ``sys.argv[0]`` 推导。也可设
``script_path = "scripts/foo.py"``。只接受项目 ``scripts/`` 下的脚本。

写入语义：同一进程按脚本聚合计数，达到阈值（``WF_USAGE_FLUSH_THRESHOLD``，
默认 64 次）、显式 ``flush=True`` 或进程退出时，用一次 ``bulk_write`` 把多个
脚本合并为 ``$inc``/``$min``/``$max`` upsert 到 ``monitor.script_usage``。
写失败只记 ``safe.skip`` 并保留待写计数，不影响脚本本身。读取用 ``usage_count``
或 ``scripts/script_usage.py``。
"""
from __future__ import annotations

import atexit
import os
import sys
import threading
from abc import ABC
from pathlib import Path

from . import safe
from . import times as T

USAGE_COLLECTION = "script_usage"
DEFAULT_FLUSH_THRESHOLD = 64
_ENV_THRESHOLD = "WF_USAGE_FLUSH_THRESHOLD"
_ROOT = Path(__file__).resolve().parent.parent
_SCRIPTS = (_ROOT / "scripts").resolve()

_LOCK = threading.RLock()
_PENDING: dict[str, dict] = {}
_PENDING_TOTAL = 0
_RECORDED: set[str] = set()


def normalize_script(value: str) -> str:
    """把脚本名 / 路径规范成 ``scripts/<相对路径>.py``（POSIX 分隔符）。

    接受 ``scripts.foo`` / ``scripts/foo.py`` / ``foo.py`` / 绝对路径。
    解析后不在项目 ``scripts/`` 目录内的路径一律拒绝，避免把任意路径写进库。
    """
    raw = str(value or "").strip().replace("\\", "/")
    if not raw:
        raise ValueError("脚本路径为空")
    while raw.startswith("./"):
        raw = raw[2:]
    if raw.startswith("scripts.") and "/" not in raw and not raw.endswith(".py"):
        raw = raw.replace(".", "/") + ".py"
    elif "/" not in raw:
        if not raw.endswith(".py"):
            raw += ".py"
        raw = "scripts/" + raw
    p = Path(raw)
    if not p.suffix:
        p = p.with_suffix(".py")
    candidates = [p] if p.is_absolute() else [_ROOT / p, Path.cwd() / p]
    for cand in candidates:
        try:
            res = cand.resolve()
            rel = res.relative_to(_SCRIPTS)
        except (OSError, ValueError):
            continue
        if rel.parts and ".." not in rel.parts:
            return "scripts/" + rel.as_posix()
    raise ValueError("脚本必须是项目 scripts/ 下的路径：%r" % (value,))


def resolve_script(module_name: str = "", argv0: str = "") -> str:
    """从模块名或入口路径推导 scripts 下的脚本路径。

    ``python -m scripts.foo`` 时模块名是 ``scripts.foo``；直接运行
    ``python scripts/foo.py`` 时模块名是 ``__main__``，需要靠 ``argv0``。
    """
    mod = str(module_name or "")
    if mod.startswith("scripts."):
        return normalize_script(mod)
    if argv0:
        try:
            return normalize_script(argv0)
        except ValueError:
            pass
    raise ValueError("无法确定 scripts 下的脚本路径（module=%r, argv0=%r）" % (module_name, argv0))


def _merge_pending_locked(rec: dict) -> None:
    global _PENDING_TOTAL
    key = rec["script"]
    cur = _PENDING.get(key)
    if cur is None:
        _PENDING[key] = dict(rec)
        _PENDING_TOTAL += int(rec["count"])
        return
    cur["count"] = int(cur["count"]) + int(rec["count"])
    cur["first_used_at"] = min(cur["first_used_at"], rec["first_used_at"])
    cur["last_used_at"] = max(cur["last_used_at"], rec["last_used_at"])
    if rec.get("module"):
        cur["module"] = rec["module"]
    cur["last_pid"] = rec.get("last_pid", cur.get("last_pid"))
    _PENDING_TOTAL += int(rec["count"])


def _threshold(value: int | None = None) -> int:
    if value is None:
        raw = os.environ.get(_ENV_THRESHOLD, "").strip()
        try:
            value = int(raw) if raw else DEFAULT_FLUSH_THRESHOLD
        except ValueError:
            value = DEFAULT_FLUSH_THRESHOLD
    return max(1, int(value))


def record_script_usage(script: str, count: int = 1, *, module: str = "",
                        now: float | None = None, db=None, flush: bool = False,
                        flush_threshold: int | None = None) -> int:
    """记一次（或 ``count`` 次）脚本使用；返回本次记入缓冲的计数。"""
    if isinstance(count, bool) or not isinstance(count, int):
        raise TypeError("count 必须是整数")
    if count < 0:
        raise ValueError("count 不能为负数")
    if count == 0:
        return 0
    sid = normalize_script(script)
    ts = float(T.now() if now is None else now)
    rec = {
        "script": sid,
        "module": str(module or ""),
        "count": count,
        "first_used_at": ts,
        "last_used_at": ts,
        "last_pid": os.getpid(),
    }
    with _LOCK:
        _merge_pending_locked(rec)
        _RECORDED.add(sid)
        total = _PENDING_TOTAL
    if flush or total >= _threshold(flush_threshold):
        flush_usage(db=db)
    return count


def auto_record_usage(script: str, *, module: str = "", db=None) -> int:
    """自动钩子使用：一个进程只补记一次，显式 ``record_usage`` 已记时不加倍。"""
    sid = normalize_script(script)
    with _LOCK:
        if sid in _RECORDED:
            return 0
    return record_script_usage(sid, 1, module=module, db=db, flush=True)


def record_shell_entry(script: str, *, db=None) -> int:
    """记一次 shell 入口使用（由 ``scripts/env.sh`` 在脚本 source 时调用）。

    只接受项目 ``scripts/`` 下的 ``.sh`` 文件；``env.sh`` 是环境库，不计数。
    无效路径或 ``WF_USAGE_DISABLE=1`` 时静默返回 0；真实写库失败由
    ``flush_usage`` 留痕和回滚，不向调用方抛出。
    """
    if os.environ.get("WF_USAGE_DISABLE") == "1":
        return 0
    try:
        sid = normalize_script(script)
    except ValueError:
        return 0
    if not sid.endswith(".sh") or sid == "scripts/env.sh":
        return 0
    return record_script_usage(sid, 1, module="shell", db=db, flush=True)


def flush_usage(db=None) -> int:
    """把当前进程缓冲的全部计数批量写入数据库；返回写入的使用次数。

    ``db`` 为空时懒创建默认 Mongo 连接；测试可传 ``MongoStore`` / pymongo
    Database / 假库。没有待写计数时直接返回 0，不连接数据库。写失败时用
    ``safe.skip`` 留痕并把整批计数放回缓冲，不向业务抛异常。
    """
    with _LOCK:
        if not _PENDING:
            return 0
        batch = [dict(v) for v in _PENDING.values()]
        _PENDING.clear()
        globals()["_PENDING_TOTAL"] = 0
    client = None
    try:
        if db is None:
            from pymongo import MongoClient
            from .mongo_store import default_db, default_uri
            client = MongoClient(default_uri(), serverSelectionTimeoutMS=3000)
            target = client[default_db()]
        else:
            from .mongo_store import as_db
            target = as_db(db)
        from pymongo import UpdateOne
        ops = []
        written = 0
        for rec in batch:
            c = int(rec["count"])
            if c <= 0:
                continue
            sid = rec["script"]
            update = {
                "$inc": {"count": c},
                "$min": {"first_used_at": rec["first_used_at"]},
                "$max": {"last_used_at": rec["last_used_at"]},
                "$set": {
                    "script": sid,
                    "module": rec.get("module") or "",
                    "last_pid": rec.get("last_pid", 0),
                },
            }
            ops.append(UpdateOne({"_id": sid}, update, upsert=True))
            written += c
        if not ops:
            return 0
        target[USAGE_COLLECTION].bulk_write(ops, ordered=False)
        return written
    except Exception as e:  # noqa: BLE001 - 观测设施不得影响业务
        safe.skip(__file__, e, "flush")
        with _LOCK:
            for rec in batch:
                _merge_pending_locked(rec)
        return 0
    finally:
        if client is not None:
            try:
                client.close()
            except Exception as e:  # noqa: BLE001
                safe.skip(__file__, e, "close")


def pending_usage() -> dict[str, int]:
    """当前进程尚未 flush 的按脚本计数（副本）。"""
    with _LOCK:
        return {k: int(v["count"]) for k, v in _PENDING.items()}


def usage_count(script: str, db=None) -> int:
    """读取某脚本在数据库中的累计使用次数；没有记录返回 0。"""
    sid = normalize_script(script)
    client = None
    try:
        if db is None:
            from pymongo import MongoClient
            from .mongo_store import default_db, default_uri
            client = MongoClient(default_uri(), serverSelectionTimeoutMS=3000)
            target = client[default_db()]
        else:
            from .mongo_store import as_db
            target = as_db(db)
        doc = target[USAGE_COLLECTION].find_one({"_id": sid})
        return int((doc or {}).get("count") or 0)
    finally:
        if client is not None:
            try:
                client.close()
            except Exception as e:  # noqa: BLE001
                safe.skip(__file__, e, "close")


def _reset_pending() -> None:
    """测试用：丢弃当前进程缓冲。业务不要调用（会丢计数）。"""
    global _PENDING_TOTAL
    with _LOCK:
        _PENDING.clear()
        _RECORDED.clear()
        _PENDING_TOTAL = 0


def _atexit_flush() -> None:
    if pending_usage():
        flush_usage()


atexit.register(_atexit_flush)


class ScriptUsageInterface(ABC):
    """脚本使用计数接口：继承后调用 ``record_usage`` 即可。

    子类可设置 ``script_path`` 覆盖路径推导，设置 ``flush_threshold`` 覆盖阈值；
    未设置时按模块名或入口路径推导，阈值由 `WF_USAGE_FLUSH_THRESHOLD` 控制。
    """

    script_path: str = ""
    flush_threshold: int | None = None

    @classmethod
    def usage_id(cls) -> str:
        if cls.script_path:
            return normalize_script(cls.script_path)
        argv0 = sys.argv[0] if cls.__module__ == "__main__" else ""
        return resolve_script(cls.__module__, argv0)

    @classmethod
    def record_usage(cls, count: int = 1, *, now: float | None = None, db=None,
                     flush: bool = False, flush_threshold: int | None = None) -> int:
        threshold = cls.flush_threshold if flush_threshold is None else flush_threshold
        return record_script_usage(
            cls.usage_id(), count, module=cls.__module__, now=now, db=db,
            flush=flush, flush_threshold=threshold,
        )

    @classmethod
    def flush_usage(cls, db=None) -> int:
        return flush_usage(db=db)

    @classmethod
    def usage_count(cls, db=None) -> int:
        return usage_count(cls.usage_id(), db=db)
