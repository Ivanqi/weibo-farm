"""社区发现：对**图库里的**转发共现图跑 Louvain。

（`scripts/probe_community.py` 是老版本 —— 它现抓转发链再投影，每帖只能看到 0.02%
的参与者。这里用的是 `data/graph.kuzu` 里已有的 915,030 条 `REPOSTED` 边，
不需要任何网络请求。）

## 跑的是什么图

    MATCH (a:Account)-[:REPOSTED]->(p:Post)<-[:REPOSTED]-(b:Account)
    WHERE a.uid < b.uid
    WITH a.uid AS ua, b.uid AS ub, count(p) AS shared
    WHERE shared >= $min_shared
    RETURN ua, ub, shared

节点 = 一起转发过同一条帖的账号，边权 = 共同转发的帖数。
`min_shared=1` 会让几万个号连成一张网（任何两个号都可能转发过同一条热搜），
所以默认 **2**。

## 三个产出

1. **社区列表**：Louvain 分出来的团伙 + 内部密度 / 三角形中位 / 聚类中位
2. **每个团伙的注册时间**（`graphpool.batch_note`）—— 唯一活着的判据，
   用它把「粉丝团」和「批量买的号」分开
3. 模块度 / 传递性 / 平均聚类 —— 整张图离「随机图」有多远

## 用法

    python -m scripts.analyze_community --min-shared 2 --top 20
    python -m scripts.analyze_community --min-shared 5 --top 10 --no-birth
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import community as C                     # noqa: E402
from src import graphdb as G                       # noqa: E402
from src import graphpool as GP                    # noqa: E402

OUT = Path("data/spammersd/community.json")

Q_PAIRS = """
MATCH (a:Account)-[:REPOSTED]->(p:Post)<-[:REPOSTED]-(b:Account)
WHERE a.uid < b.uid
WITH a.uid AS ua, b.uid AS ub, count(p) AS shared
WHERE shared >= $ms
RETURN ua, ub, shared
"""

Q_NAMES = """
MATCH (a:Account) WHERE a.name <> ""
RETURN a.uid, a.name
"""


def load_pairs(db, min_shared: int) -> list[tuple[str, str, int]]:
    rows = db.q(Q_PAIRS, {"ms": min_shared})
    return [(str(a), str(b), int(w)) for a, b, w in rows if a and b]


def names_of(db) -> dict[str, str]:
    try:
        return {str(u): str(n) for u, n in db.q(Q_NAMES) if u and n}
    except Exception:                                # noqa: BLE001
        return {}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/graph.kuzu")
    ap.add_argument("--min-shared", type=int, default=2)
    ap.add_argument("--top", type=int, default=20)
    ap.add_argument("--no-birth", action="store_true", help="不查注册时间（快）")
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()

    db = G.GraphDB(args.db, read_only=True)
    try:
        t0 = time.time()
        pairs = load_pairs(db, args.min_shared)
        print(f"边 {len(pairs):,} 条（min_shared={args.min_shared}）· {time.time()-t0:.1f}s")
        names = names_of(db)
        print(f"有名字的账号 {len(names):,} 个")

        t0 = time.time()
        g = C.graph_of(pairs)
        print(f"图 {g.number_of_nodes():,} 节点 / {g.number_of_edges():,} 边 · "
              f"{time.time()-t0:.1f}s")

        t0 = time.time()
        comms = C.communities(g)
        print(f"Louvain {len(comms):,} 个社区 · {time.time()-t0:.1f}s")
        for c in comms:
            c.names = {u: names.get(u, "") for u in c.members}

        print()
        print(C.report(comms, g, limit=args.top))

        tight = [c for c in comms if c.tight]
        print(f"=== 团伙形态 {len(tight)} 个 ===")
        for c in tight[:args.top]:
            line = (f"  [{c.n:>3} 号 · 密度 {c.density:.2f} · "
                    f"三角中位 {c.tri_median:.0f} · 聚类中位 {c.clus_median:.2f}]")
            if not args.no_birth:
                try:
                    note = GP.batch_note(db, list(c.members))
                except Exception as e:               # noqa: BLE001
                    note = f"（注册时间查询失败 {type(e).__name__}）"
                line += f"\n      {note or '注册时间分散'}"
            print(line)
            print(f"      {c.detail(top=10)}")

        # ── 异常边：不在任何三角形里的「触须」
        t0 = time.time()
        bridges = C.bridge_edges(g, min_weight=1.0)
        print(f"\n=== 异常边（不在三角形里 且 一端度数 ≤{C.BRIDGE_MAX_DEG}）"
              f" {len(bridges):,} 条 · {time.time()-t0:.1f}s ===")
        for u, v, w, du, dv in bridges[:args.top]:
            a, b, da = (u, v, du) if du <= dv else (v, u, dv)
            print(f"  {a} {names.get(a,'')[:10]:10} 只和 {b} {names.get(b,'')[:10]:10} "
                  f"共转 {w:.0f} 条（度数 {da}/{max(du,dv)}）")

        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "min_shared": args.min_shared,
            "nodes": g.number_of_nodes(),
            "edges": g.number_of_edges(),
            "n_comm": len(comms),
            "n_tight": len(tight),
            "modularity": round(C.modularity(g, [set(c.members) for c in comms]), 4),
            "transitivity": round(C.transitivity(g), 5),
            "communities": [
                {"n": c.n, "edges": c.edges, "density": round(c.density, 4),
                 "tri_median": c.tri_median, "clus_median": round(c.clus_median, 4),
                 "tight": c.tight,
                 "members": [{"uid": u, "name": c.names.get(u, "")} for u in c.members]}
                for c in comms[:200]
            ],
        }
        Path(args.out).write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                                  encoding="utf-8")
        print(f"\n→ {args.out}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
