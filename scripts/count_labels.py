"""算一下：现有语料能凑出多大的训练集？

用户问「能不能用规则产的数据打标，训一个 GCN」。要回答这个，先得把账算清楚：

1. 有多少条样本
2. 有多少条**带标签**（正例=在传谣，负例=在辟谣/陈述事实）
3. 数据是不是树形的（GCN 要边，平铺列表没有边）

第 3 条是硬门槛。这里一并量。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.early import EarlyDetector, NG_STOP  # noqa: F401
from src.rumor import strip_topics  # noqa: F401


def main() -> int:
    base = ROOT / "data"
    dirs = []
    for pat in ("rumors/*", "rumors_history/*", "rumors_early/*"):
        dirs.extend(sorted((base / pat).parent.glob((base / pat).name)))

    total_posts = total_counters = 0
    has_tree = 0
    has_reply = 0
    rows = []

    for d in dirs:
        p = d / "posts.jsonl"
        c = d / "counters.jsonl"
        if not p.exists():
            continue
        posts = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]
        ctrs = ([json.loads(x) for x in c.read_text(encoding="utf-8").splitlines() if x.strip()]
                if c.exists() else [])
        total_posts += len(posts)
        total_counters += len(ctrs)

        # 有没有能建树的字段
        keys: set[str] = set()
        for x in posts[:5]:
            keys |= set(x)
        tree_fields = keys & {"rootid", "rid", "parent", "parent_mid", "reply_to", "pid"}
        if tree_fields:
            has_tree += 1
        reply_fields = keys & {"rootid", "rid"}
        if reply_fields:
            has_reply += 1

        rows.append((d.parent.name, d.name, len(posts), len(ctrs), sorted(tree_fields)))

    print(f"{'类别':10s} {'案子':26s} {'帖子':>5s} {'反证':>5s} 树字段")
    for kind, slug, np_, nc, tf in rows:
        print(f"{kind:10s} {slug:26s} {np_:5d} {nc:5d} {tf or '—'}")
    print()
    print(f"帖子合计 {total_posts} 条，反证合计 {total_counters} 条")
    print(f"带传播树字段的案子 {has_tree}/{len(rows)}")
    print()

    # 检查真实字段
    sample = sorted(([json.loads(x) for x in
                     (base / "rumors/yuan_chengjie_laolai/posts.jsonl")
                     .read_text(encoding="utf-8").splitlines() if x.strip()][0]).keys())
    print(f"Post 实际字段（{len(sample)} 个）：")
    print(f"  {sample}")
    print()

    # 标注可行性：能当正例/负例的各多少
    print("标注可用性：")
    print(f"  正例（在传谣）≈ posts 里命中断言主体的 —— 最多 {total_posts} 条，未标注")
    print(f"  负例（在辟谣）≈ counters —— {total_counters} 条，未标注")
    print(f"  二分类样本上限 {total_posts + total_counters} 条")

    # 对比公开数据集
    print()
    print("公开数据集对照：")
    print("  Weibo (Ma et al. 2016)  4664 条谣言 + 2351 条非谣言 = 7015 条，自带传播树")
    print("  DRWeibo                 更大，带传播树")
    print("  Twitter15               1490 条，四分类，带传播树")
    print(f"  我们          {total_posts + total_counters} 条，无树")
    print(f"  差距 {7015 / max(1, total_posts + total_counters):.1f} 倍")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
