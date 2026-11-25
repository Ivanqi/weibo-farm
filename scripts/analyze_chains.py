"""在「转发链引用图」上跑图论三件套 —— 第一次有真网络的样本。

## 与之前三次的区别

| 图 | 边 | 双向对 | 结论 |
|---|---|---|---|
| 关注图（147,470） | follow | 19 (0.013%) | 互关几乎不存在 |
| `@` 图（982,872） | mention | 211 (0.2%) | 向心，不是网络 |
| 共转图（27,081） | repost 投影 | — | 9 团全粉丝团 |
| **转发链（225,202）** | **引用** | **6,027 (9.95%)** | **第一次出现真网络** |

`//@A: x //@B: y` 是用户亲手写的引用 —— A 看到了 B 的话并针对它发了内容。
两个人对线就会 `A→B` 且 `B→A`，所以双向对是「真的在对话」的硬指标。

## 三件套在什么上跑

1. **社区检测**：无向化（`A→B` 和 `B→A` 合并成一条带权边），Louvain
2. **异常边**：权重大 但 两端度数低 —— 两个从来不说话的人突然互引 800 次
3. **中心度**：PageRank（有向），外加 in/out 比 —— 「只被引不被引别人」是靶子，
   反过来是刷子

用法：

    python -m scripts.analyze_chains
    python -m scripts.analyze_chains --min-weight 2 --top 20
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import networkx as nx                        # noqa: E402

from src import community as cm              # noqa: E402

EDGES = ROOT / "data" / "chains" / "edges.jsonl"
NAMES = ROOT / "data" / "chains" / "names.json"


def load(path: Path) -> tuple[Counter, dict[str, str]]:
    """→ ({(a,b): 权重}, {uid: 昵称})"""
    pair: Counter = Counter()
    names: dict[str, str] = {}
    if not path.exists():
        return pair, names
    for line in path.open(encoding="utf-8"):
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        a, b = str(r.get("a") or ""), str(r.get("b") or "")
        if not (a.isdigit() and b.isdigit()) or a == b:
            continue
        pair[(a, b)] += 1
        if r.get("an"):
            names.setdefault(a, r["an"])
        if r.get("bn"):
            names.setdefault(b, r["bn"])
    return pair, names


def undirected(pair: Counter) -> nx.Graph:
    """`A→B` 与 `B→A` 合并成一条边，权重相加。

    **这是刻意的**：Louvain 找的是「互相说话的一群人」，方向不重要。
    但 `analyze_follow` 那边保留方向 —— 关注是有向的（我关注你 ≠ 你关注我）。
    """
    g = nx.Graph()
    for (a, b), w in pair.items():
        if g.has_edge(a, b):
            g[a][b]["weight"] += w
        else:
            g.add_edge(a, b, weight=w)
    return g


def pagerank(g: nx.DiGraph, alpha: float = 0.85, iters: int = 60,
             tol: float = 1e-8) -> dict[str, float]:
    """自写幂迭代 —— 本机没 scipy，`nx.pagerank` 调不了。

    悬挂点（出度 0）的权重按节点数均摊，否则总和会小于 1。
    """
    nodes = list(g.nodes())
    n = len(nodes)
    if not n:
        return {}
    pr = {u: 1.0 / n for u in nodes}
    outdeg = {u: max(g.out_degree(u), 0) for u in nodes}
    dangling = [u for u in nodes if outdeg[u] == 0]
    for _ in range(iters):
        new = {u: (1.0 - alpha) / n for u in nodes}
        dsum = sum(pr[u] for u in dangling)
        share = alpha * dsum / n
        for u in nodes:
            new[u] += share
        for u, v, _d in g.edges(data=True):
            if outdeg[u]:
                new[v] += alpha * pr[u] / outdeg[u]
        err = sum(abs(new[u] - pr[u]) for u in nodes)
        pr = new
        if err < tol:
            break
    return pr


def tail_edges(pair: Counter, max_deg: int = 3, min_w: int = 50,
               top: int = 20) -> list[dict]:
    """异常边：**权重很大，但两端都不爱说话**。

    `weight >= min_w` 且 `max(deg_a, deg_b) <= max_deg`。

    这与 `community.bridge_edges` 的判据不同 —— 那个找「不在三角形里」，
    在共转图上会把「A、B 只共转彼此」也挑出来。这里直接看权重：两个人各只
    引用过 1~3 个人，却互相引用 50 次以上，那不是社交，那是操作。
    """
    deg: Counter = Counter()
    for (a, b) in pair:
        deg[a] += 1
        deg[b] += 1
    rows: list[dict] = []
    for (a, b), w in pair.items():
        if w < min_w:
            continue
        if max(deg[a], deg[b]) > max_deg:
            continue
        rows.append({"a": a, "b": b, "w": w, "rev": pair.get((b, a), 0),
                     "deg_a": deg[a], "deg_b": deg[b]})
    rows.sort(key=lambda x: -x["w"])
    return rows[:top]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--edges", default="data/chains/edges.jsonl")
    ap.add_argument("--min-weight", type=int, default=1,
                    help="Louvain 之前先丢掉权重低于它的边（降噪）")
    ap.add_argument("--top", type=int, default=20)
    ap.add_argument("--out", default="data/chains/analysis.json")
    args = ap.parse_args(argv)

    pair, names = load(ROOT / args.edges)
    if not pair:
        print(f"没有边：{ROOT / args.edges}")
        return 1

    def nm(u: str) -> str:
        return names.get(u, "")[:14] or u

    nodes = {x for k in pair for x in k}
    bi = [(a, b) for (a, b) in pair if (b, a) in pair and a < b]
    print(f"边 {sum(pair.values()):,} · 唯一有向对 {len(pair):,} · 节点 {len(nodes):,}")
    print(f"双向对 {len(bi):,} = {len(bi)/max(len(pair),1):.2%}")

    # ── 1) 社区检测 ──────────────────────────────────────────────
    keep = Counter({k: v for k, v in pair.items() if v >= args.min_weight})
    g = undirected(keep)
    print(f"\n## 社区检测（min_weight={args.min_weight}）")
    print(f"图 {g.number_of_nodes():,} 节点 / {g.number_of_edges():,} 无向边")
    parts = cm.louvain(g)
    mod = cm.modularity(g, parts)
    print(f"Louvain {len(parts)} 个社区 · 模块度 {mod:.3f} · "
          f"传递性 {nx.transitivity(g):.3f}")
    comms = cm.communities(g)
    tight = [c for c in comms if c.tight]
    print(f"团伙形态 {len(tight)} 个\n")
    for c in sorted(tight, key=lambda x: -x.n)[:6]:
        members = ", ".join(nm(u) for u in list(c.members)[:8])
        print(f"  [{c.n:4} 号 · {c.edges:5} 边 · 密度 {c.density:.2f} · "
              f"三角中位 {c.tri_median} · 聚类 {c.clus_median:.2f}]")
        print(f"      {members}")

    # ── 2) 异常边 ────────────────────────────────────────────────
    print(f"\n## 异常边（权重 >= 50 且 两端度数 <= 3）")
    tails = tail_edges(pair, max_deg=3, min_w=50, top=args.top)
    if not tails:
        print("  （没有）")
    for t in tails[:12]:
        print(f"  {nm(t['a']):16} -> {nm(t['b']):16} {t['w']:5} 次 "
              f"（反向 {t['rev']}）· 度数 {t['deg_a']}/{t['deg_b']}")

    # ── 3) 中心度 ────────────────────────────────────────────────
    dg = nx.DiGraph()
    for (a, b), w in pair.items():
        dg.add_edge(a, b, weight=w)
    pr = pagerank(dg)
    print(f"\n## PageRank 前 10")
    for u, v in sorted(pr.items(), key=lambda x: -x[1])[:10]:
        print(f"  {v:.6f}  {u}  {nm(u)}  "
              f"(出 {dg.out_degree(u)} / 入 {dg.in_degree(u)})")

    ratio = []
    for u in dg.nodes():
        i, o = dg.in_degree(u), dg.out_degree(u)
        if i + o >= 20:
            ratio.append((o / max(i, 1), u, i, o))
    ratio.sort()
    print(f"\n## 只被引不被引别人（out/in 最低，总度数 >= 20）")
    for r, u, i, o in ratio[:6]:
        print(f"  {nm(u):16} 入 {i:4} / 出 {o:4} = {r:.3f}")
    print(f"\n## 只引别人不被引（out/in 最高）")
    for r, u, i, o in ratio[-6:][::-1]:
        print(f"  {nm(u):16} 入 {i:4} / 出 {o:4} = {r:3.1f}")

    out = ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({
        "n_edges": sum(pair.values()), "n_pairs": len(pair),
        "n_nodes": len(nodes), "n_mutual": len(bi),
        "modularity": round(mod, 4), "n_communities": len(parts),
        "communities": [{"n": c.n, "edges": c.edges,
                         "density": round(c.density, 3),
                         "tri_median": c.tri_median,
                         "members": list(c.members)[:40],
                         "names": [nm(u) for u in list(c.members)[:40]]}
                        for c in sorted(tight, key=lambda x: -x.n)[:20]],
        "tail_edges": tails,
        "pagerank_top": [{"uid": u, "pr": round(v, 6), "name": nm(u)}
                         for u, v in sorted(pr.items(), key=lambda x: -x[1])[:30]],
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n→ {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
