"""图论三件套的实测：社区检测 / 中心度 / 异常边，在这份数据上到底能不能用。

## 为什么要做这个

前几章反复撞同一堵墙：**共转图上抓到的团全是粉圈**。当时的结论是
「粉丝团与买量团伙在共转图上同构，甚至更紧密」，依据是并查集把 243 个号
连成一个团（165 条边、密度 1.36）。

但并查集给的是**连通分量**，不是**社区**。连通分量的定义是「能走到一起就算一伙」，
而社区检测（模块度优化）问的是「内部连接是否显著多于随机」——
这两件事在图上完全不同，结论也可能不同。

所以这一轮补的是：

1. **Louvain 社区检测**（`nx.community.louvain_communities`）——
   对比并查集的连通分量，看模块度优化会切成什么样
2. **PageRank**（中心度分析）—— 找「母账号」：谁被最多重要账号转发
3. **三角形计数**（异常边的一种近似）—— 若 A↔B 是边，他们的共同邻居有多少

## 三个量怎么读

- **模块度 Q**：> 0.3 算有社区结构，> 0.5 算强。若 Q 很低，说明这张图
  压根没有可分的社区 —— 那问题不在算法，在数据。
- **最大社区 / 节点数**：并查集在 `shared>=2` 上给的多大？
- **社区内作者集中度**：一个社区共同转发的前 3 个作者占总量的多少。
  粉圈社区应该 > 0.7（围着一个人转），矩阵号社区应该 < 0.3 且作者数很多。

用法：
    python -m scripts.probe_louvain
    python -m scripts.probe_louvain --min-shared 5
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.graphdb import GraphDB  # noqa: E402

Q_PAIRS = """
MATCH (a:Account)-[:REPOSTED]->(p:Post)<-[:REPOSTED]-(b:Account)
WHERE a.uid < b.uid
WITH a.uid AS ua, b.uid AS ub, count(DISTINCT p.mid) AS shared
WHERE shared >= $ms
RETURN ua, ub, shared
"""

Q_AUTHORS = """
MATCH (a:Account)-[:REPOSTED]->(p:Post)
WHERE a.uid IN $uids
RETURN a.uid, p.author_uid, count(*) AS n
"""


def load_edges(db: GraphDB, min_shared: int) -> list[tuple[str, str, int]]:
    rows = db.q(Q_PAIRS, {"ms": min_shared})
    return [(str(r[0]), str(r[1]), int(r[2])) for r in rows]


def pagerank_np(g, alpha: float = 0.85, iters: int = 200, tol: float = 1e-10) -> dict:
    """自写幂迭代。`nx.pagerank` 走 scipy，本机没装 scipy；n 只有 935，纯 numpy 一秒内收敛。"""
    import numpy as np

    nodes = list(g.nodes())
    idx = {n: i for i, n in enumerate(nodes)}
    n = len(nodes)
    a = np.zeros((n, n), dtype=float)
    for u, v, d in g.edges(data=True):
        w = float(d.get("weight", 1.0))
        i, j = idx[u], idx[v]
        a[i, j] = w
        a[j, i] = w
    deg = a.sum(axis=1)
    deg[deg == 0] = 1.0
    m = (a / deg[:, None]).T
    x = np.full(n, 1.0 / n)
    for _ in range(iters):
        nx_ = alpha * (m @ x) + (1.0 - alpha) / n
        if np.abs(nx_ - x).sum() < tol:
            x = nx_
            break
        x = nx_
    return {nodes[i]: float(x[i]) for i in range(n)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/graph.kuzu")
    ap.add_argument("--min-shared", type=int, default=2)
    ap.add_argument("--top", type=int, default=12)
    args = ap.parse_args()

    import networkx as nx

    db = GraphDB(ROOT / args.db, read_only=True)
    edges = load_edges(db, args.min_shared)
    print(f"共转边（shared>={args.min_shared}）：{len(edges):,} 条")
    if not edges:
        return

    g = nx.Graph()
    for ua, ub, w in edges:
        # 权重用 log 压缩 —— 4362 次共转不该是 2 次的 2181 倍
        g.add_edge(ua, ub, weight=1.0 + (w ** 0.5) / 10.0)
    print(f"节点 {g.number_of_nodes():,} · 边 {g.number_of_edges():,} · "
          f"密度 {nx.density(g):.5f}")

    # --- 1) 连通分量（并查集给的就是这个） ---
    comps = sorted(nx.connected_components(g), key=len, reverse=True)
    print(f"\n[连通分量] {len(comps)} 个 · 最大 {len(comps[0]):,} 个节点"
          f"（占 {len(comps[0]) / g.number_of_nodes() * 100:.1f}%）")

    # --- 2) Louvain 社区检测 ---
    parts = nx.community.louvain_communities(g, weight="weight", seed=7)
    parts = sorted(parts, key=len, reverse=True)
    q = nx.community.modularity(g, parts, weight="weight")
    print(f"[Louvain]   {len(parts)} 个社区 · 最大 {len(parts[0]):,} 个"
          f" · 模块度 Q = {q:.4f}")
    sizes = [len(p) for p in parts]
    print(f"            社区大小：>100 的 {sum(1 for s in sizes if s > 100)} 个 · "
          f">10 的 {sum(1 for s in sizes if s > 10)} 个 · "
          f"=2 的 {sum(1 for s in sizes if s == 2)} 个")

    # --- 3) PageRank（母账号） ---
    pr = pagerank_np(g, alpha=0.85)
    top = sorted(pr.items(), key=lambda x: -x[1])[: args.top]
    print(f"\n[PageRank] 前 {args.top}：")
    names = {}
    try:
        for row in db.q(
                "MATCH (a:Account) WHERE a.uid IN $u RETURN a.uid, a.name",
                {"u": [u for u, _ in top]}):
            names[str(row[0])] = str(row[1] or "")
    except Exception:  # noqa: BLE001
        pass
    for uid, v in top:
        deg = g.degree(uid)
        print(f"    {uid}  PR={v:.5f}  度={deg:>4}  名字={names.get(uid, '?')}")

    # --- 4) 每个大社区的作者集中度 ---
    #
    # 判读标准：前 3 个作者占比 > 70% = 围着一个人转（粉圈）；
    # < 30% 且作者数远超号数 = 多源搬运（什么热转什么）。
    print(f"\n[社区作者集中度]")
    print(f"    {'社区':<6} {'号数':>5} {'作者数':>7} {'总转发':>8} {'前3占比':>7}  "
          f"{'形态':<10} 前3作者")
    comm_stats = []
    for ci, part in enumerate(parts[:6]):
        if len(part) < 3:
            continue
        rows = db.q(Q_AUTHORS, {"uids": list(part)})
        per: Counter = Counter()
        for r in rows:
            per[str(r[1])] += int(r[2])
        tot = sum(per.values()) or 1
        top3 = sum(n for _, n in per.most_common(3)) / tot
        shape = ("粉圈" if top3 > 0.70 else
                 "多源搬运" if top3 < 0.30 else "混合")
        heads = ", ".join(f"{a}:{n}" for a, n in per.most_common(3))
        print(f"    #{ci:<5} {len(part):>5} {len(per):>7} {tot:>8,} "
              f"{top3 * 100:>6.1f}%  {shape:<10} {heads[:60]}")
        comm_stats.append({"n": len(part), "authors": len(per), "total": tot,
                           "top3": round(top3, 3), "shape": shape})
    big = parts[0]
    top3 = comm_stats[0]["top3"] if comm_stats else 0.0
    per_author = Counter()  # 给 json 兜底

    # --- 5) 三角形：每个节点落在几个三角形里 ---
    tri = nx.triangles(g)
    n_tri = sum(tri.values()) // 3
    print(f"\n[三角形] 总数 {n_tri:,} · "
          f"有三角形的节点 {sum(1 for v in tri.values() if v)} 个")
    top_tri = sorted(tri.items(), key=lambda x: -x[1])[:5]
    for uid, v in top_tri:
        print(f"    {uid}: {v} 个三角形（度 {g.degree(uid)}）")

    out = ROOT / "data" / "spammersd" / "louvain.json"
    out.write_text(json.dumps({
        "min_shared": args.min_shared,
        "n_edges": len(edges),
        "n_nodes": g.number_of_nodes(),
        "n_components": len(comps),
        "largest_component": len(comps[0]),
        "n_communities": len(parts),
        "largest_community": len(parts[0]),
        "modularity": round(q, 4),
        "top3_author_share": round(top3, 3),
        "communities": comm_stats,
        "n_triangles": n_tri,
        "top_pagerank": [{"uid": u, "pr": round(v, 6), "deg": g.degree(u)}
                         for u, v in top],
    }, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    print(f"\n→ {out}")


if __name__ == "__main__":
    main()
