"""账号池 → 团伙。三个源合流。

**为什么要换入口。** 现在的取证是「一条帖子一条帖子过」，水军信号是硬塞进去的
第 4.5 / 4.6 步。这个方向本身是反的：水军的证据在**跨事件**，不在单帖。

    12.8 万转的帖子抓 10 页只覆盖 59~89 个转发者（0.05%），
    单帖永远拿不到判断所需的样本量。

换个问法 —— 「这批号在几个互不相关的事件里同时出现过」—— 那个是可观测的。

## 三个源，各自的观测前提不同

| 源 | 观测前提 | 抓不到时的退路 |
|---|---|---|
| `pic` 同图 | 一张图被两个号用过。一次性事实，不需要时间线 | 图库没灌 → 这条自动缺席 |
| `fp` 同批 | 注册日期 / uid 号段。账号属性，不需要行为 | 1 号 1 请求，有缓存 |
| `co` 共转 | 转发同一条微博。要观测到那一次转发（浅） | 抓 10 页只有 0.05% 覆盖 |

三个都**不看「行为像不像机器」**，所以都不怕粉丝打投 ——
那是十二个信号里前九个全部死掉的原因。

## 阈值怎么定的（1,548,195 行图库实测）

977 个号 / 29,097 组共享 ≥1 张：

    shared 中位 1   p90 5   p99 38   max 2506
    cover  中位 0.002  p90 0.039  p99 0.143  max 0.845

**共享 1 张图毫无意义**（表情包、新闻图、通稿图遍地都是，860 个号会连成一个团）。
判据必须两条同时满足：

    shared >= 20   ← 数量，排除「恰好撞上一张」
    cover  >= 0.40 ← 占比，排除「大号只在热点图重合」

`min_pool = 50` 是第三条：3 张图的号撞上 2 张就是 67%，那不是矩阵是巧合。
"""
from __future__ import annotations

import collections
import itertools
import json
from dataclasses import dataclass, field
from pathlib import Path
from src import safe

# ── 阈值（都有实测支撑，见模块 docstring）──────────────────────────
PIC_MIN_SHARED = 20
PIC_MIN_COVER = 0.40
PIC_MIN_POOL = 50

# 共同关注：实测 53,895 对（有转发行为的号之间），分布
#   >=1 53,895 / >=2 4,481 / >=3 1,725 / >=5 507 / >=10 89 / >=20 16
# 粉圈的两个人轻松到 20~40（都关注明星 + 工作室 + 站子）。
# 所以阈值定 10，且只当第 4 源、权重 <=1（和其余单源同级）。
FOLLOW_MIN_SHARED = 10

PIC = "pic"      # 同图
FP = "fp"        # 同批注册
CO = "co"        # 共转
FO = "fo"        # 共同关注

KIND_NAME = {PIC: "同图", FP: "同批", CO: "共转", FO: "同关"}


@dataclass
class Pair:
    """一对账号 + 是什么把它们连起来的。"""
    a: str
    b: str
    kind: str
    weight: float = 1.0
    why: str = ""

    def __str__(self) -> str:
        return f"{self.a}↔{self.b} [{KIND_NAME.get(self.kind, self.kind)}] {self.why}"


@dataclass
class Gang:
    """一个团：并查集连通的一批账号 + 连他们的全部边。"""
    members: list[str] = field(default_factory=list)
    pairs: list[Pair] = field(default_factory=list)

    @property
    def n(self) -> int:
        return len(self.members)

    @property
    def kinds(self) -> set[str]:
        return {p.kind for p in self.pairs}

    @property
    def score(self) -> float:
        """边权之和 ÷ 成员数。成员越多、边越密越高。"""
        if not self.members:
            return 0.0
        return sum(p.weight for p in self.pairs) / max(self.n, 1)

    @property
    def strong(self) -> bool:
        """两个以上独立源交叉，或所有边都来自同图。"""
        return len(self.kinds) >= 2 or PIC in self.kinds

    def headline(self) -> str:
        ks = "+".join(KIND_NAME.get(k, k) for k in sorted(self.kinds))
        return (f"{self.n} 个号 · {len(self.pairs)} 条边 · {ks} · "
                f"密度 {self.score:.2f}")

    def detail(self, limit: int = 6) -> str:
        lines = [self.headline()]
        for p in sorted(self.pairs, key=lambda x: -x.weight)[:limit]:
            lines.append(f"    {p}")
        if len(self.pairs) > limit:
            lines.append(f"    … 另 {len(self.pairs) - limit} 条")
        return "\n".join(lines)


