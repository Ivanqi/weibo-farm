"""榜外热度榜（零请求）：没上热搜，但很多人在聊。

算法（2026-12-09）：`hot_posts` 近 N 天按词条计数 ÷ (1 + `hot_items` 上榜次数)。
为什么要除：热搜是平台选择的结果，帖量是「有人在聊」的结果；两者之比越高，
越可能是「在聊但没上榜」。品类词（好价/领券/代言…）先剔掉——它们天然帖多榜少。

输出两列时间分布：近 24h 帖数 / 前 6 天日均，用来看「还在涨 / 已经过去」。
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys

from src.mongo_store import MongoStore, default_db, default_uri


def _cats() -> set[str]:
    try:
        from scripts.evidence_words import CATEGORY_WORDS
        return set(CATEGORY_WORDS)
    except Exception:                                        # noqa: BLE001
        return set()


def scan(db, days: float = 7.0, min_posts: int = 150) -> list[dict]:
    now = dt.datetime.now(dt.timezone.utc)
    cut = (now - dt.timedelta(days=days)).timestamp()
    cut24 = (now - dt.timedelta(hours=24)).timestamp()
    hp = db["hot_posts"]
    tot: dict[str, int] = {}
    rec: dict[str, int] = {}
    for r in hp.aggregate([{"$match": {"ts": {"$gte": cut}}},
                           {"$group": {"_id": "$word", "n": {"$sum": 1}}}]):
        tot[r["_id"]] = int(r["n"])
    for r in hp.aggregate([{"$match": {"ts": {"$gte": cut24}}},
                           {"$group": {"_id": "$word", "n": {"$sum": 1}}}]):
        rec[r["_id"]] = int(r["n"])
    last: dict[str, float] = {}
    for r in hp.aggregate([{"$match": {"ts": {"$gte": cut}}},
                           {"$group": {"_id": "$word", "t": {"$max": "$ts"}}}]):
        last[r["_id"]] = float(r["t"])
    onb: dict[str, int] = {}
    for r in db["hot_items"].aggregate([{"$match": {"ts": {"$gte": cut}}},
                                        {"$group": {"_id": "$word", "k": {"$sum": 1}}}]):
        onb[r["_id"]] = int(r["k"])

    cats = _cats()
    out = []
    for w, n in tot.items():
        if n < min_posts or w in cats:
            continue
        k = onb.get(w, 0)
        base = max(1.0, (days - 1) / 1.0)      # 前 6 天日均（approximate）
        prev = max(0.0, (n - rec.get(w, 0)) / base)
        out.append({
            "word": w, "posts": n, "onboard": k,
            "ratio": n / (1 + k),
            "last24": rec.get(w, 0),
            "prev_day": prev,
            "speed": (rec.get(w, 0) / prev) if prev else (9.9 if rec.get(w, 0) else 0.0),
            "quiet_h": (now.timestamp() - last.get(w, cut)) / 3600.0,
        })
    out.sort(key=lambda x: -x["ratio"])
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="榜外热度榜")
    ap.add_argument("--days", type=float, default=7.0)
    ap.add_argument("--min", type=int, default=150, help="最少帖数")
    ap.add_argument("--top", type=int, default=20)
    ap.add_argument("--all", action="store_true", help="含已上过榜的词")
    a = ap.parse_args(argv)

    db = MongoStore(default_uri(), default_db()).client["monitor"]
    rows = scan(db, a.days, a.min)
    if not a.all:
        rows = [r for r in rows if r["onboard"] == 0]
    if not rows:
        print("没有符合条件的词条")
        return 0
    print("榜外热度（近 %g 天 · ≥%d 帖 · 上榜 0 次 · 已剔品类词）" % (a.days, a.min))
    print("%-28s %6s %6s %7s %7s %10s" % ("词条", "总帖", "近24h", "帖/榜", "加速度", "采集状态"))
    for r in rows[: a.top]:
        q = r["quiet_h"]
        state = "采集中" if q < 6 else ("停采 %d 天" % (q / 24) if q >= 24 else "停采 %d 小时" % q)
        print("%-28s %6d %6d %7.0f %7s %10s"
              % (r["word"][:26], r["posts"], r["last24"], r["ratio"],
                 "%.1fx" % r["speed"] if r["speed"] < 9 else "新", state))
    print("\n加速度 = 近 24h 帖 / 前 6 天日均；「新」= 前 6 天几乎没有。")
    print("读法：帖/榜 大 + 「采集中」= 在聊且没上榜（值得搜）。")
    print("!! 「停采 N 天」的加速度 0 是**我们不再搜它**，不是话题凉了 —— 2026-12-09 实测踩过。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
