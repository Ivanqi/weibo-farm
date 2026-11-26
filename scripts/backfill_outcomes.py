"""回填卡片结果：出卡 24 小时后，这条帖到底怎么样了。

```bash
"$PY" -u -m scripts.backfill_outcomes --min-age-h 24 --limit 20 --write
"$PY" -u -m scripts.backfill_outcomes --report           # 各类卡的兑现率
"$PY" -u -m scripts.backfill_outcomes --report --kind claim
```

## 它回答的问题

「我们判为『低粉号为主扩散』的那些卡，后来真的涨起来了吗？我们判『通稿分发』的，
后来是不是确实没人转？」

有了这条，卡上的定性才有**兑现率**；没有它，判据永远只能靠感觉调。
"""
from __future__ import annotations

import argparse
import time


def _client():
    from src.config import load
    from scripts import hot_probe as HP
    cli = HP._client(load())
    gj = getattr(getattr(cli, "s", None), "get_json", None) or cli.get_json
    return cli, gj


def main() -> int:
    ap = argparse.ArgumentParser(description="卡片结果回填（24h 兑现率）")
    ap.add_argument("--min-age-h", type=float, default=24.0, help="出卡多久后回填")
    ap.add_argument("--hours", type=float, default=24.0, help="这个回填窗口的名字（24/72）")
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--report", action="store_true", help="只打兑现率报表")
    ap.add_argument("--kind", help="报表只看某一类卡")
    ap.add_argument("--days", type=float, default=30.0)
    a = ap.parse_args()

    from src.mongo_store import MongoStore, default_uri
    from src import outcomes as OC
    db = MongoStore(default_uri(), "monitor").client["monitor"]

    if a.report:
        kinds = [a.kind] if a.kind else ["claim", "buzz", "matrix", "subject",
                                         "heat", "reuse", "comments", "dup"]
        print("%-9s %6s %8s %8s %10s" % ("类别", "回填数", "上热榜", "涨了", "转中位增量"))
        for k in kinds:
            st = OC.stats_for(db, k, hours=a.hours, days=a.days)
            if not st:
                continue
            print("%-9s %6d %7d%% %7d%% %10d" % (
                k, st["n"], round(100 * st["hot"] / max(1, st["n"])),
                round(100 * st["grew"] / max(1, st["n"])), st["d_median"]))
        n = db[OC.COLL].count_documents({})
        print("\ncard_outcomes 累计 %d 行（窗口 %gh，近 %g 天）" % (n, a.hours, a.days))
        return 0

    q = OC.pending(db, min_age_h=a.min_age_h, limit=a.limit, hours=a.hours)
    print("待回填 %d 张卡（出卡 ≥%gh）" % (len(q), a.min_age_h))
    if not q:
        return 0
    cli, gj = _client()
    ok = 0
    for c in q:
        doc = OC.measure(db, gj, c, hours=a.hours)
        if not doc:
            print("  %-40s 抓不到现值（可能已删/受限），跳过" % (c.get("subject") or c["_id"])[:40])
            continue
        ok += 1
        print("  %-30s 转 %+d · 评 %+d · 赞 %+d · 热榜 %s"
              % ((c.get("subject") or c["_id"])[:30], doc["reposts"]["d"],
                 doc["comments"]["d"], doc["likes"]["d"],
                 "是" if doc["hot_hit"] else "否"))
        if a.write:
            OC.save(db, doc)
        time.sleep(0.6)
    print("完成 %d 张（--write %s）" % (ok, "已落库" if a.write else "未落库"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
