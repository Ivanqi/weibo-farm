#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""红队实测：claim 卡的「事实核对」到底能不能做、有没有必要做。

三个要证伪的假设（我自己上一轮的方案）：
  H1「说法里的数字能抽出来」——抽不出来，事实层就是空的。
  H2「同一簇是同一个说法」——如果簇内全是同一条原帖的转发，那事实核对只需核 1 条，
     整张卡就没必要存在（致命）。
  H3「数字在不同说法间会打架」——不打架的话，「跨帖一致性」这个更好的解法也不成立。
"""
import re
import sys
from collections import Counter

sys.path.insert(0, ".")

from src import claims as CL                     # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri   # noqa: E402

RE_NUM = re.compile(r"\d+(?:\.\d+)?\s*(?:万|亿|千|百|起|人|天|年|小时|分钟|%|块|元|次)")


def load(db, hours=72, limit=20000):
    import datetime as dt
    cut = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=hours)
    rows = []
    for coll in ("posts", "hot_posts"):
        q = {"$or": [{"ts": {"$gte": cut.timestamp()}},
                     {"fetched_at": {"$gte": cut}}]} if coll == "hot_posts" else {}
        for d in db.client["monitor"][coll].find(q).limit(limit):
            t = (d.get("text") or "").strip()
            if len(t) < 12:
                continue
            rows.append({"mid": str(d.get("mid") or ""),
                         "uid": str(d.get("uid") or ""),
                         "text": t,
                         "seed": str(d.get("seed") or ""),
                         "topic": d.get("topic") or d.get("word") or "",
                         "reposts": int(d.get("reposts") or 0),
                         "comments": int(d.get("comments") or 0),
                         "likes": int(d.get("likes") or 0)})
    return rows


def main():
    db = MongoStore(default_uri(), default_db())
    rows = load(db)
    print("样本 %d 条（近 72h，posts+hot_posts）" % len(rows))
    # 按词条分组再聚类：混在一起聚会被「不同议题的同模板」干扰，而且真实链路
    # （claim_card）也是按 word 取样本的 —— 分组才是它面对的真实形态。
    by = {}
    for r in rows:
        by.setdefault(r["topic"], []).append(r)
    groups = [(k, v) for k, v in by.items() if len(v) >= 30]
    print("词条组 %d 个（每组 ≥30 帖），合计 %d 帖"
          % (len(groups), sum(len(v) for _, v in groups)))
    big = []
    for k, v in groups:
        for c in CL.cluster(v):
            if (c.get("n_posts") or 0) >= 5:
                c["_topic"] = k
                big.append(c)
    big.sort(key=lambda c: -(c.get("n_posts") or 0))
    print("说法簇 ≥5 帖：%d 个" % len(big))

    single_seed = multi_seed = 0
    num_clusters = 0
    conflict = 0
    for c in big[:300]:
        members = c.get("posts") or []
        seeds = {str(m.get("seed") or "") for m in members if isinstance(m, dict)}
        seeds.discard("")
        if len(seeds) <= 1:
            single_seed += 1
        else:
            multi_seed += 1
        nums = Counter()
        for m in members:
            if not isinstance(m, dict):
                continue
            for x in RE_NUM.findall(m.get("text") or ""):
                nums[x] += 1
        if nums:
            num_clusters += 1
        # 同一簇里出现「同一量纲、不同数值」= 数字打架
        dims = {}
        for k in nums:
            m = re.match(r"(\d+(?:\.\d+)?)\s*(.*)", k)
            if m:
                dims.setdefault(m.group(2), set()).add(m.group(1))
        if any(len(v) > 1 for v in dims.values()):
            conflict += 1

    n = len(big[:300])
    print("\n[H2] 簇内 seed（原帖）个数：单源 %d / 多源 %d（共 %d 个 ≥5 帖簇）"
          % (single_seed, multi_seed, n))
    print("     单源占比 %.0f%% —— 单源意味着「整个簇就是一条原帖的转发」"
          % (100.0 * single_seed / max(1, n)))
    print("[H1] 含数字的簇 %d / %d（%.0f%%）"
          % (num_clusters, n, 100.0 * num_clusters / max(1, n)))
    print("[H3] 簇内同量纲数字打架 %d / %d（%.0f%%）"
          % (conflict, max(1, n), 100.0 * conflict / max(1, n)))

    print("\n最大的 5 个簇：")
    for c in big[:5]:
        members = c.get("posts") or []
        seeds = {str(m.get("seed") or "") for m in members if isinstance(m, dict)}
        seeds.discard("")
        rep = (c.get("rep") or "")[:46].replace("\n", " ")
        print("  n=%-4d seed=%-3d uids=%-4s  %s"
              % (c.get("n_posts") or 0, len(seeds), c.get("n_uids") or "?",
                 rep))


if __name__ == "__main__":
    main()
