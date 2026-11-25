"""流量互补：一个话题涨的时候，另一个是不是在跌

## 判据来源（宇宙之王，`起底水军黑产，如何「肉眼」识别水军？`）

    「热度上涨下降都是孤峰和断崖，也就是水军下场和撤出的时间节点」
    「某个话题热度飙升时，必然会有某个话题热度骤降，这些流量几乎是互补的」

## 这份语料的时间结构（决定了怎么做）

`data/corpus/posts.jsonl` 不是全站流水，而是**按话题反复采集的快照**：

    10,016 条帖 · 229 个话题 · 64 个采集时点 · 跨度约 161 分钟
    每个热门话题有 21~24 个时点

所以时间轴要用 `collected_at`（采集时刻），不是 `created_at`（发帖时刻）。
每个时点里，某话题的帖数 ÷ 该时点总帖数 = **这一轮采样里它占的份额**。
份额序列天然去掉大盘（采集密度变化不影响比值）。

## 两个必须防的坑

**坑一：大盘趋势会让一切正相关。** 用份额不用绝对量。

**坑二：稀疏。** 229 个话题里大部分在大部分时点是 0。相关系数在稀疏序列上
会被零值主导。所以只在「两边都非零」的时点上算，且要求共同非零时点 >= N。

## 判据能不能用

如果负相关对不比随机对照多，这条判据在这份数据上就不成立。

用法：
    python -m scripts.probe_traffic_tradeoff
    python -m scripts.probe_traffic_tradeoff --min-posts 60 --min-shared 6
"""
from __future__ import annotations

import argparse
import collections
import json
import math
import random
import statistics as st
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

CORPUS = ROOT / "data" / "corpus" / "posts.jsonl"
OUT = ROOT / "data" / "corpus" / "traffic_tradeoff.json"

MIN_TOPIC_POSTS = 30      # 话题至少这么多条才参与
MIN_SHARED_TICK = 6       # 两条序列共同非零的时点数
NEG_R = -0.10             # 算作「负相关」的门槛


def load(path: Path) -> tuple[dict[str, collections.Counter], collections.Counter]:
    """返回 (话题 -> {时点: 帖数}, 时点 -> 总帖数)"""
    by_topic: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    per_tick: collections.Counter = collections.Counter()
    if not path.exists():
        return {}, per_tick
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            c = r.get("collected_at")
            t = r.get("topic")
            if not isinstance(c, (int, float)) or c <= 0 or not t:
                continue
            tick = int(c // 60)
            per_tick[tick] += 1
            by_topic[t][tick] += 1
    return by_topic, per_tick


def shares(by_topic: dict[str, collections.Counter],
           per_tick: collections.Counter, min_posts: int) -> dict[str, dict[int, float]]:
    """话题 -> {时点: 该时点份额}"""
    out: dict[str, dict[int, float]] = {}
    for t, c in by_topic.items():
        if sum(c.values()) < min_posts:
            continue
        out[t] = {k: n / max(per_tick[k], 1) for k, n in c.items()}
    return out


def pearson(a: dict[int, float], b: dict[int, float]) -> tuple[float, int]:
    keys = [k for k in a if k in b]
    if len(keys) < 3:
        return 0.0, 0
    xs = [a[k] for k in keys]
    ys = [b[k] for k in keys]
    n = len(keys)
    mx, my = sum(xs) / n, sum(ys) / n
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    dx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    dy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if dx == 0 or dy == 0:
        return 0.0, n
    return num / (dx * dy), n


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", default=str(CORPUS))
    ap.add_argument("--min-posts", type=int, default=MIN_TOPIC_POSTS)
    ap.add_argument("--min-shared", type=int, default=MIN_SHARED_TICK)
    ap.add_argument("--top", type=int, default=15)
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()

    by_topic, per_tick = load(Path(args.corpus))
    n_posts = sum(per_tick.values())
    ticks = sorted(per_tick)
    span = (ticks[-1] - ticks[0]) if len(ticks) > 1 else 0
    print(f"语料 {n_posts:,} 条 · {len(by_topic)} 个话题 · "
          f"{len(ticks)} 个采集时点 · 跨度 {span} 分钟")
    if not n_posts:
        return 1

    ss = shares(by_topic, per_tick, args.min_posts)
    print(f"参与比对的话题 {len(ss)} 个（阈值 ≥{args.min_posts} 条）")
    if len(ss) < 3:
        print("话题太少，无法比对")
        return 0

    names = list(ss)
    pairs = []
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            shared = len(set(ss[a]) & set(ss[b]))
            if shared < args.min_shared:
                continue
            r, n = pearson(ss[a], ss[b])
            pairs.append((r, a, b, n))

    if not pairs:
        print(f"没有一对满足「共同非零 ≥{args.min_shared} 个时点」")
        print("每话题的时点数：", {t: len(ss[t]) for t in names[:5]})
        return 0

    pairs.sort()
    rs = [p[0] for p in pairs]
    print(f"\n可比对 {len(pairs):,} 对")
    med = st.median(rs)
    p10 = sorted(rs)[int(len(rs) * 0.1)]
    p90 = sorted(rs)[int(len(rs) * 0.9)]
    print(f"相关系数  中位 {med:+.3f}  p10 {p10:+.3f}  p90 {p90:+.3f}  min {rs[0]:+.3f}")
    neg = sum(1 for r in rs if r <= NEG_R)
    print(f"r <= {NEG_R:+.2f} 的对：{neg} / {len(rs)} = {neg/len(rs):.1%}")

    # 随机对照：随机取两个话题（允许重复抽样），但保证同样满足共同非零门槛
    rnd: list[float] = []
    tries = 0
    while len(rnd) < min(3000, len(pairs) * 3) and tries < 200_000:
        tries += 1
        a, b = random.sample(names, 2)
        if len(set(ss[a]) & set(ss[b])) < args.min_shared:
            continue
        r, _ = pearson(ss[a], ss[b])
        rnd.append(r)
    if rnd:
        rnd.sort()
        nr = sum(1 for x in rnd if x <= NEG_R)
        print(f"随机对照  n={len(rnd):,}  中位 {st.median(rnd):+.3f}  "
              f"r<={NEG_R:+.2f} 占 {nr/len(rnd):.1%}")

    print(f"\n最负的 {args.top} 对：")
    for r, a, b, n in pairs[:args.top]:
        print(f"  {r:+.3f}  {a[:20]:20} ↔ {b[:20]:20}  共同 {n} 时点")

    Path(args.out).write_text(json.dumps({
        "n_posts": n_posts, "n_topics": len(ss), "n_ticks": len(ticks),
        "span_min": span, "n_pairs": len(pairs), "median_r": med,
        "pairs": [{"r": r, "a": a, "b": b, "n": n} for r, a, b, n in pairs[:300]],
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n→ {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
