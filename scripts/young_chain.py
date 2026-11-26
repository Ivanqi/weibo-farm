"""趁一条帖还小，把它的转发链**完整**抓下来。

## 为什么要单独一个脚本

`repostTimeline` 的翻页是**有上限**的：6.9 万转的帖，接口只给最近几十条，
覆盖 0.0%，所以「谁先转的」永远答不出。但转发数还小的时候（几十到几百），
翻十几页就是**全量**——那时抓到的边，首发时序是真「首发」。

所以策略不是「抓最大的」，而是「抓最嫩的」：
发布 ≤12 小时、转发 20~400 的帖，一次翻完，落库到 `monitor.diffusion_edges`。
等它涨起来以后，别人再来问「谁推的」，边已经在库里了。

## 用法

    bash mongo.sh young                 # 看候选，不抓
    bash mongo.sh young --write 3       # 抓前 3 条并落库
    bash mongo.sh young --max-age-h 24 --min-reposts 10 --write 5

## 口径（写进卡片）

- `complete=True` 才算「全量边」，此时卡片才敢说「首发」而不是「可及最早」；
- 抓完顺手跑 `origin_from_stats()`，给出「按 post_stats 反推的起量时刻」——
  它是**独立于转发边**的第二条证据线：链可能抓不全，但增量曲线一直在记。
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import diffusion as DF          # noqa: E402
from src.mongo_store import MongoStore   # noqa: E402


def _client():
    from src.config import load
    from scripts import hot_probe as HP
    cli = HP._client(load())
    return cli, (getattr(getattr(cli, "s", None), "get_json", None) or cli.get_json)


def _fmt(t: float) -> str:
    return time.strftime("%m-%d %H:%M", time.localtime(t)) if t else "?"


def main() -> int:
    ap = argparse.ArgumentParser(description="抓年轻的转发链（趁它还能一次翻完）")
    ap.add_argument("--max-age-h", type=float, default=12.0)
    ap.add_argument("--min-reposts", type=int, default=20)
    ap.add_argument("--max-reposts", type=int, default=400)
    ap.add_argument("--pages", type=int, default=25, help="每帖最多翻几页（20 条/页）")
    ap.add_argument("--limit", type=int, default=3)
    ap.add_argument("--write", type=int, default=0, help="抓前 N 条并落库（0=只看候选）")
    a = ap.parse_args()

    db = MongoStore()
    cands = DF.young_seeds(db, max_age_h=a.max_age_h, min_reposts=a.min_reposts,
                           max_reposts=a.max_reposts, limit=max(a.limit, a.write))
    print("候选 %d 条（≤%gh · 转 %d~%d · 未抓过链）"
          % (len(cands), a.max_age_h, a.min_reposts, a.max_reposts))
    for d in cands:
        o = DF.origin_from_stats(db, d["mid"])
        print("  %s 龄 %5.2fh 转 %4d 采点 %2d 起量 %s | %s"
              % (d["mid"], d["age_h"], int(d.get("reposts") or 0), o.get("n") or 0,
                 _fmt((o.get("burst") or {}).get("at") or 0)
                 if o.get("burst") else "—",
                 (d.get("text") or "").replace("\n", " ")[:30]))

    if not a.write:
        print("\n（只看候选；加 --write N 抓取并落库）")
        return 0

    cli, gj = _client()
    done = 0
    for d in cands[:a.write]:
        t0 = time.perf_counter()
        c = DF.fetch_chain(gj, d["mid"], max_pages=a.pages)
        n = DF.save(db, d["mid"], c, claim=d.get("word") or "")
        done += n
        print("  链 %s：%d 条边 / %d 页 · 总 %s · 最深可翻 %s · 完整 %s · 落库 %d · %.0fs"
              % (d["mid"], len(c["edges"]), c["pages"], c.get("total"),
                 c.get("reachable"), c["complete"], n, time.perf_counter() - t0))
    print("完成：共落库 %d 条边" % done)
    return 0


if __name__ == "__main__":
    sys.exit(main())
