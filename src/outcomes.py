"""卡片结果回填：**卡片出完 24 小时后，这条帖到底怎么样了。**

## 为什么这个东西比「把卡写严谨」更重要

卡上写的每一句定性（「低粉号为主扩散」「值得人工看一眼」）都没有**兑现记录**：
三个月后没人知道这套判据准不准。而没有兑现记录，任何百分比都无法校准 ——
这和抽象度那条线的教训是同一个：分层抽样让召回虚高到 72%，真实只有 8%，
差别不在模型，在于**从来没回填过结果**。

这里做三件事，全部是**追加写、可复算**：

1. 出卡时记下每条 mid 的转/评/赞基线（`evidence_cards.base`）；
2. 24 小时后（可配）抓一次现值，算增量、算有没有进过热榜；
3. `stats_for()` 给卡上印一行「同类卡历史 N 次，后 24h 上热榜 M 次」。

## 口径

- 「上热榜」＝这条 mid 在出卡之后出现在 `monitor.hot_posts`（我们自己的热搜采样）；
- 「涨了」＝转+评+赞增量 > 0，不区分是谁转的；
- 没抓到值就**不写**这一条（R7：缺失≠0）。
"""
from __future__ import annotations
from src.endpoints import E

import time
from src import safe

COLL = "card_outcomes"
CARDS = "evidence_cards"
SHOW_API = (E.base.m + '/api/statuses/show?id=%s')


def _dbh(db):
    if db is None:
        return None
    return db.client["monitor"] if hasattr(db, "client") else db


def snapshot(gj, mid: str) -> dict:
    """一条帖当前的转/评/赞。抓不到返回 {}（不返回 0 —— 0 和「没抓到」不是一回事）。"""
    try:
        d = gj(SHOW_API % mid) or {}
        # 这个接口**把帖子放在回包顶层**（`{"id":…,"reposts_count":…}`），
        # 不是 `{"data": {...}}`。第一版只读 data，于是每张卡都「抓不到现值」
        # （2026-11-26 实测三种 URL 形状：api/statuses/show 正常返回顶层字段）。
        u = d.get("data") if isinstance(d.get("data"), dict) else d
        if not isinstance(u, dict) or "reposts_count" not in u:
            return {}
        return {"reposts": int(u.get("reposts_count") or 0),
                "comments": int(u.get("comments_count") or 0),
                "likes": int(u.get("attitudes_count") or 0),
                "at": time.time()}
    except Exception:                                       # noqa: BLE001
        return {}


def register(db, card: dict) -> None:
    """出卡时登记：卡片身份、mid 列表、以及每条 mid 的转评赞基线。"""
    db = _dbh(db)
    if db is None:
        return
    try:
        db[CARDS].update_one(
            {"_id": card["key"]},
            {"$set": {"kind": card.get("kind"), "subject": card.get("subject"),
                      "verdict": card.get("verdict"), "path": card.get("path"),
                      "day": card.get("day"), "mids": card.get("mids") or [],
                      "base": card.get("base") or {}, "at": card.get("at") or time.time()},
             "$setOnInsert": {"first_at": time.time()}},
            upsert=True)
        db[CARDS].create_index([("at", -1)])
    except Exception as e:
        safe.skip(__file__, e)
        pass


def pending(db, min_age_h: float = 24.0, limit: int = 20,
            hours: float = 24.0) -> list[dict]:
    """到点该回填的卡：出卡时间早于 `min_age_h`，且这个 age 桶还没回填过。"""
    db = _dbh(db)
    if db is None:
        return []
    cut = time.time() - min_age_h * 3600.0
    done = {d["card"] for d in db[COLL].find({"hours": hours},
                                             {"card": 1}) if d.get("card")}
    out = []
    # 议题卡/热度卡的 mids 是空的（它们不绑定具体帖子），回填对它们没意义
    for c in db[CARDS].find({"at": {"$lte": cut},
                             "mids.0": {"$exists": True}}).sort("at", -1).limit(200):
        if c["_id"] in done:
            continue
        out.append(c)
        if len(out) >= limit:
            break
    return out


def hot_hit(db, mids: list[str], since: float) -> bool:
    """出卡之后，这批 mid 有没有出现在我们自己的热搜采样里。"""
    db = _dbh(db)
    if db is None or not mids:
        return False
    try:
        return bool(db["hot_posts"].find_one(
            {"mid": {"$in": [str(m) for m in mids]}, "ts": {"$gte": since}},
            {"mid": 1}))
    except Exception:                                       # noqa: BLE001
        return False


def measure(db, gj, card: dict, hours: float = 24.0) -> dict:
    """抓现值、算增量，返回待落库的一条。没有可用数据时返回 {}。"""
    mids = [str(m) for m in (card.get("mids") or []) if m]
    if not mids:
        return {}
    base = card.get("base") or {}
    now = {}
    for m in mids[:5]:
        s = snapshot(gj, m)
        if s:
            now[m] = s
    if not now:
        return {}
    def _sum(d, k):
        return sum(int((d.get(m) or {}).get(k) or 0) for m in d)
    b_r, n_r = _sum(base, "reposts"), _sum(now, "reposts")
    b_c, n_c = _sum(base, "comments"), _sum(now, "comments")
    b_l, n_l = _sum(base, "likes"), _sum(now, "likes")
    since = float(card.get("at") or 0)
    return {"card": card["_id"], "kind": card.get("kind"), "hours": hours,
            "at": time.time(), "n_mids": len(now),
            "reposts": {"base": b_r, "now": n_r, "d": n_r - b_r},
            "comments": {"base": b_c, "now": n_c, "d": n_c - b_c},
            "likes": {"base": b_l, "now": n_l, "d": n_l - b_l},
            "hot_hit": hot_hit(db, mids, since)}


def save(db, doc: dict) -> bool:
    db = _dbh(db)
    if db is None or not doc.get("card"):
        return False
    db[COLL].update_one({"card": doc["card"], "hours": doc["hours"]},
                        {"$set": doc}, upsert=True)
    db[COLL].create_index([("card", 1), ("hours", 1)], unique=True)
    return True


def stats_for(db, kind: str, hours: float = 24.0, days: float = 30.0) -> dict:
    """同类卡的历史兑现率：多少次、几次上热榜、中位涨了多少。"""
    db = _dbh(db)
    if db is None:
        return {}
    cut = time.time() - days * 86400.0
    rows = list(db[COLL].find({"kind": kind, "hours": hours, "at": {"$gte": cut}}))
    if not rows:
        return {}
    up = [r for r in rows if (r.get("reposts", {}).get("d") or 0) > 0]
    ds = sorted([(r.get("reposts", {}).get("d") or 0) for r in rows])
    return {"n": len(rows), "hot": sum(1 for r in rows if r.get("hot_hit")),
            "grew": len(up), "d_median": ds[len(ds) // 2] if ds else 0,
            "hours": hours, "days": days}
