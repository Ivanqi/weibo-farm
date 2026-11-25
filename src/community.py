"""图论三件套：社区发现（Louvain）、三角形/聚类系数、社区画像。

## 为什么单独一个模块

`src/spampool.py` 判的是**两个人**像不像一伙（同图 / 同批 / 共转），
`src/triad.py` 判的是**三个人**同时 @ 同一个 C 并共用措辞，
`src/cohort.py` 判的是**一批人**在同一话题窗口内一起动。

这三个都是「局部模式」。真正的图论问题在另一层：

| 问题 | 用什么 |
|---|---|
| 这 83,714 个号分成几个团伙？ | **社区发现**（Louvain） |
| 一个人所在的圈子有多紧？ | **聚类系数**（局部三角形密度） |
| 整张图有多少「三角」这个结构？ | **传递性**（全局三角形比例） |

Louvain 用 `networkx.community.louvain_communities`（nx 3.7 自带，不用
`python-louvain`）—— 它做的是「模块度最大化」，纯局部贪心，无随机初始化依赖
（`seed` 参数固定后结果可复现）。

## 三个指标在这个项目里的含义

- **社区 = 团伙**（可能是粉丝团、可能是媒体转载群、可能是营销矩阵）
- **聚类系数高 = 圈子紧**（互转的人彼此也互转）
- **传递性高 = 整体是个小世界**

⚠️ **高聚类系数不是水军特征**。粉丝团的聚类系数比买量团伙更高 —— 这是这个项目
第四次撞上「粉丝团与买量团伙同构」（前三次：共转投影、同图、随机样本上的注册批次）。
`note()` 只说事实，不下结论。

## 用法

    from src import community as C
    g = C.graph_of([(a, b, w), ...])
    comms = C.louvain(g)
    tri = C.triangles(g)
    print(C.report(comms, g))
"""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field

import networkx as nx

COMM_MIN = 3          # 小于这个规模的社区不报
DENSITY_MIN = 0.02    # 社区内部密度低于此值说明是「长链条」不是「团伙」
TRI_TOP = 20


def graph_of(pairs, directed: bool = False) -> nx.Graph:
    """`[(a, b, weight), ...]` → nx 图。自环丢掉，重复边累加权重。"""
    g = nx.DiGraph() if directed else nx.Graph()
    for it in pairs:
        if len(it) == 2:
            a, b = it
            w = 1.0
        else:
            a, b, w = it
        a, b = str(a), str(b)
        if not a or not b or a == b:
            continue
        if g.has_edge(a, b):
            g[a][b]["weight"] += float(w)
        else:
            g.add_edge(a, b, weight=float(w))
    return g


def louvain(g: nx.Graph, resolution: float = 1.0, seed: int = 0) -> list[set[str]]:
    """模块度最大化。按规模降序返回。"""
    if g.number_of_nodes() == 0:
        return []
    if g.number_of_edges() == 0:
        return [{n} for n in g.nodes()]
    parts = nx.community.louvain_communities(
        g, weight="weight", resolution=resolution, seed=seed)
    return sorted((set(p) for p in parts), key=len, reverse=True)


def modularity(g: nx.Graph, parts: list[set[str]]) -> float:
    if g.number_of_edges() == 0:
        return 0.0
    try:
        return float(nx.community.modularity(g, parts, weight="weight"))
    except Exception:                                  # noqa: BLE001
        return 0.0


def triangles(g: nx.Graph) -> dict[str, int]:
    """每个节点所在的三角形数。"""
    if g.number_of_edges() == 0:
        return {n: 0 for n in g.nodes()}
    return dict(nx.triangles(g))


def clustering(g: nx.Graph) -> dict[str, float]:
    """局部聚类系数：邻居之间实际相连的比例。"""
    if g.number_of_edges() == 0:
        return {n: 0.0 for n in g.nodes()}
    return dict(nx.clustering(g))


def transitivity(g: nx.Graph) -> float:
    """全局传递性 = 3×三角形 / 连通三元组。"""
    if g.number_of_edges() == 0:
        return 0.0
    return float(nx.transitivity(g))


def density(g: nx.Graph, members: set[str] | None = None) -> float:
    """子图密度 = 实际边 / 可能边。"""
    ns = list(members) if members else list(g.nodes())
    k = len(ns)
    if k < 2:
        return 0.0
    sub = g.subgraph(ns)
    return 2.0 * sub.number_of_edges() / (k * (k - 1))


@dataclass
class Comm:
    """一个社区。"""
    members: tuple[str, ...]
    edges: int = 0
    density: float = 0.0
    tri_median: float = 0.0
    clus_median: float = 0.0
    names: dict[str, str] = field(default_factory=dict)

    @property
    def n(self) -> int:
        return len(self.members)

    @property
    def tight(self) -> bool:
        """内部密度够、成员够多 —— 是个「团伙」而不是「一条长链」。"""
        return self.n >= COMM_MIN and self.density >= DENSITY_MIN

    def display(self, uid: str) -> str:
        nm = self.names.get(uid) or ""
        return f"{uid} {nm}" if nm else uid

    def headline(self) -> str:
        if not self.tight:
            return ""
        return (f"{self.n} 个号 · {self.edges} 条边 · 密度 {self.density:.2f} · "
                f"三角形中位 {self.tri_median:.0f} · 聚类中位 {self.clus_median:.2f}")

    def detail(self, top: int = 8) -> str:
        if not self.tight:
            return ""
        head = [self.display(u) for u in self.members[:top]]
        more = f" 等 {self.n} 个" if self.n > top else ""
        return f"{self.headline()}｜{'、'.join(head)}{more}"


