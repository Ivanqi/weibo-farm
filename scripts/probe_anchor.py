"""论文的「过平滑」问题在 internal_conflict 上的对照实验。

RAGCL 那篇论文有个消融实验：用**无向图**比有向图差。原因写在 3.4 节——

    在 GNN 的前向传播过程中，根节点处密集连接的节点将在其邻域视野中相互看到。
    这些节点相互聚合彼此的信息，最终导致节点特征的独特性丧失，引起过平滑问题。

我们的 `internal_conflict` 犯的是同一个错：它取 `min` 和 `max`，也就是**任意两条
之间的极差**。等于让所有转述帖互相比较，谁和谁都能凑成一对矛盾。源帖（第一个说的
人）在这堆里毫无特殊地位，很容易被淹没。

论文的准则 1 说得很直白：**根节点应被排除在数据增强过程之外**——它必须留着，
是其他节点被筛选的参照。

这个脚本量的是：把锚点从「极差」换成「最早那条」，输出的证据会不会变准。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.early import CONFLICT_RATIO, RE_QTY, UNIT_GROUP
from src.rumor import Post, strip_topics

CASES = ["yuan_chengjie_laolai", "wang_zixuan_yuzhi", "jiuzhaigou_qiandui"]


def load_posts(slug: str) -> list[Post]:
    for base in ("data/rumors", "data/rumors_early"):
        p = ROOT / base / slug / "posts.jsonl"
        if not p.exists():
            continue
        out = []
        for line in p.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            d = json.loads(line)
            out.append(Post(
                mid=d["mid"], uid=d["uid"], name=d["name"],
                verified_type=d.get("verified_type", -1),
                text=d["text"], raw_time=d["raw_time"], ts=d["ts"],
                reposts=d["reposts"], comments=d["comments"], likes=d["likes"],
                has_video=d.get("has_video", False), source="",
                is_original=True, followers=d.get("followers", 0),
                query=d.get("query", ""),
            ))
        return out
    return []


def buckets_of(posts: list[Post]) -> dict[str, list[tuple[float, Post, str]]]:
    buckets: dict[str, list[tuple[float, Post, str]]] = {}
    for p in posts:
        body = strip_topics(p.text)
        for m in RE_QTY.finditer(body):
            g = UNIT_GROUP.get(m.group(2))
            if not g:
                continue
            name, mult = g
            try:
                val = float(m.group(1)) * mult
            except ValueError:
                continue
            if val <= 0:
                continue
            buckets.setdefault(name, []).append((val, p, m.group(0)))
    return buckets


def old_way(items):
    """现在的实现：任意两条的极差。"""
    if len({p.uid for _, p, _ in items}) < 2:
        return None
    lo = min(items, key=lambda x: x[0])
    hi = max(items, key=lambda x: x[0])
    if hi[0] / lo[0] < CONFLICT_RATIO:
        return None
    return (f"{lo[2]}({lo[1].when} {lo[1].name}) vs "
            f"{hi[2]}({hi[1].when} {hi[1].name})，相差 {hi[0]/lo[0]:.0f} 倍")


def new_way(items):
    """锚定最早那条：谁先说的，后面谁偏离了它。"""
    if len({p.uid for _, p, _ in items}) < 2:
        return None
    anchor = min(items, key=lambda x: x[1].ts)
    if anchor[0] <= 0:
        return None
    # 偏离锚最远的那一条
    off = max(items, key=lambda x: max(x[0] / anchor[0], anchor[0] / x[0]))
    ratio = max(off[0] / anchor[0], anchor[0] / off[0])
    if ratio < CONFLICT_RATIO or off[1].uid == anchor[1].uid:
        return None
    arrow = "放大" if off[0] > anchor[0] else "缩小"
    return (f"最早是「{anchor[2]}」({anchor[1].when} {anchor[1].name})，"
            f"到「{off[2]}」({off[1].when} {off[1].name}) 被{arrow} "
            f"{ratio:.0f} 倍")


def main() -> int:
    for slug in CASES:
        posts = load_posts(slug)
        if not posts:
            continue
        print("=" * 76)
        print(f"{slug}（{len(posts)} 条）")
        print("=" * 76)
        bk = buckets_of(posts)
        if not bk:
            print("  没有可比的数值\n")
            continue
        for name, items in bk.items():
            if len(items) < 2:
                continue
            print(f"\n  【{name}】共 {len(items)} 处数值，涉及 "
                  f"{len({p.uid for _, p, _ in items})} 个账号")
            order = sorted(items, key=lambda x: x[1].ts)
            for val, p, raw in order[:8]:
                print(f"    {p.when} @{p.name[:12]:12s} 「{raw}」")
            o = old_way(items)
            n = new_way(items)
            print(f"    旧（极差）  : {o or '—'}")
            print(f"    新（锚定锚点）: {n or '—'}")
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
