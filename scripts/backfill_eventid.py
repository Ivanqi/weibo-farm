"""给已有帖补事件 ID（2026-12-10）。

实体层（`scripts/entity_stream.py`）新抓的帖在落库前就带 `event_id`；这个脚本补**历史**：
按天把 `monitor.hot_posts` 里的帖按「实体」（`entity` 字段，缺了用 `word`）分组，
逐组调用 `src/eventid.assign`，把 `event_id/event_act/event_acts` 写回原文档。

用法
----
    python -m scripts.backfill_eventid --days 3 --dry     # 只看会分成几轮
    python -m scripts.backfill_eventid --days 3 --write   # 真写
    python -m scripts.backfill_eventid --days 3 --show 10 # 写完后列最大的 10 轮

两条注意
--------
1. **按发布时间归轮，不按入库时间**。入库时间是「我们何时抓到」，同一件事被不同词条
   抓到的时刻能差两天，用它归轮会把一轮劈成几段（R37）。
2. `--dry` 也**不调** `assign(write=True)`，所以不会给 `monitor.event_ids` 留半截数据。
"""

from __future__ import annotations

import argparse
import time

from pymongo import UpdateOne

from src import eventid as EID
from src.mongo_store import MongoStore, default_db, default_uri
from src import times as T

COLL = "hot_posts"
CHUNK = 400


def _cat_words() -> set:
    """品类词（好价/百亿补贴/领券…）。它们是「卖货措辞」不是事件，不该成轮次。"""
    try:
        from scripts.evidence_words import CATEGORY_WORDS
        return set(CATEGORY_WORDS)
    except Exception as e:  # noqa: BLE001
        from src.safe import skip
        skip(__file__, e)
        return set()


_CAT = _cat_words()


def _is_junk(ent: str) -> bool:
    return (ent in _CAT) or (len(ent) < 2) or (len(ent) > 12)


def _load(db, days: float, only_missing: bool, junk: set | None = None) -> list[dict]:
    lo = time.time() - days * 86400
    q: dict = {}
    if only_missing:
        q["event_id"] = {"$exists": False}
    rows = []
    for d in db[COLL].find(q):
        ts = T.seen_ts(d) or 0
        if ts and ts < lo:
            continue
        ent = str(d.get("entity") or "").strip()
        if not ent:
            # 老数据没有 entity：**从词条里剥主体**，不能直接拿词条当实体。
            # 2026-12-10 第一次就这么干，结果 `梁杰财的妻子没在广东` /
            # `梁杰财家属募款最新目标1210万美元` 各成一个「实体」，
            # 267 个词条照旧是 267 件事 —— 剥完才并成「梁杰财」。
            ent = EID.entity_norm(str(d.get("word") or ""))
        ent = ent.strip()
        if not ent:
            continue
        if _is_junk(ent):
            junk.add(ent)
            continue
        d["entity"] = ent
        rows.append(d)
    return rows


def main() -> int:
    ap = argparse.ArgumentParser(description="给 hot_posts 历史帖补事件 ID")
    ap.add_argument("--days", type=float, default=3.0)
    ap.add_argument("--dry", action="store_true", help="只算不写")
    ap.add_argument("--write", action="store_true", help="真写（不给就按 dry 处理）")
    ap.add_argument("--all", action="store_true", help="连已带 event_id 的也重算")
    ap.add_argument("--show", type=int, default=0, help="写完后列最大的 N 轮")
    a = ap.parse_args()

    store = MongoStore(default_uri(), default_db())
    # **`monitor` 是数据库名，不是集合名**（库=检测线 monitor/whistle/rumor/spam，
    # 集合=检测日）。写成 `as_db(store)["monitor"]` 会拿到一个名叫 monitor 的集合，
    # 永远返回 0 行且不报错 —— 2026-12-10 第一次跑就是这样「0 条候选」。
    db = store.client["monitor"]
    junk: set = set()
    rows = _load(db, a.days, only_missing=not a.all, junk=junk)
    print("近 %.1f 天候选帖 %d 条（%s）" % (a.days, len(rows),
                                          "全部重算" if a.all else "只补没有 event_id 的"))
    if junk:
        print("  剔除 %d 个品类/超长实体：%s" % (len(junk), " / ".join(sorted(junk)[:8])))
    if not rows:
        return 0

    total = {"n": 0, "join": 0, "new": 0, "no_act": 0, "no_entity": 0, "rounds": 0, "keys": {}}
    write = a.write and not a.dry
    for i in range(0, len(rows), CHUNK):
        part = rows[i:i + CHUNK]
        st = EID.assign(db, part, write=write)
        for k in ("n", "join", "new", "no_act", "no_entity", "rounds"):
            total[k] += st.get(k) or 0
        print("  " + EID.line(st))
        if write:
            ops = [UpdateOne({"_id": d["_id"]},
                             {"$set": {"event_id": d["event_id"],
                                       "event_act": d.get("event_act"),
                                       "event_acts": d.get("event_acts") or [],
                                       "entity": d.get("entity")}})
                   for d in part if d.get("event_id")]
            if ops:
                db[COLL].bulk_write(ops, ordered=False)

    print("合计：" + EID.line(total))
    if write:
        from collections import Counter
        c = Counter()
        for d in rows:
            if d.get("event_id"):
                c[(d.get("entity"), d.get("event_act"))] += 1
        print("  轮次 %d 个 · 最大的 5 个：" % len(c))
        for (ent, act), n in c.most_common(5):
            print("    %s / %s  %d 条" % (ent, act, n))
    if a.show:
        for d in db["event_ids"].find({}).sort("n", -1).limit(a.show):
            print("  %s  %s/%s  n=%s  号 %d  例：%s"
                  % (d["_id"], d.get("entity"), d.get("act"), d.get("n"),
                     len(d.get("uids") or []), (d.get("examples") or [""])[0][:40]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