# ── 源一：同图 ────────────────────────────────────────────────────
def load_pools(path: Path | str) -> dict[str, set[str]]:
    """uid -> 该号用过的 phash 集合。

    图库是流式写的，中途可能读到半行，跳过而不是抛。

    **必须读 `uids` 列表而不是 `uid`**：`MediaStore.load` 会把同一个 phash
    的多条记录合并成一条，`uid` 只留第一个，其余都在 `uids` 里。
    只读 `uid` 的话，跨账号同图全部丢失（977 个号会算成 0 组共享）。
    """
    p = Path(path)
    pools: dict[str, set[str]] = collections.defaultdict(set)
    if not p.exists():
        return {}
    with p.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError as e:
                safe.skip(__file__, e)
                continue
            ph = rec.get("phash")
            if not ph:
                continue
            us = rec.get("uids")
            if isinstance(us, list) and us:
                for u in us:
                    if u:
                        pools[str(u)].add(ph)
                continue
            uid = rec.get("uid")
            if uid:
                pools[str(uid)].add(ph)
    return dict(pools)


def pairwise(pools: dict[str, set[str]], min_shared: int = 1) -> list[dict]:
    """两两比。1000 个号 = 52 万次集合运算，约 30 秒。"""
    out = []
    for a, b in itertools.combinations(pools, 2):
        sa, sb = pools[a], pools[b]
        if not sa or not sb:
            continue
        inter = len(sa & sb)
        if inter < min_shared:
            continue
        union = len(sa | sb)
        out.append({
            "a": a, "b": b, "shared": inter,
            "jac": round(inter / union, 4) if union else 0.0,
            "a_n": len(sa), "b_n": len(sb),
            # 共享图占较小一方的比例：不受大号稀释，比 Jaccard 稳
            "cover": round(inter / min(len(sa), len(sb)), 4),
        })
    out.sort(key=lambda r: (-r["shared"], -r["jac"]))
    return out


def pic_pairs(store_path: Path | str,
              uids: collections.abc.Iterable[str] | None = None,
              min_shared: int = PIC_MIN_SHARED,
              min_cover: float = PIC_MIN_COVER,
              min_pool: int = PIC_MIN_POOL,
              verified: dict[str, int] | None = None) -> list[Pair]:
    """图库 → 同图边。

    传 `uids` 时只算账号池内部的边（跑单案时别把整个图库 977 个号扯进来）。

    `verified` 传 {uid: verified_type}，两边都是机构（1 政府 / 2 企业 / 3 媒体）
    的边直接丢掉 —— 实测唯一那条是 `浙江卫视 ↔ Z视介`，那是子品牌不是矩阵。
    """
    pools = load_pools(store_path)
    if uids is not None:
        keep = set(map(str, uids))
        pools = {u: s for u, s in pools.items() if u in keep}
    pools = {u: s for u, s in pools.items() if len(s) >= min_pool}
    if len(pools) < 2:
        return []

    raw = pairwise(pools, min_shared)
    out = []
    for r in raw:
        if r["cover"] < min_cover:
            continue
        if verified is not None:
            va = verified.get(r["a"], -1)
            vb = verified.get(r["b"], -1)
            if va in (1, 2, 3) and vb in (1, 2, 3):
                continue        # 机构 × 机构：子品牌 / 转载，不判
        # 权重按共享张数取对数：2506 张不该是 20 张的 125 倍
        import math
        out.append(Pair(r["a"], r["b"], PIC,
                        weight=round(1.0 + math.log10(max(r["shared"], 1)), 2),
                        why=f"共享 {r['shared']} 张 / 覆盖 {r['cover']:.2f}"
                            f"（池 {r['a_n']}·{r['b_n']}）"))
    return out


