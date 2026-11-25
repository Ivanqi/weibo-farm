"""关注关系图：有向中心度 + 互关对 + 与转发图的三源交叉。

## 输入

`data/follow/edges.jsonl`（`scripts/fetch_follow.py` 抓的），一行
`{"h": 宿主, "f": 被关注, "n": 昵称, "fo": 粉丝数, "v": 认证, "fw": 对方是否关注宿主}`。

**方向**：`h -> f` 表示 h 关注了 f。`fw=true` 表示 f 也关注 h（在这一条边上就知道）。

## 四个产出

1. **in-degree / out-degree 前 N** —— 谁被这批号集体关注（= 他们共同的信息源）
2. **PageRank** —— 不只是被关注次数，还看关注者本身的地位
3. **互关对** —— 双向边。真实社交的互关是「互相认识」，
   买来的号互关是「同时关注同一批人但从互不回关」
4. **三源交叉** —— 关注边 ∩ 共转边 ∩ 同批注册。
   这是这一章唯一可能产出新判据的地方：
   **互相 + 一起转发 + 同一天注册**，三个都对上才算团伙。

## 用法

    python -m scripts.analyze_follow --top 20
    python -m scripts.analyze_follow --top 20 --db data/graph.kuzu
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import networkx as nx                            # noqa: E402

from src import community as C                   # noqa: E402

EDGES = Path("data/follow/edges.jsonl")
OUT = Path("data/follow/analysis.json")


def load_edges(path: Path) -> tuple[list[dict], dict[str, str]]:
    rows: list[dict] = []
    names: dict[str, str] = {}
    if not path.exists():
        return rows, names
    for line in path.open(encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not r.get("h") or not r.get("f"):
            continue
        rows.append(r)
        if r.get("n"):
            names.setdefault(str(r["f"]), str(r["n"]))
    return rows, names


def build(rows: list[dict]) -> nx.DiGraph:
    g = nx.DiGraph()
    seen: set[tuple[str, str]] = set()
    for r in rows:
        h, f = str(r["h"]), str(r["f"])
        if h == f or (h, f) in seen:
            continue
        seen.add((h, f))
        g.add_edge(h, f)
    return g


def mutual_pairs(g: nx.DiGraph) -> list[tuple[str, str]]:
    out = []
    for u, v in g.edges():
        if u < v and g.has_edge(v, u):
            out.append((u, v))
    return out


def pagerank(g: nx.DiGraph, alpha: float = 0.85, iters: int = 60,
             tol: float = 1e-8) -> dict[str, float]:
    """幂迭代 PageRank。自己写是因为 `nx.pagerank` 要 scipy，本机没装。

    有悬挂点（出度 0）时把权重均摊给所有节点，跟标准定义一致。
    """
    nodes = list(g.nodes())
    n = len(nodes)
    if n == 0:
        return {}
    x = {u: 1.0 / n for u in nodes}
    outs = {u: g.out_degree(u) for u in nodes}
    for _ in range(iters):
        y = {u: (1.0 - alpha) / n for u in nodes}
        dangling = sum(x[u] for u in nodes if outs[u] == 0)
        for u in nodes:
            if outs[u] == 0:
                continue
            share = alpha * x[u] / outs[u]
            for v in g.successors(u):
                y[v] += share
        if dangling:
            add = alpha * dangling / n
            for u in nodes:
                y[u] += add
        diff = sum(abs(y[u] - x[u]) for u in nodes)
        x = y
        if diff < tol:
            break
    return x


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--edges", default=str(EDGES))
    ap.add_argument("--db", default="", help="图库路径，给了就做共转/注册交叉")
    ap.add_argument("--top", type=int, default=20)
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()

    t0 = time.time()
    rows, names = load_edges(Path(args.edges))
    print(f"边 {len(rows):,} 条 · 有名字 {len(names):,} · {time.time()-t0:.1f}s")
    if not rows:
        print("（还没有边，先跑 scripts/fetch_follow.py）")
        return

    g = build(rows)
    print(f"图 {g.number_of_nodes():,} 节点 / {g.number_of_edges():,} 有向边")

    hosts = {str(r["h"]) for r in rows}
    print(f"宿主 {len(hosts):,} 个 · 平均每人关注 {g.number_of_edges()/max(len(hosts),1):.1f} 个")

    # ── 度数
    indeg = dict(g.in_degree())
    outdeg = dict(g.out_degree())
    print("\n## 被这批号集体关注最多（in-degree）")
    for u, d in sorted(indeg.items(), key=lambda kv: -kv[1])[:args.top]:
        print(f"  {d:>5}  {u}  {names.get(u,'')[:16]}")

    print("\n## 关注别人最多（out-degree）")
    for u, d in sorted(outdeg.items(), key=lambda kv: -kv[1])[:args.top]:
        print(f"  {d:>5}  {u}  {names.get(u,'')[:16]}")

    # ── PageRank（自己写幂迭代：本机没装 scipy，`nx.pagerank` 依赖它）
    t0 = time.time()
    pr = pagerank(g)
    if pr:
        print(f"\n## PageRank（{time.time()-t0:.1f}s）")
        for u, s in sorted(pr.items(), key=lambda kv: -kv[1])[:args.top]:
            print(f"  {s:.5f}  {u}  {names.get(u,'')[:16]}")

    # ── 互关
    mut = mutual_pairs(g)
    print(f"\n## 互关对 {len(mut):,} 个（单双向比 {len(mut)/max(g.number_of_edges(),1):.1%}）")
    for u, v in mut[:args.top]:
        print(f"  {u} {names.get(u,'')[:12]:12} ↔ {v} {names.get(v,'')[:12]}")

    # ── 三源交叉
    cross = {}
    if args.db:
        from src import graphdb as G
        db = G.GraphDB(args.db, read_only=True)
        try:
            t0 = time.time()
            rows_co = db.q(
                "MATCH (a:Account)-[:REPOSTED]->(p:Post)<-[:REPOSTED]-(b:Account) "
                "WHERE a.uid < b.uid WITH a.uid AS ua, b.uid AS ub, count(p) AS n "
                "WHERE n >= $ms RETURN ua, ub, n", {"ms": 2})
            co = {(str(a), str(b)) for a, b, _n in rows_co if a and b}
            print(f"\n## 交叉（{time.time()-t0:.1f}s）")
            print(f"  关注边 {g.number_of_edges():,} · 共转边 {len(co):,}")

            # 关注边（无向化）∩ 共转边
            und = {(u, v) if u < v else (v, u) for u, v in g.edges()}
            und |= {(v, u) if u < v else (u, v) for u, v in g.edges()}
            both = und & co
            print(f"  既互相关注/关注 又 共转 ≥2 帖：**{len(both):,} 对**")
            for a, b in list(both)[:args.top]:
                print(f"    {a} {names.get(a,'')[:12]:12} ↔ {b} {names.get(b,'')[:12]}")

            # 三源：加上同批注册
            try:
                from src import graphpool as GP
                bd = GP.birth_days(db, [x for p in list(both)[:200] for x in p])
            except Exception:                         # noqa: BLE001
                bd = {}
            day = Counter(bd.values())
            top_day, top_n = (day.most_common(1)[0] if day else ("", 0))
            print(f"  这 {len(both)} 对涉及 {len(bd)} 个号有注册时间，"
                  f"最多单日 {top_day} 有 {top_n} 个")
            cross = {"n_both": len(both), "n_birth": len(bd),
                     "top_day": top_day, "top_day_n": top_n,
                     "pairs": [[a, b] for a, b in list(both)[:500]]}
        finally:
            db.close()

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "n_edges": len(rows),
        "nodes": g.number_of_nodes(),
        "hosts": len(hosts),
        "n_mutual": len(mut),
        "indegree": sorted(((u, d) for u, d in indeg.items()), key=lambda x: -x[1])[:100],
        "pagerank": sorted(((u, round(s, 6)) for u, s in pr.items()),
                           key=lambda x: -x[1])[:100],
        "mutual": [list(p) for p in mut[:500]],
        "cross": cross,
    }
    Path(args.out).write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                              encoding="utf-8")
    print(f"\n→ {args.out}")


if __name__ == "__main__":
    main()
