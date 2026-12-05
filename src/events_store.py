"""事件档（monitor.events）：把「事件族」落成库里的对象，并算**与规模无关**的比值。

为什么要有这一层：2026-12-05 实测，同一批数据换成事件级（厉娜 3,292 帖）
六信号**全部过闸** —— 2000 帖里必然存在 3 个连号 uid，`uid_segment` 在小样本上
是硬证据、在大样本上是数学必然。所以事件级不能直接套词条级的门槛，
必须换成 share（占总号数的比例），阈值要按这批分布重新定（R5）。
"""
from __future__ import annotations

import datetime as dt
from collections import Counter

from src import signals as SG

COLL = "events"


def _days(db, days: float) -> float:
    return (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)).timestamp()


def build_one(key: str, wrows: list[dict], rows: list[dict]) -> dict:
    """一个事件族的档案行。`rows` 已按 mid 去重。"""
    uids = {str(r.get("uid") or "") for r in rows if r.get("uid")}
    sig = SG.signals(rows)
    n_uids = len(uids) or 1
    per_day = Counter()
    for r in rows:
        t = r.get("ts")
        if not t:
            continue
        per_day[dt.datetime.fromtimestamp(t + 8 * 3600, dt.timezone.utc).strftime("%m-%d")] += 1
    return {
        "_id": key,
        "key": key,
        "words": [w["word"] for w in wrows],
        "n_words": len(wrows),
        "n_posts": len(rows),
        "n_uids": len(uids),
        "first_seen": min([r.get("ts") or 0 for r in rows] or [0]),
        "last_seen": max([r.get("ts") or 0 for r in rows] or [0]),
        "per_day": dict(sorted(per_day.items())),
        # 与规模无关的比值（这才是事件级能用的量）
        "repeater_share": round((sig.get("repeater_uids") or 0) / n_uids, 4),
        "batch_share": round((sig.get("batch_groups") or 0) / n_uids, 4),
        "low_share": sig.get("low_share"),
        "formation_share": round((sig.get("formation_n") or 0) / n_uids, 4),
        "sig": {k: v for k, v in sig.items() if isinstance(v, (int, float, str, bool)) or v is None},
        "updated_at": dt.datetime.now(dt.timezone.utc),
    }


def refresh(db, days: float = 7.0, min_posts: int = 4, top: int | None = None,
            write: bool = False) -> list[dict]:
    """重算事件档。`write=False` 只返回不落库。"""
    from src import eventfamily as EF
    fams = EF.mine(db, days, min_posts)
    order = sorted(fams.items(), key=lambda kv: -len(kv[1]))
    if top:
        order = order[:top]
    out = []
    for key, wrows in order:
        words = [w["word"] for w in wrows]
        cur = db["hot_posts"].find({"word": {"$in": words}, "ts": {"$gte": _days(db, days)}})
        seen, rows = set(), []
        for r in cur:
            m = str(r.get("mid") or "")
            if not m or m in seen:
                continue
            seen.add(m)
            rows.append(r)
        if not rows:
            continue
        out.append(build_one(key, wrows, rows))
    if write and out:
        coll = db[COLL]
        coll.create_index("last_seen")
        for d in out:
            coll.replace_one({"_id": d["_id"]}, d, upsert=True)
    return out


# ── 事件级报警规则 R1（2026-12-05 起观察 3 天）─────────────────────────
# 依据：60 个事件族上「与规模无关」的比值分布 —— 复读占比 p90 0.30% / max 0.63%，
# 连号占比 p90 0.42% / max 0.50%。词条级门槛搬到事件级会 14/14 全过闸
# （3,000 帖里必然有 3 个连号 uid），所以这里只用比值，不用绝对数。
EVENT_RULE = {"repeater_share": 0.003, "batch_share": 0.002}


def event_alarm(d: dict) -> tuple[bool, str]:
    """事件级 R1：复读占比 + 连号占比同时超线。返回 (是否报警, 理由)。"""
    r = float(d.get("repeater_share") or 0)
    b = float(d.get("batch_share") or 0)
    if r >= EVENT_RULE["repeater_share"] and b >= EVENT_RULE["batch_share"]:
        return True, "复读 %.2f%% · 连号 %.2f%%" % (100 * r, 100 * b)
    return False, ""
