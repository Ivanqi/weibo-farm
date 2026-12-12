"""心跳：告诉调度层「我还在跑，而且我干出了东西」。

存在的理由（两次真实事故）：
1. 进程活着但**空转**——`_full_text(sess, …)` 的 NameError 让每个关键词 60ms 就 break，
   日志一直在打印，看起来健康，实际两天没抓到任何东西；
2. 进程死了但没人知道——`except` 把异常吞成「没信号」，第二天翻日志才发现。

所以这里记两类东西：
- `at`：最后心跳时刻（判死）；
- `items_out`：上一轮**实际产出**（判空转）。`items_out=None` 表示「这一轮没有产出概念」
  （比如只拍一张快照的脚本），**不参与**零产出判定 —— 缺失不等于 0（规则 R7）。

告警判据放在 `scripts/sched.py`：
- `at` 超过 `stale_after` → 疑似停滞 / 已死；
- `items_out == 0` 连续 `zero_rounds` 轮（默认 3）→ **空转**（心跳新鲜但没干活）。

集合：`monitor.heartbeat`，一插件一行（`_id = name`），保留最近 `KEEP` 轮历史。
"""
from __future__ import annotations

import hashlib
import os
import time
from pathlib import Path
from src import safe

KEEP = 20          # 保留最近多少轮历史（够看趋势，不至于把集合撑大）
COLL = "heartbeat"

_ROOT = Path(__file__).resolve().parents[1]


def code_md5() -> str:
    """当前代码指纹（src/*.py + scripts/*.py 的 sha1 前 8 位）。

    用途：判断「这个心跳是旧代码写的」。比 mtime 稳（mtime 会被 touch 骗）。
    """
    h = hashlib.sha1()
    for d in ("src", "scripts"):
        for p in sorted((_ROOT / d).rglob("*.py")):
            try:
                h.update(p.name.encode())
                h.update(str(int(p.stat().st_mtime)).encode())
            except OSError as e:
                safe.skip(__file__, e)
                continue
    return h.hexdigest()[:8]


def beat(name: str, items_out: int | None = None, *, ok: bool = True,
         err: str | None = None, took_s: float | None = None,
         round_no: int | None = None, quota_wait_s: float | None = None,
         extra: dict | None = None) -> None:
    """写一次心跳。**绝不让心跳失败影响业务**：所有异常都吞掉。

    这是少数该吞异常的地方 —— 心跳是观测设施，观测设施挂了不能连带业务挂。
    """
    try:
        from src.mongo_store import MongoStore, as_db, default_db, default_uri

        store = MongoStore(default_uri(), default_db())
        db = as_db(store)
        now = time.time()
        prev = db[COLL].find_one({"_id": name}) or {}
        streak = 0
        if items_out is not None:
            streak = int(prev.get("zero_streak") or 0)
            streak = streak + 1 if items_out <= 0 else 0
        doc = {
            "_id": name,
            "at": now,
            "ok": bool(ok),
            "items_out": items_out,
            "prev_items_out": prev.get("items_out"),
            "zero_streak": streak,
            "round_no": (round_no if round_no is not None
                         else int(prev.get("round_no") or 0) + 1),
            "took_s": took_s,
            "quota_wait_s": quota_wait_s,
            "err": (str(err)[:400] if err else None),
            "code_md5": code_md5(),
            "pid": os.getpid(),
            "started_at": prev.get("started_at") or now,
        }
        if extra:
            doc["extra"] = extra
        # 历史只记**有产出概念的轮次**（`items_out is not None`）。
        # 2026-12-12：长任务每 45 秒打一次保活（items=None），20 条保活会把
        # 20 条真轮次挤出 `KEEP` 窗口，`scripts/out_volume.py` 的量级基线随之消失
        # —— 判据存在、样本被自己的保活冲掉，是同一类「观测设施自杀」。
        hist = (prev.get("history") or [])
        if items_out is not None:
            hist.append({"at": now, "items_out": items_out, "ok": bool(ok)})
        doc["history"] = hist[-KEEP:]
        db[COLL].replace_one({"_id": name}, doc, upsert=True)
    except Exception as e:
        safe.skip(__file__, e)
        pass


def all_beats() -> dict[str, dict]:
    """读出所有心跳，`{name: doc}`。读失败返回空字典。"""
    try:
        from src.mongo_store import MongoStore, as_db, default_db, default_uri

        db = as_db(MongoStore(default_uri(), default_db()))
        return {d["_id"]: d for d in db[COLL].find({})}
    except Exception:  # noqa: BLE001
        return {}


def judge(doc: dict, now: float, stale_after: float, zero_rounds: int = 3) -> tuple[str, str]:
    """把一个心跳判成 `(状态, 说明)`。状态：ok / stale / zero / err。"""
    if not doc:
        return "absent", "从未心跳"
    at = float(doc.get("at") or 0)
    age = now - at
    if age > stale_after:
        return "stale", f"{age/60:.0f} 分钟没心跳"
    if doc.get("ok") is False:
        return "err", str(doc.get("err") or "上一轮失败")[:60]
    streak = int(doc.get("zero_streak") or 0)
    if streak >= zero_rounds:
        return "zero", f"连续 {streak} 轮零产出"
    return "ok", f"{age/60:.0f} 分钟前"
