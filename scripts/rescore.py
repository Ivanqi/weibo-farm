"""按当前阈值重算历史判定行的结论（whistle / rumor）。

为什么需要：判据阈值改在代码里，但库里存的是**当时**算出来的 verdict。
2026-11-23 重定狗哨/谣言阈值后，11-21~11-22 那 1440 行还挂着旧结论
（85% 疑似狗哨、84% 疑似谣言），会把「今天舆情如何」的视图带偏。

做法：只用行里已存的 detail 重算，不重跑文本——所以便宜、可重复。
- whistle：`detail.target_share` + `detail.neg_ratio` → `whistle.verdict_of()`
- rumor：`detail.clusters[0]` 重建 Cluster → `det_rumor.tier(c, n_posts)`

不动 spam：它的 verdict 依赖 formations/repeaters 的完整重算，重新推导容易出
「结论对不上分数」的错位，宁可让新轮次自然覆盖（一天就有 ~96 行新数据）。

用法：
    "$PY" -u -m scripts.rescore --days 3            # 只看
    "$PY" -u -m scripts.rescore --days 3 --write    # 落库
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta, timezone

from src import det_rumor as R
from src import whistle as W
from src.mongo_store import MongoStore, default_db, default_uri

CST = timezone(timedelta(hours=8))


def _days(n: int) -> list[str]:
    today = datetime.now(CST).date()
    return [(today - timedelta(days=i)).strftime("%Y%m%d") for i in range(n)]


HIT_VERDICTS = {"狗哨", "疑似狗哨", "疑似谣言", "未核实说法", "需核查", "疑似跨帖号协同"}


def _whistle(det: dict) -> tuple[str, float, bool] | None:
    try:
        ts = float(det.get("target_share") or 0)
        nr = float(det.get("neg_ratio") or 0)
    except (TypeError, ValueError):
        return None
    score, verdict = W.verdict_of(ts, nr)
    # `hit` 必须跟着 verdict 一起写：旧代码下 `hit` 只要「预设词命中」就是 True，
    # 于是库里留着「结论=正常议题、hit=True」这种自相矛盾的行（246 行），
    # `mongo.sh hits` 一查就全冒出来。
    return verdict, score, verdict in {"狗哨", "疑似狗哨"}


def _rumor(det: dict) -> tuple[str, float, bool] | None:
    cs = det.get("clusters") or []
    n = int(det.get("n_posts") or 0)
    if not cs or not n:
        return None
    c0 = cs[0]
    c = R.Cluster(
        claim=str(c0.get("claim") or ""),
        accounts=["u%d" % i for i in range(int(c0.get("spread") or 0))],
        n_posts=int(c0.get("posts") or 0),
        n_material=int(c0.get("material") or 0),
        n_hedge=int(c0.get("hedge") or 0),
        cohesion=float(c0.get("cohesion") or 0),
    )
    verdict, alarm = R.tier(c, n)
    return verdict, c.score, bool(alarm)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="按当前阈值重算历史判定")
    ap.add_argument("--days", type=int, default=3)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--modules", default="whistle,rumor")
    args = ap.parse_args(argv)

    mods = [m.strip() for m in args.modules.split(",") if m.strip()]
    cli = MongoStore(default_uri(), default_db()).db.client
    days = _days(args.days)
    total_changed = 0

    for line in mods:
        fn = {"whistle": _whistle, "rumor": _rumor}.get(line)
        if not fn:
            print(f"  跳过未知模块 {line}")
            continue
        for day in days:
            coll = cli[line][day]
            rows = list(coll.find({"module": line}, {"_id": 1, "verdict": 1,
                                                    "score": 1, "hit": 1, "detail": 1}))
            before: dict[str, int] = {}
            after: dict[str, int] = {}
            changed = 0
            for r in rows:
                det = r.get("detail") or {}
                got = fn(det)
                if not got:
                    continue
                verdict, score, hit = got
                old_v = r.get("verdict") or (det.get("verdict") or "")
                before[old_v] = before.get(old_v, 0) + 1
                after[verdict] = after.get(verdict, 0) + 1
                if (old_v == verdict and bool(r.get("hit")) == hit
                        and abs(float(r.get("score") or 0) - score) < 1e-6):
                    continue
                changed += 1
                if args.write:
                    coll.update_one({"_id": r["_id"]}, {"$set": {
                        "verdict": verdict, "score": round(float(score), 3),
                        "hit": hit, "detail.verdict": verdict,
                    }})
            total_changed += changed
            if rows:
                print(f"  {line}.{day}: {len(rows)} 行 · 变化 {changed} · "
                      f"旧 {dict(sorted(before.items(), key=lambda kv: -kv[1])[:4])} → "
                      f"新 {dict(sorted(after.items(), key=lambda kv: -kv[1])[:4])}")

    print(("已写库" if args.write else "未写库（加 --write）") + f" · 共 {total_changed} 行待更新")
    return 0


if __name__ == "__main__":
    sys.exit(main())
