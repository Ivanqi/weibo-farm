"""跨账号同图：谁的图库和谁的重叠。

为什么这条值得单独做 —— 它绕开了所有行为判据的两个死结：

1. **不需要时间线重合**。共转投影要「两个人转发同一条微博」，那是事件级的、
   受观测深度限制（12.8 万转抓 10 页只覆盖 0.05%）。
   而「两个人用过同一张图」是一次性的事实，抓到就是抓到。
2. **不需要正例**。同一张图出现在两个号里，这件事本身就成立了，
   判据是「重叠了多少张」，不是「像不像水军」。

但要注意它同样分不出动机：
    - 粉丝团共用头像/表情包 → 高重叠
    - MCN 矩阵共用图池     → 高重叠   ← 我们要的
    - 新闻号转载同一张配图  → 高重叠
区分靠的是「共享图里有多少是新闻图/表情包/自拍」。这一步本脚本不做，
它只负责把「谁和谁共用」算出来，判定留给人。

用法：
    python -m scripts.probe_pic_cooccur
    python -m scripts.probe_pic_cooccur --min-shared 3 --top 40
"""
from __future__ import annotations

import argparse
import collections
import itertools
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

STORE = ROOT / "data" / "media" / "index.jsonl"
OUT = ROOT / "data" / "spammersd" / "pic_cooccur.json"


def load_pools(path: Path) -> dict[str, set[str]]:
    """uid -> 该号用过的 phash 集合。"""
    pools: dict[str, set[str]] = collections.defaultdict(set)
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue            # 灌库过程中会读到半行
            uid = rec.get("uid")
            ph = rec.get("phash")
            if uid and ph:
                pools[uid].add(ph)
    return dict(pools)


def pairwise(pools: dict[str, set[str]], min_shared: int = 2) -> list[dict]:
    """两两比。1019 个号 = 52 万次集合运算，Python 里约 30 秒。"""
    uids = list(pools)
    out = []
    for a, b in itertools.combinations(uids, 2):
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
            # 共享图占较小一方的比例：更直观，不受大号稀释
            "cover": round(inter / min(len(sa), len(sb)), 4),
        })
    out.sort(key=lambda r: (-r["shared"], -r["jac"]))
    return out


def groups(pools: dict[str, set[str]], pairs: list[dict]) -> list[list[str]]:
    """把两两关系并成团（并查集）。"""
    parent: dict[str, str] = {u: u for u in pools}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for p in pairs:
        ra, rb = find(p["a"]), find(p["b"])
        if ra != rb:
            parent[ra] = rb
    buckets: dict[str, list[str]] = collections.defaultdict(list)
    for u in pools:
        buckets[find(u)].append(u)
    return sorted((v for v in buckets.values() if len(v) > 1),
                  key=lambda g: -len(g))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--store", default=str(STORE))
    ap.add_argument("--min-shared", type=int, default=2)
    ap.add_argument("--top", type=int, default=30)
    ap.add_argument("--min-pool", type=int, default=1,
                    help="图太少的号不参与（单图号会和任意一个撞上）")
    args = ap.parse_args()

    pools = load_pools(Path(args.store))
    pools = {u: s for u, s in pools.items() if len(s) >= args.min_pool}
    print(f"账号 {len(pools)} 个 · phash 合计 {sum(len(s) for s in pools.values()):,} "
          f"· 唯一 {len({p for s in pools.values() for p in s}):,}")

    if not pools:
        print("图库还空着（灌库没跑完？）")
        return

    pairs = pairwise(pools, args.min_shared)
    print(f"共享 ≥{args.min_shared} 张的账号对：{len(pairs)} 组")
    print()
    print(f"{'#':>3} {'A':>12} {'B':>12} {'共享':>5} {'Jaccard':>8} {'覆盖':>7} "
          f"{'A池':>6} {'B池':>6}")
    for i, p in enumerate(pairs[:args.top], 1):
        print(f"{i:>3} {p['a']:>12} {p['b']:>12} {p['shared']:>5} "
              f"{p['jac']:>8.4f} {p['cover']:>7.2f} {p['a_n']:>6} {p['b_n']:>6}")

    gs = groups(pools, pairs)
    print()
    print(f"连通团：{len(gs)} 个，最大 {len(gs[0]) if gs else 0}")
    for g in gs[:10]:
        tot = len(set().union(*(pools[u] for u in g)))
        print(f"  {len(g):>3} 个号 · 图池合并后 {tot:>6} 张  {', '.join(g[:8])}"
              + (" …" if len(g) > 8 else ""))

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({
        "n_accounts": len(pools),
        "min_shared": args.min_shared,
        "pairs": pairs,
        "groups": gs,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n→ {OUT}")


if __name__ == "__main__":
    main()
