#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""红队实测 2：一个「事件」里到底有几种不同说法？

上一轮已经确认：按「同文簇」看，99.2% 的簇只有 1 个来源 = 一条原帖被转 N 次，
所以 claim 卡现在的单位（说法簇）其实在测「传播」，而传播 buzz 已经在测。

于是剩下两条路：
  C'  换成「事件 × 说法」：事件当骨架（monitor.events 现成），族内再聚说法。
  停卡 如果族内也没有几种说法，claim 这个卡型的前提就不成立。

本脚本只回答一个问题：**一个事件族里，≥5 帖、互不相同的说法有多少种？**
顺带看：这些说法里有多少带数字、数字之间有没有对不上。
"""
import re
import sys
from collections import Counter, defaultdict

sys.path.insert(0, ".")

from src import claims as CL                      # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri   # noqa: E402

RE_NUM = re.compile(r"\d+(?:\.\d+)?\s*(?:万|亿|千|百|起|人|天|年|小时|分钟|%|块|元|次)")
MIN_POSTS = 5          # 一条"说法"至少要这么多帖，否则是个人发言不是说法


def load_family(db, words, limit=3000):
    """按族内词条取帖：hot_posts 用 word，posts 用 topic。"""
    rows, seen = [], set()
    wl = [w for w in (words or []) if w]
    for coll, field in (("hot_posts", "word"), ("posts", "topic")):
        for d in db.client["monitor"][coll].find({field: {"$in": wl}}).limit(limit):
            mid = str(d.get("mid") or "")
            if not mid or mid in seen:
                continue
            t = (d.get("text") or "").strip()
            if len(t) < 12:
                continue
            seen.add(mid)
            rows.append({"mid": mid, "uid": str(d.get("uid") or ""), "text": t,
                         "seed": str(d.get("seed") or ""),
                         "reposts": int(d.get("reposts") or 0),
                         "comments": int(d.get("comments") or 0),
                         "likes": int(d.get("likes") or 0)})
    return rows


def main():
    db = MongoStore(default_uri(), default_db())
    evs = list(db.client["monitor"]["events"].find({}).sort("n_posts", -1).limit(25))
    print("事件族 %d 个（按帖数降序取前 25）\n" % len(evs))
    print("%-22s %6s %6s %6s %6s" % ("族", "帖", "说法≥5", "含数字", "数字冲突"))
    counts = []
    for e in evs:
        rows = load_family(db, e.get("words"))
        if len(rows) < 20:
            continue
        cl = [c for c in CL.cluster(rows) if (c.get("n_posts") or 0) >= MIN_POSTS]
        nums, conflict = 0, 0
        for c in cl:
            tot = Counter()
            for m in c["posts"]:
                tot.update(RE_NUM.findall(m.get("text") or ""))
            if tot:
                nums += 1
            dims = defaultdict(set)
            for k in tot:
                m = re.match(r"(\d+(?:\.\d+)?)\s*(.*)", k)
                if m:
                    dims[m.group(2)].add(m.group(1))
            if any(len(v) > 1 for v in dims.values()):
                conflict += 1
        counts.append(len(cl))
        print("%-22s %6d %6d %6d %6d"
              % (e["key"][:20], len(rows), len(cl), nums, conflict))
    if counts:
        counts.sort()
        med = counts[len(counts) // 2]
        print("\n≥%d 帖的说法数：中位 %d · 最多 %d · 为 0 的族 %d/%d"
              % (MIN_POSTS, med, max(counts), sum(1 for x in counts if x == 0), len(counts)))


if __name__ == "__main__":
    main()