# ── 源二、三：外部已算好的两两关系 ────────────────────────────────
def fp_pairs(groups: list[list[str]], why: str = "") -> list[Pair]:
    """指纹成团 → 同批边。团内任意两两连，权重按团大小递减。

    指纹那边已经按 `MIN_SCORE=2` 判过「够不够同批」，这里不再重算，
    只把 `list[list[uid]]` 转成边。
    """
    out = []
    import math
    for g in groups:
        us = [str(u) for u in g]
        if len(us) < 2:
            continue
        w = round(1.0 + math.log2(len(us)), 2)
        for a, b in itertools.combinations(us, 2):
            out.append(Pair(a, b, FP, weight=w, why=why or f"同团 {len(us)} 个号"))
    return out


def co_pairs(groups: list[list[str]], why: str = "") -> list[Pair]:
    """共转团 → 共转边。"""
    out = []
    for g in groups:
        us = [str(u) for u in g]
        if len(us) < 2:
            continue
        for a, b in itertools.combinations(us, 2):
            out.append(Pair(a, b, CO, weight=0.5, why=why or f"共转团 {len(us)} 个号"))
    return out


# ── 源四：共同关注 ────────────────────────────────────────────────
FO = "fo"


def follow_pairs(db, uids: collections.abc.Iterable[str] | None = None,
                 min_shared: int = FOLLOW_MIN_SHARED,
                 min_follow: int = 1) -> list[Pair]:
    """两个号关注了同一批人 → 同关边。

    **这条单独用会全错**：粉圈两个号都关注「明星 + 工作室 + 站子 + 后援会」，
    共同关注轻松到 30~40 个。实测 >=20 的 16 对里，最大的那对
    （44 个共同关注）恰好也是「同图 41 张」那一组 —— 那是真团伙。

    所以它只当**第 4 个源**参与合流：单独 1 分，要和别的源一起才成团。
    """
    where = ""
    if uids is not None:
        keep = [str(u) for u in uids]
        if not keep:
            return []
        vals = ",".join(f'"{u}"' for u in keep)
        where = f" AND a.uid IN [{vals}] AND b.uid IN [{vals}]"
    sql = (
        "MATCH (a:Account)-[:FOLLOWS]->(x:Account)<-[:FOLLOWS]-(b:Account) "
        f"WHERE a.uid < b.uid{where} "
        "RETURN a.uid, b.uid, count(x) AS c"
    )
    out = []
    import math
    for ua, ub, c in db.q(sql):
        c = int(c)
        if c < min_shared:
            continue
        out.append(Pair(str(ua), str(ub), FO,
                        weight=round(0.5 + math.log10(max(c, 1)) / 2, 2),
                        why=f"共同关注 {c} 个"))
    out.sort(key=lambda p: -p.weight)
    return out


# ── 合流 ──────────────────────────────────────────────────────────
def union_groups(pairs: list[Pair]) -> list[list[str]]:
    """边 → 连通团（并查集）。"""
    if not pairs:
        return []
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for p in pairs:
        ra, rb = find(p.a), find(p.b)
        if ra != rb:
            parent[ra] = rb

    buckets: dict[str, list[str]] = collections.defaultdict(list)
    for u in list(parent):
        buckets[find(u)].append(u)
    return sorted((v for v in buckets.values() if len(v) > 1), key=lambda g: -len(g))


def gangs(*pair_lists: list[Pair]) -> list[Gang]:
    """三源的边合到一起，按连通分量成团，再把边归回各自的团。"""
    allp: list[Pair] = []
    for lst in pair_lists:
        allp.extend(lst)
    if not allp:
        return []

    comps = union_groups(allp)
    owner: dict[str, int] = {}
    for i, g in enumerate(comps):
        for u in g:
            owner[u] = i

    out = [Gang(members=list(g)) for g in comps]
    for p in allp:
        i = owner.get(p.a)
        if i is not None and i == owner.get(p.b):
            out[i].pairs.append(p)
    out.sort(key=lambda g: (-g.score, -g.n))
    return out


def report(gs: list[Gang], limit: int = 20) -> str:
    if not gs:
        return "没有团。"
    strong = [g for g in gs if g.strong]
    lines = [f"{len(gs)} 个团 · {len(strong)} 个有强证据 · "
             f"最大 {max(g.n for g in gs)} 个号"]
    for g in gs[:limit]:
        lines.append("  " + g.detail().replace("\n", "\n  "))
    return "\n".join(lines)
