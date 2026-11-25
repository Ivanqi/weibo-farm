"""91 万转发边下的共转团伙 —— 从 13 组变 21,422 对。

## 背景

上一轮图库只有 504 条边（从 `repostTimeline` 一条帖一条帖抓的），
4634 组账号对里共同转发 ≥2 条的**只有 13 组**。当时结论是「算不出来，观测深度差两个数量级」。

`normal/` 里的 `retweeted_status` 解决了这件事：914,945 条本地转发边，
一条网络请求都不用发。共同转发 ≥2 条的账号对从 13 涨到 **21,422**。

## 跑什么

一 阈值分布（≥2 / 3 / 5 / 10 / 20 / 50 / 100 各多少对）
二 共同转发最多的 15 对（人工看一眼是什么关系）
三 按 `shared >= N` 建图 → 并查集 → 最大的 20 个团
四 每个团拿出 3 个成员的时间线，看是不是同一批号

## 用法

    python -m scripts.probe_coact_full
    python -m scripts.probe_coact_full --min-shared 50 --top 20
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.graphdb import GraphDB
import src.spampool as sp

OUT = ROOT / "data" / "spammersd" / "coact_full.json"

Q_PAIRS = """
MATCH (a:Account)-[:REPOSTED]->(p:Post)<-[:REPOSTED]-(b:Account)
WHERE a.uid < b.uid
WITH a.uid AS ua, b.uid AS ub, count(DISTINCT p.mid) AS shared
WHERE shared >= {k}
RETURN ua, ub, shared
"""

Q_COUNT = """
MATCH (a:Account)-[:REPOSTED]->(p:Post)<-[:REPOSTED]-(b:Account)
WHERE a.uid < b.uid
WITH a.uid AS ua, b.uid AS ub, count(DISTINCT p.mid) AS shared
WHERE shared >= {k}
RETURN count(*) AS n
"""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-shared", type=int, default=20)
    ap.add_argument("--top", type=int, default=20)
    ap.add_argument("--db", default="data/graph.kuzu")
    args = ap.parse_args()

    db = GraphDB(ROOT / args.db)
    print(f"图库 {db.stats()}\n")

    print("## 一 共同转发阈值分布")
    dist = {}
    for k in (2, 3, 5, 10, 20, 50, 100, 200):
        t = time.time()
        n = int(db.conn.execute(Q_COUNT.format(k=k)).get_as_df()["n"][0])
        dist[k] = n
        print(f"  >={k:<4} {n:>8,} 对   ({time.time() - t:.1f}s)")

    print(f"\n## 二 共同转发最多的 15 对（>={args.min_shared}）")
    t = time.time()
    rows = db.conn.execute(Q_PAIRS.format(k=args.min_shared) +
                           " ORDER BY shared DESC LIMIT 15").get_as_df()
    for _, r in rows.iterrows():
        print(f"  {r['ua']} ↔ {r['ub']}   {r['shared']:>5} 条")
    print(f"  ({time.time() - t:.1f}s)")

    print(f"\n## 三 建图（shared >= {args.min_shared}）")
    t = time.time()
    df = db.conn.execute(Q_PAIRS.format(k=args.min_shared)).get_as_df()
    print(f"  取到 {len(df):,} 条边  ({time.time() - t:.1f}s)")

    pairs = [sp.Pair(str(r["ua"]), str(r["ub"]), sp.CO, why=f"{int(r['shared'])}条")
             for _, r in df.iterrows()]
    groups = sp.union_groups(pairs)
    print(f"  并查集 → {len(groups):,} 个团，最大 {len(groups[0]) if groups else 0} 个号")

    import collections
    size_dist = collections.Counter(len(g) for g in groups)
    print("  团大小分布（前 10）：")
    for sz, c in sorted(size_dist.items(), reverse=True)[:10]:
        print(f"    {sz:>4} 个号 × {c} 个团")

    print(f"\n## 四 最大的 {args.top} 个团")
    out = []
    for i, g in enumerate(groups[:args.top], 1):
        sub = [p for p in pairs if p.a in set(g[:200]) and p.b in set(g[:200])]
        print(f"\n### 团 {i} · {len(g)} 个号 · 内部边 {len(sub):,}")
        print(f"    {', '.join(g[:14])}{' …' if len(g) > 14 else ''}")
        top = sorted(sub, key=lambda p: -int(p.why.rstrip("条") or 0))[:3]
        for p in top:
            print(f"      {p.a} ↔ {p.b}  {p.why}")
        out.append({"n": len(g), "members": g[:200],
                    "top_pairs": [{"a": p.a, "b": p.b, "why": p.why} for p in top]})

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"dist": dist, "min_shared": args.min_shared,
                               "n_pairs": len(pairs), "n_groups": len(groups),
                               "groups": out},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n→ {OUT}")
    db.close()


if __name__ == "__main__":
    main()
