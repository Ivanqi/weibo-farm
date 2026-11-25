"""探查：把「细节同源」的边从二值改成加权，能不能分出真抄稿。

出处：EBGCN（ACL 2021, arXiv 2107.11934）——边增强贝叶斯图卷积网络。
核心不是模型，是这个观察：

    传播结构里的边不是都可信的。谣言制造者会「创建虚假的支持推文」，
    也会产生一堆与事实无关的回复（小广告之类）。把每条边都当权重 1，
    误差会逐层累积。

对应到我们的 `detail_sync`：现在的边是二值的——两条帖子共享一个 4-gram，
就算一条「同源」证据，然后数总共有多少处。但共享 10 处、正文各 200 字
（重叠 5%）和共享 10 处、正文各 80 字（重叠 50%），是完全不同的两件事：
前者可能只是都在转述同一份公开材料，后者才是复制粘贴。

`overlap_ratio` 就是这个边权重：
    一条帖子里「被 >=2 个其他账号共享的 4-gram」占它全部 4-gram 的比例。

要回答：
  1. 四个案子的 overlap_ratio 分布差多少？
  2. 高 overlap 的那几条，是不是真的在抄同一段话？

跑法：
    "$PY" -u scripts/probe_edge_weight.py
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.early import NG_STOP            # noqa: E402

N = 4


def bigrams(text: str) -> set[str]:
    """n-gram 集合（这里 n=4，沿用 detail_sync 的口径）。"""
    t = "".join(ch for ch in (text or "") if ch.isalnum() or "\u4e00" <= ch <= "\u9fa5")
    if len(t) < N:
        return set()
    out = set()
    for i in range(len(t) - N + 1):
        g = t[i:i + N]
        if any(s in g for s in NG_STOP):
            continue
        out.add(g)
    return out


def load(slug: str) -> list[dict]:
    for base in ("rumors", "rumors_early", "rumors_history"):
        p = ROOT / "data" / base / slug / "posts.jsonl"
        if p.exists():
            return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]
    return []


def analyze(slug: str) -> dict:
    rows = load(slug)
    if not rows:
        return {}
    grams = []
    for r in rows:
        grams.append((r, bigrams(r.get("text") or "")))

    # 每个 4-gram 被多少个不同账号用过
    df: dict[str, set[str]] = defaultdict(set)
    for r, gs in grams:
        for g in gs:
            df[g].add(r.get("uid") or r.get("name") or "")

    shared = {g for g, us in df.items() if len(us) >= 2}
    per_post = []
    for r, gs in grams:
        if not gs:
            continue
        hit = len(gs & shared)
        per_post.append({
            "name": r.get("name"), "when": r.get("when") or r.get("raw_time", "")[:24],
            "ratio": hit / len(gs), "n_gram": len(gs), "n_hit": hit,
            "text": (r.get("text") or "")[:80],
        })
    per_post.sort(key=lambda x: -x["ratio"])
    ratios = [p["ratio"] for p in per_post]
    acct = {r.get("uid") for r in rows}
    return {
        "slug": slug, "posts": len(rows), "accounts": len(acct),
        "shared_grams": len(shared),
        "avg_ratio": sum(ratios) / len(ratios) if ratios else 0.0,
        "max_ratio": max(ratios) if ratios else 0.0,
        "high": [p for p in per_post if p["ratio"] >= 0.4],
        "top": per_post[:3],
    }


def main():
    slugs = [
        "yuan_chengjie_laolai", "wang_zixuan_yuzhi",
        "jiuzhaigou_qiandui", "bezos_zhifa",
        "kangxi_hong_chengchou", "yongzheng_gai_zhao",
        "qianlong_haining", "manchu_han_no_marriage",
    ]
    print(f"{'案子':26s} {'帖':>4s} {'号':>4s} {'共享ngram':>8s} "
          f"{'均重叠':>7s} {'最高':>7s} {'>=40%帖数':>8s}")
    print("-" * 88)
    out = []
    for s in slugs:
        d = analyze(s)
        if not d:
            print(f"{s:26s}  (无样本)")
            continue
        out.append(d)
        print(f"{d['slug']:26s} {d['posts']:4d} {d['accounts']:4d} {d['shared_grams']:8d} "
              f"{d['avg_ratio']:7.1%} {d['max_ratio']:7.1%} {len(d['high']):8d}")

    print("\n" + "=" * 88)
    print("每案重叠率最高的三条（看是不是真在抄同一段话）")
    for d in out:
        print(f"\n【{d['slug']}】均 {d['avg_ratio']:.1%}")
        for p in d["top"]:
            print(f"  {p['ratio']:5.1%} ({p['n_hit']}/{p['n_gram']}) {p['when']} "
                  f"{p['name']}: {p['text']}")


if __name__ == "__main__":
    main()
