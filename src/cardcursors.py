"""出卡游标：上一张卡就是这一张的水位线（watermark 的朴素版）。

问题（2026-12-01）：一个 4 天前的事件，只要今天被重搜一次就重新变成"新鲜候选"；
再按"近 24 小时有没有 5 条新帖"去卡，卡在边界上的词（`泥面人今日上映` 恰好 5 条）
照样通过——因为**墙钟阈值不区分"采样稀疏"和"事件已结束"**。

游标换一种问法：**自上次告诉读者以来，有没有新东西？**
  · 第一次见到这个词 → 出卡（init）
  · 之后只有「发布时间晚于上一张卡的 `last_max_pub`」的帖算新帖
  · 新帖少于 `min_new` → 不出卡，也不写负结论（静默）
  · 出卡后把水位推到这批样本的最大发布时间

这样：慢话题不会被判死（没有新帖就是没有，不解释成"没热度"）；
重搜回来的老帖不会推动水位；同一个词能连续多天出卡时，每张卡讲的是**增量**。
"""

from __future__ import annotations

import time

from src import safe
from src import times as T

COLL = "card_cursors"
MIN_NEW = 3           # 新帖少于这个数就不出卡
MAX_SILENT_DAYS = 7.0  # 连续这么久没有新帖 → 提醒出一次"无新增"台账（避免看起来像停了）


def _coll(db):
    return db[COLL]


def get(db, key: str) -> dict:
    try:
        return _coll(db).find_one({"_id": key}) or {}
    except Exception as e:                      # noqa: BLE001
        safe.skip(__file__, e)
        return {}


def new_rows(rows, last_max_pub: float) -> list:
    """发布时间晚于水位线的那些帖（水位为 0 时全是新的）。"""
    if not last_max_pub:
        return list(rows or [])
    return [r for r in (rows or []) if T.pub_ts(r) > float(last_max_pub)]


def decide(db, key: str, rows, min_new: int = MIN_NEW) -> tuple:
    """(要不要出卡, 理由, 游标信息)。理由字符串直接印在日志/卡上给人看。"""
    # CARD_MIN_NEW=0 → 任何有样本的词都放行（手工重出卡用；默认走各自门槛）
    _env_min = __import__("os").environ.get("CARD_MIN_NEW")
    if _env_min is not None:
        try:
            min_new = int(_env_min)
        except ValueError as e:   # 环境变量写错就当没写
            safe.skip(__file__, e)
    cur = get(db, key)
    last = float(cur.get("last_max_pub") or 0.0)
    fresh = new_rows(rows, last)
    info = {"key": key, "had_cursor": bool(cur), "last_max_pub": last,
            "n_new": len(fresh), "min_new": min_new, "n_rows": len(rows or [])}
    if not cur or not last:
        return True, "第一次见到这个词（%d 条）" % len(rows or []), info
    # 2026-12-03：前两张卡放宽到 1 条新帖。
    # 起因：数据驱动候选（如「巴菲特 A股」）第一次被看见时常只有 1~2 条增量，
    # 卡在 min_new=3 上一张都出不来；而「这个词值不值得跟」恰恰要看头两张。
    _rev = int(cur.get("n_cards") or 0)      # 用 n_cards 当「第几次」
    # 2026-12-03 用户定：首次看见就出首卡，不设新增门槛（半天热的词等不到 3 条新帖）；
    # 头两张 1 条即可，第三张起才回到 min_new，避免同一词反复出新卡。
    _min = 0 if _rev == 0 else (1 if _rev < 2 else min_new)
    info["min_new"] = _min
    if len(fresh) >= _min:
        return True, "自上一张卡（%s）以来新增 %d 条（门槛 %d）" % (
            T.fmt(last), len(fresh), _min), info
    silent_days = T.age_h(last) / 24.0
    info["silent_days"] = round(silent_days, 1)
    if silent_days >= MAX_SILENT_DAYS:
        return True, "连续 %.1f 天没有新帖（上一次 %s）—— 出一次「无新增」台账" % (
            silent_days, T.fmt(last)), info
    return False, "自上一张卡（%s）以来只有 %d 条新帖（< %d），不出卡" % (
        T.fmt(last), len(fresh), _min), info


def set_(db, key: str, rows, path: str = "", day: str = "") -> dict:
    """出完卡推水位：取这批样本的**最大发布时间**，不是抓取时间。"""
    lo, hi, known, total = T.span(rows)
    cur = get(db, key)
    doc = {
        "_id": key,
        "last_max_pub": max(float(cur.get("last_max_pub") or 0.0), hi),
        "last_card_at": time.time(),
        "n_cards": int(cur.get("n_cards") or 0) + 1,
        "last_path": path,
        "last_day": day,
        "last_pub_lo": lo,
        "last_pub_hi": hi,
        "last_n": total,
        "last_n_known": known,
    }
    try:
        _coll(db).replace_one({"_id": key}, doc, upsert=True)
    except Exception as e:                      # noqa: BLE001
        safe.skip(__file__, e)
    return doc


def line(info: dict) -> str:
    """卡上的一句话（给人看，不是给机器读）。"""
    if not info:
        return ""
    if not info.get("had_cursor"):
        return "出卡口径：首次见到这个词，样本 %d 条" % info.get("n_rows", 0)
    return "出卡口径：自 %s 的水位线以来新增 %d 条（上一张卡之后的才算新帖）" % (
        T.fmt(float(info.get("last_max_pub") or 0)), int(info.get("n_new") or 0))