def communities(g: nx.Graph, resolve: bool = True) -> list[Comm]:
    """Louvain + 每个社区的内部指标。"""
    parts = louvain(g)
    if not parts:
        return []
    tri = triangles(g)
    clus = clustering(g)
    out: list[Comm] = []
    for p in parts:
        sub = g.subgraph(p)
        c = Comm(
            members=tuple(sorted(p)),
            edges=sub.number_of_edges(),
            density=density(g, p),
            tri_median=float(statistics.median([tri.get(u, 0) for u in p])) if p else 0.0,
            clus_median=float(statistics.median([clus.get(u, 0.0) for u in p])) if p else 0.0,
        )
        out.append(c)
    if resolve:
        out.sort(key=lambda c: (c.tight, c.n), reverse=True)
    return out


def report(comms: list[Comm], g: nx.Graph, limit: int = 20) -> str:
    tight = [c for c in comms if c.tight]
    L = [f"# 社区发现（{g.number_of_nodes():,} 节点 / {g.number_of_edges():,} 边）", "",
         f"社区 {len(comms):,} 个 · 其中「团伙」形态（≥{COMM_MIN} 人 且 密度≥{DENSITY_MIN}）{len(tight):,} 个",
         f"模块度 {modularity(g, [set(c.members) for c in comms]):.3f} · "
         f"传递性 {transitivity(g):.4f} · "
         f"平均聚类 {statistics.fmean(clustering(g).values()) if g.number_of_nodes() else 0:.4f}", ""]
    if not tight:
        L.append("没有密度够的社区 —— 这张图是「长链/星形」不是「团伙」。")
        return "\n".join(L)
    L.append("## 最大的团伙")
    L.append("")
    for c in tight[:limit]:
        L.append(f"- {c.detail()}")
    L.append("")
    return "\n".join(L)


# ── 四个人以下的局部指标 ──────────────────────────────────────────────

def triangle_note(g: nx.Graph, uids) -> str:
    """一组号在转发图上的三角形密度，和全图对比。

    判据是「**这组人的聚类系数是全局中位的多少倍**」——
    粉丝团也会高（这一点必须写清楚，不能当证据用）。
    """
    ids = [str(u) for u in uids if str(u) in g]
    if len(ids) < 3:
        return ""
    all_clus = clustering(g)
    if not all_clus:
        return ""
    base = statistics.median(all_clus.values()) or 0.0
    mine = statistics.median([all_clus[u] for u in ids])
    tri = triangles(g)
    mt = statistics.median([tri[u] for u in ids])
    ratio = (mine / base) if base > 0 else 0.0
    if ratio < 2.0:
        return ""
    return (f"圈子很紧：{len(ids)} 个号聚类系数中位 {mine:.2f}，"
            f"是全局中位（{base:.2f}）的 {ratio:.1f} 倍；三角形中位 {mt:.0f} 个")


# ── 异常边：不在任何三角形里的边 ────────────────────────────────────

BRIDGE_MAX_DEG = 3     # 「一端只连了 ≤3 个人的边」才有意义


def triangle_edges(g: nx.Graph) -> set[tuple[str, str]]:
    """参与至少一个三角形的无向边集合。"""
    out: set[tuple[str, str]] = set()
    if g.number_of_edges() == 0:
        return out
    adj = {n: set(g.neighbors(n)) for n in g.nodes()}
    for u in adj:
        us = adj[u]
        for v in us:
            if v <= u:
                continue
            if us & adj.get(v, set()):
                out.add((u, v))
    return out


def bridge_edges(g: nx.Graph, min_weight: float = 1.0,
                 max_deg: int = BRIDGE_MAX_DEG) -> list[tuple[str, str, float, int, int]]:
    """「异常边」= 不在任何三角形里、且至少一端度数很低的边。

    返回 `[(u, v, weight, deg_u, deg_v), ...]`，按权重降序。

    ## 为什么这么定义

    三角形里的边说明「这两个人的邻居也互相认识」—— 一段真实存在的小圈子。
    不在任何三角形里的边只有两种可能：

    | 形态 | 度 | 含义 |
    |---|---|---|
    | 长链 | 两端度数都高 | 只是「都转过同一条大热搜」，没有关系 |
    | 触须 | 一端度数 ≤3 | **这个号只和这一个人有交集** —— 才是要看的 |

    `max_deg` 把第一种剔掉。剩下的触须可能是：小号只帮一个人转、
    单线联系的水军、或者只是一个刚注册只关注了一个人的真人。

    **这条判据在这个项目里没有正例验证过**，所以 `note()` 只给 medium。
    """
    if g.number_of_edges() == 0:
        return []
    tri = triangle_edges(g)
    out: list[tuple[str, str, float, int, int]] = []
    for u, v, d in g.edges(data=True):
        if u > v:
            u, v = v, u
        if (u, v) in tri:
            continue
        w = float(d.get("weight", 1.0))
        if w < min_weight:
            continue
        du, dv = g.degree(u), g.degree(v)
        if min(du, dv) > max_deg:
            continue
        out.append((u, v, w, du, dv))
    out.sort(key=lambda x: (-x[2], min(x[3], x[4])))
    return out


def bridge_note(edges, names: dict[str, str] | None = None, top: int = 3) -> str:
    """把 `bridge_edges()` 的结果写成一句话。"""
    if not edges:
        return ""
    names = names or {}
    bits = []
    for u, v, w, du, dv in edges[:top]:
        # 度数小的那端是「触须」
        a, b, da, db = (u, v, du, dv) if du <= dv else (v, u, dv, du)
        bits.append(f"{a}{(' ' + names[a]) if names.get(a) else ''}"
                    f" 只和 {b} 共同转发过 {w:.0f} 条（度数 {da}）")
    more = f" 等 {len(edges)} 条" if len(edges) > top else ""
    return f"单线联系：{'；'.join(bits)}{more}"
