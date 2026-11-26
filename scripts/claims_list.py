#!/usr/bin/env python
"""列说法（claim）：把一段时间的热搜帖并成「说法」，看哪些说法在多个账号上跑。

这是 step 1 的入口：**说法是主键**，不是词条、也不是单帖。

```bash
bash mongo.sh claims --days 1 --min-uids 5 --top 15
bash mongo.sh claims --days 3 --word 神舟 --tsv out.tsv
```
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _w(s: str, width: int) -> str:
    """按东亚宽度补空格（中文 2 列）。"""
    n = sum(2 if ord(c) > 0x2E80 else 1 for c in s)
    return s + " " * max(0, width - n)


def main() -> int:
    ap = argparse.ArgumentParser(description="列说法簇")
    ap.add_argument("--days", type=float, default=1.0)
    ap.add_argument("--word", help="只看某个热搜词")
    ap.add_argument("--min-uids", type=int, default=5)
    ap.add_argument("--top", type=int, default=15)
    ap.add_argument("--tsv", help="导出 TSV")
    a = ap.parse_args()

    from src.mongo_store import MongoStore, default_uri, parse_when
    from src import claims as CL
    db = MongoStore(default_uri(), "monitor").client["monitor"]
    q: dict = {"ts": {"$gte": time.time() - a.days * 86400}}
    if a.word:
        q["word"] = a.word
    posts, seen = [], set()
    for r in db["hot_posts"].find(q, {"uid": 1, "name": 1, "word": 1, "ts": 1, "text": 1,
                                     "mid": 1, "likes": 1, "reposts": 1, "when": 1,
                                     "_id": 0}):
        k = (str(r.get("uid")), str(r.get("text"))[:60])
        if k in seen:
            continue
        seen.add(k)
        try:
            dt = parse_when(str(r.get("when") or ""))
            r["t_pub"] = dt.timestamp() if dt else (r.get("ts") or 0.0)
        except Exception:                                   # noqa: BLE001
            r["t_pub"] = r.get("ts") or 0.0
        posts.append(r)
    cl = [c for c in CL.cluster(posts, key_time="t_pub") if c["n_uids"] >= a.min_uids]
    print("hot_posts 近 %g 天 · %d 行 → %d 个说法（≥%d 个账号）\n"
          % (a.days, len(posts), len(cl), a.min_uids))
    print(_w("#", 4) + _w("cid", 14) + _w("帖", 4) + _w("号", 4) + _w("变体", 5)
          + _w("首次", 12) + "说法")
    for i, c in enumerate(cl[:a.top], 1):
        print(_w(str(i), 4) + _w(c["cid"], 14) + _w(str(c["n_posts"]), 4)
              + _w(str(c["n_uids"]), 4) + _w(str(c["variants"]), 5)
              + _w(time.strftime("%m-%d %H:%M", time.gmtime(c["first"] + 8 * 3600)), 12)
              + c["rep"][:44])
    if a.tsv:
        with open(a.tsv, "w", encoding="utf-8", newline="\n") as f:
            f.write("cid\tposts\tuids\tvariants\tfirst\twords\ttext\n")
            for c in cl:
                f.write("%s\t%d\t%d\t%d\t%s\t%s\t%s\n"
                        % (c["cid"], c["n_posts"], c["n_uids"], c["variants"],
                           time.strftime("%Y-%m-%d %H:%M", time.gmtime(c["first"] + 8 * 3600)),
                           ",".join(c["words"]), c["rep"][:200]))
        print("\n→ %s（%d 条）" % (a.tsv, len(cl)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
