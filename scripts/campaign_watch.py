"""战役扫描：把「这一轮打的是谁、讲哪版、换了几批号」落成台账并出警报。

为什么不是每天跑一次报告，而是每小时跑：
轮换制的形状是「同一叙事第 N 次出现、每次一批全新号」。这个形状只有**连续观测**
才看得出来 —— 隔一天看一次，只能看到「有 20 条微博」，看不出 20 个号互不相交。

    "$PY" -u -m scripts.campaign_watch                # 扫一遍，打印台账与警报
    "$PY" -u -m scripts.campaign_watch --write        # 落库 monitor.campaigns
    "$PY" -u -m scripts.campaign_watch --days 14 --min-posts 4

读法：
  · 帖/号/天    规模与复现
  · 新增号      今天第一次出现的账号数（轮换的直接证据）
  · 重合        相邻两次出现的账号 Jaccard（≈0 = 每次全新号）
  · 同文/低粉/官媒  叙事是否逐字复制、账号是否低粉、有没有官媒参与
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import campaign as C          # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri  # noqa: E402


def _terms(db, rows) -> list[str]:
    try:
        from src.target_infer import targets_for
        out: list[str] = []
        for t in {r.get("topic") for r in rows if r.get("topic")}:
            out.extend(targets_for(t))
        return sorted(set(out))
    except Exception:                                      # noqa: BLE001
        return []


def scan(db, days: float = 7.0, min_posts: int = 5, terms: list[str] | None = None):
    """读窗口 → 聚类 → 对台账 → 返回 (linked, camps)。"""
    since = time.time() - days * 86400
    rows = list(db.posts.find({"fetched_at": {"$gte": since}},
                              {"_id": 0, "mid": 1, "uid": 1, "name": 1, "text": 1,
                               "topic": 1, "followers": 1, "followers_src": 1,
                               "fetched_at": 1}))
    camps = C.build(rows, terms=terms if terms is not None else _terms(db, rows),
                    min_posts=min_posts)
    stored = list(db.client["monitor"]["campaigns"].find({}))
    linked = C.link(stored, camps)
    return linked, camps


def write(db, linked: list[dict]) -> int:
    return C.save_ledger(db, linked)


def _write_old(db, linked: list[dict]) -> int:
    """按 kid 覆盖写；新战役给一个新 kid（用当轮样本的指纹）。"""
    import hashlib
    coll = db.client["monitor"]["campaigns"]
    now = time.time()
    n = 0
    for it in linked:
        kid = it["kid"] or hashlib.sha1(
            (it["target"] + "|" + it["sample"]).encode("utf-8")).hexdigest()[:16]
        first = (coll.find_one({"kid": kid}, {"first_seen": 1}) or {}).get("first_seen", now)
        doc = dict(it)
        doc.update({"kid": kid, "first_seen": first, "last_seen": now,
                    "n_new_uids": it["n_new_uids"]})
        coll.update_one({"kid": kid}, {"$set": doc}, upsert=True)
        n += 1
    return n


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=7.0)
    ap.add_argument("--min-posts", type=int, default=5)
    ap.add_argument("--top", type=int, default=12)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--alerts", action="store_true", help="只打印警报")
    ap.add_argument("--expire-days", type=float, default=C.EXPIRE_DAYS,
                    help="台账保留天数（默认 45；0 = 不清理）")
    args = ap.parse_args()

    store = MongoStore(default_uri(), default_db())
    db = store.db
    t0 = time.time()
    linked, camps = scan(db, args.days, args.min_posts)
    dt = time.time() - t0
    print(f"近 {args.days:g} 天 · 聚出 {len(camps)} 个战役 · {dt:.1f}s")
    if args.write:
        print(f"落库 {write(db, linked)} 个到 monitor.campaigns"
              f"（保留 {args.expire_days:g} 天，超期自动清）")

    al = C.alerts_for(linked, min_posts=args.min_posts)
    if al:
        print("\n警报：")
        for ln in al:
            print("  " + ln)
    else:
        print("\n没有新战役、也没有换号加速（这不等于没水军，只说明这一轮没有新形态）")

    if not args.alerts:
        print("\n  靶子  帖  号 天 新增 重合 同文 低粉 官媒  叙事")
        for it in linked[:args.top]:
            j = "—" if it["uid_jaccard"] < 0 else "%.2f" % it["uid_jaccard"]
            print("%-6s %-4d %-3d %-2d %-4d %-4s %3.0f%% %3.0f%% %3.0f%%  %s"
                  % ((it["target"] or "—")[:6], it["n_posts"], it["n_uids"],
                     len(it["days"]), it["n_new_uids"], j,
                     100 * it["verbatim_share"], 100 * it["low_fan_share"],
                     100 * it["media_share"], it["sample"][:36]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
