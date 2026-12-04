"""回填 `posts.intent`（模型版，只写可信三档）。

用法：
    python -m scripts.backfill_intent --days 7 --write
    python -m scripts.backfill_intent --days 7 --write --only-missing
    python -m scripts.backfill_intent --report            # 只看分布

口径（2026-12-04 人标集 178 条实测）：
    intent 只写 assert / accuse / flex（且 prob ≥ INTENT_THR）；
    其余类别的候选写进 intent_tags，不进 intent —— promo 交 cohort、mock 交 irony。
"""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.mongo_store import MongoStore, default_db, default_uri   # noqa: E402


def _rows(st, days: float, only_missing: bool, limit: int) -> list[dict]:
    cut = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)
    # 用 when_ts（发布时刻，epoch 秒）；`at` 在历史行里常是 None，不能当时间轴（R6）
    q: dict = {"when_ts": {"$gte": cut.timestamp()}}
    if only_missing:
        q["intent_src"] = {"$ne": "model"}
    col = st.client["monitor"]["posts"]
    rows = list(col.find(q, {"mid": 1, "text": 1}).limit(limit or 0))
    if not rows:                                   # 老数据没有 when_ts 时退回「最近 N 条」
        rows = list(col.find({}, {"mid": 1, "text": 1}).sort("_id", -1).limit(limit or 2000))
    return rows


def report(st) -> None:
    col = st.client["monitor"]["posts"]
    tot = col.count_documents({})
    print("posts 总计 %d" % tot)
    print("\n按来源：")
    for k, v in sorted(collections.Counter(
            d.get("intent_src") or "(无)" for d in col.find({}, {"intent_src": 1})).items(),
            key=lambda x: -x[1]):
        print("  %-8s %6d  %5.1f%%" % (k, v, 100 * v / max(tot, 1)))
    print("\n近 7 天 intent 分布（模型写的）：")
    cut = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=7)).timestamp()
    rows = list(col.find({"when_ts": {"$gte": cut}, "intent_src": "model"},
                         {"intent": 1, "topic": 1}))
    c = collections.Counter((r.get("intent") or "(无)") for r in rows)
    for k, v in c.most_common():
        print("  %-16s %5d  %5.1f%%" % (k, v, 100 * v / max(len(rows), 1)))
    print("\n按议题（只算 accuse / flex）：")
    per = collections.defaultdict(collections.Counter)
    for r in rows:
        per[r.get("topic") or "?"][r.get("intent") or "(无)"] += 1
    for t, cc in sorted(per.items(), key=lambda x: -sum(x[1].values()))[:12]:
        n = sum(cc.values())
        print("  %-10s n=%-5d accuse %4.1f%%  flex %4.1f%%"
              % (t, n, 100 * cc.get("accuse", 0) / n, 100 * cc.get("flex", 0) / n))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=7.0)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--only-missing", action="store_true")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--report", action="store_true")
    a = ap.parse_args()

    st = MongoStore(default_uri(), default_db())
    if a.report:
        report(st)
        return 0

    from src import intent_model as IM

    if not IM.enabled():
        print("INTENT_MODEL=0，模型版被关掉；先 unset 再跑")
        return 1
    rows = _rows(st, a.days, a.only_missing, a.limit)
    print("待判 %d 条（近 %s 天%s）" % (len(rows), a.days, "· 只补缺失" if a.only_missing else ""))
    if not rows:
        return 0

    col = st.client["monitor"]["posts"]
    preds = IM.predict([r.get("text") or "" for r in rows])
    n_w = 0
    from pymongo import UpdateOne

    ops = []
    for r, (lab, p) in zip(rows, preds):
        usable = lab in IM.USABLE and p >= IM.THR
        upd = {"intent_src": "model",
               "intent_tags": ["模型:" + lab, "p=%.2f" % p]}
        if usable:
            upd["intent"] = lab
            upd["intent_score"] = round(p, 3)
        else:
            upd["intent"] = ""
            upd["intent_score"] = round(p, 3)
        ops.append(UpdateOne({"_id": r["_id"]}, {"$set": upd}))
        if a.write and len(ops) >= 500:
            col.bulk_write(ops, ordered=False)
            n_w += len(ops)
            ops = []
    if a.write and ops:
        col.bulk_write(ops, ordered=False)
        n_w += len(ops)
    if a.write:
        print("写回 %d 条" % n_w)
        report(st)
    else:
        c = collections.Counter(lab for lab, _ in preds)
        print("（dry run）预测分布：", dict(c.most_common()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
