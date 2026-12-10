"""事件族「是不是同一件事」的判别力探测（零请求，2026-12-10）。

问题：族键是「词条共有的子串」，但两个不相干的事件也会共用泛词
（`纪录`：唐钱婷破世界纪录 / 克莱单场14记三分 / 小鹏GX吉尼斯 / 石油消费创纪录）。
词形不能证明是同一件事，**同一批人在不同词条下说它**才能。

这个脚本量两件事：
1. 每个键覆盖哪些词条、各多少帖；
2. 这些词条之间的**作者重叠**（共享 uid 数、Jaccard、以及「共享作者的帖量占比」）。

用法：
    python -m scripts.probe_family_overlap 梁杰财 遇害 纪录 界纪录
"""

from __future__ import annotations

import sys
import time

from src.mongo_store import MongoStore, default_db, default_uri

COLL = "hot_posts"


def main() -> int:
    keys = sys.argv[1:] or ["梁杰财", "遇害", "纪录"]
    db = MongoStore(default_uri(), default_db()).client["monitor"]
    lo = time.time() - 7 * 86400
    for k in keys:
        words = [w["_id"] for w in db[COLL].aggregate([
            {"$match": {"ts": {"$gte": lo}, "word": {"$regex": k}}},
            {"$group": {"_id": "$word", "n": {"$sum": 1}}},
            {"$sort": {"n": -1}}, {"$limit": 8}])]
        if not words:
            print("%s：近 7 天没有词条" % k)
            continue
        uids = {}
        for w in words:
            uids[w] = {d["uid"] for d in db[COLL].find({"word": w, "ts": {"$gte": lo}},
                                                       {"uid": 1}) if d.get("uid")}
        print("== 键 %s == 覆盖 %d 个词条" % (k, len(words)))
        for w in words:
            print("   %-34s 号 %d" % (w[:34], len(uids[w])))
        if len(words) >= 2:
            print("   作者重叠（前 4 个词条两两）：")
            for i in range(min(4, len(words))):
                for j in range(i + 1, min(4, len(words))):
                    a, b = uids[words[i]], uids[words[j]]
                    inter = len(a & b)
                    jac = inter / max(1, len(a | b))
                    print("     %-18s × %-18s 共享 %-4d Jaccard %.3f"
                          % (words[i][:18], words[j][:18], inter, jac))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
