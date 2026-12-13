"""给 `hot_posts` 补 `when_ts`（发布时刻的 epoch）。

## 为什么需要（2026-12-13）

`scripts/hot_stream.py` 写 `hot_posts` 时只写了 `when` 字符串、没写 `when_ts`
（实测近段 62,629 行里 **30,203 行** `when_ts is None`），而下游一律读 `when_ts`：

- `src/attribution.py:93`（按发布时刻挑窗口）
- `src/claims.py:214-221`、`src/causal.py:943`、`src/coord.py:78`

这些地方拿到 None 就当 0，于是「按发布时刻分桶」的统计整片空着 —— 不是没有数据，
是数据在另一个字段里。判据（R7）：字段缺失与「真的是 0」必须分开。

## 用法

```bash
python -m scripts.backfill_when_ts --dry          # 看要补多少、抽样几个
python -m scripts.backfill_when_ts --write        # 真补（分批 bulk_write）
python -m scripts.backfill_when_ts --all --write  # 全库补，不只近段
```

认不出的 `when` 计数并在结尾打印（不许静默跳过，R2）。
"""

from __future__ import annotations

import argparse
import time

from src import times as T
from src.mongo_store import MongoStore, default_db, default_uri

COLL = "hot_posts"
BATCH = 2000


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="给 hot_posts 补 when_ts")
    ap.add_argument("--days", type=float, default=7.0, help="只补最近 N 天（默认 7）")
    ap.add_argument("--all", action="store_true", help="全库，不限时间")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--batch", type=int, default=BATCH)
    a = ap.parse_args(argv)

    st = MongoStore(default_uri(), default_db())
    coll = st.client["monitor"][COLL]
    q: dict = {"when_ts": None, "when": {"$nin": [None, ""]}}
    if not a.all:
        q["ts"] = {"$gte": time.time() - a.days * 86400}
    n = coll.count_documents(q)
    print("待补 when_ts 的行：%d（%s）" % (n, "全库" if a.all else "近 %.0f 天" % a.days))
    if not n:
        print("没有要补的。")
        return 0

    ops, bad, done, shown = [], 0, 0, 0
    for r in coll.find(q, {"when": 1}):
        t = T.ts_of(r.get("when"))
        if not t:
            bad += 1
            continue
        if shown < 3 and not a.write:
            print("  样例 %r -> %.0f" % (r.get("when"), t))
            shown += 1
        ops.append((r["_id"], t))
        if len(ops) >= a.batch:
            done += _flush(coll, ops, a.write)
            ops = []
    done += _flush(coll, ops, a.write)
    print("%s when_ts：%d 行%s" % ("已补" if a.write else "将补", done,
                                 "" if a.write else "（--write 才落库）"))
    if bad:
        print("⚠ 认不出的 when：%d 行（保持 None，不猜）" % bad)
    return 0


def _flush(coll, ops, write: bool) -> int:
    from pymongo import UpdateOne
    if not ops:
        return 0
    if not write:
        return len(ops)
    coll.bulk_write([UpdateOne({"_id": _id}, {"$set": {"when_ts": t}}) for _id, t in ops],
                    ordered=False)
    return len(ops)


if __name__ == "__main__":
    raise SystemExit(main())
