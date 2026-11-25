"""帖级标注算分：配对算法（4-gram 重叠 ≥0.15）在人眼面前对多少

## 它算的不是「引擎准确率」，是「配对算法准确率」

`scripts/pair_sources.py` 把帖和断言配起来靠一个假设：

    「正文与断言 4-gram 重叠 ≥ 0.15」→ 这条帖在谈这个说法

这个假设在「是不是在传/在辟」上**没有被验证过**。实测里出现过：

```
断言：多地-32℃，一天内温差近50℃？实为iPhone数据异常
帖  ：@大皖新闻  #iPhone天气Bug一键速冻全国# 11月4日凌晨，iPhone天气下周五出现温差冲上热搜
```

重叠 0.2+，但大皖新闻在**报道**，不是在传谣。

这个脚本把 551 条人眼标签和配对算法的 `side` 对起来，给出：

1. **`side == spread/debunk` 的命中率**：算法猜「这条在传」，人眼同意多少
2. **`mention` 的比例**：多少帖只是提到，被强行分进了两侧
3. **假阳性样本**：算法说 rumor 侧、人眼说 mention 的，逐条列出

## 为什么这件事重要

`pairs.jsonl` 里的 49 对「传谣帖 ↔ 辟谣帖」是 `dispute.py`、`content_layer`、
`triad` 这一串判据的输入。**如果 40% 的「传谣帖」其实是媒体报道，那
`dispute` 那个 61%（30/49）的召回率是在错的分母上算的。**

用法：
    python -m scripts.score_label_posts
    python -m scripts.score_label_posts --show 20
"""
from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

TASKS = ROOT / "data" / "labels" / "tasks_posts.jsonl"
LABELS = ROOT / "data" / "labels" / "posts.jsonl"
OUT = ROOT / "data" / "labels" / "post_scoring.json"

SPREAD, DEBUNK, MENTION = "spread", "debunk", "mention"


def load_jsonl(p: Path) -> list[dict]:
    if not p.exists():
        return []
    out = []
    with p.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--show", type=int, default=10, help="列几条假阳性")
    args = ap.parse_args(argv)

    tasks = {r["mid"]: r for r in load_jsonl(TASKS)}
    labs = {}
    for r in load_jsonl(LABELS):          # 同一 mid 多条时以最后一条为准
        if r.get("key"):
            labs[r["key"]] = r.get("label")

    if not labs:
        print("还没标。先跑：python -m scripts.label_posts")
        return 0

    print(f"任务 {len(tasks)} 条 · 已标 {len(labs)} 条 "
          f"({len(labs)/max(len(tasks),1):.1%})")

    dist = collections.Counter(labs.values())
    print("\n人眼标签分布：")
    for k, n in dist.most_common():
        print(f"  {k:10} {n:5}  {n/max(len(labs),1):.1%}")

    # 只看两边都有的
    both = [(tasks[k], labs[k]) for k in labs if k in tasks]
    skipped = len(labs) - len(both)
    if skipped:
        print(f"\n（{skipped} 条 key 不在任务表里，已跳过）")

    # ---- 配对算法在 rumor 侧的表现
    rumor_side = [(t, l) for t, l in both if t.get("side") == "rumor"]
    debunk_side = [(t, l) for t, l in both if t.get("side") == "debunk"]

    print("\n=== 配对算法分到 rumor 侧 ===")
    if rumor_side:
        c = collections.Counter(l for _, l in rumor_side)
        for k, n in c.most_common():
            print(f"  {k:10} {n:5}  {n/len(rumor_side):.1%}")
        tp = sum(1 for _, l in rumor_side if l == SPREAD)
        print(f"  → 人眼确认在传 {tp}/{len(rumor_side)} = {tp/len(rumor_side):.1%}")
        print(f"    其中其实是「只提到」 {c[MENTION]}/{len(rumor_side)} = "
              f"{c[MENTION]/len(rumor_side):.1%}")

    print("\n=== 配对算法分到 debunk 侧 ===")
    if debunk_side:
        c = collections.Counter(l for _, l in debunk_side)
        for k, n in c.most_common():
            print(f"  {k:10} {n:5}  {n/len(debunk_side):.1%}")
        tp = sum(1 for _, l in debunk_side if l == DEBUNK)
        print(f"  → 人眼确认在辟 {tp}/{len(debunk_side)} = {tp/len(debunk_side):.1%}")

    # ---- 假阳性
    fps = [(t, l) for t, l in rumor_side if l != SPREAD]
    if fps:
        print(f"\n=== rumor 侧里不是「在传」的 {len(fps)} 条（前 {args.show}）===")
        for t, l in fps[:args.show]:
            print(f"\n  [{l}] @{t.get('name','?')}")
            print(f"     说法：{str(t.get('claim',''))[:80]}")
            print(f"     正文：{str(t.get('text',''))[:130]}")

    # ---- 汇总
    if rumor_side and debunk_side:
        prec_r = sum(1 for _, l in rumor_side if l == SPREAD) / len(rumor_side)
        prec_d = sum(1 for _, l in debunk_side if l == DEBUNK) / len(debunk_side)
        mention_all = sum(1 for _, l in both if l == MENTION) / len(both)
        print("\n=== 结论 ===")
        print(f"  配对算法 rumor 侧精确率 {prec_r:.1%}")
        print(f"  配对算法 debunk 侧精确率 {prec_d:.1%}")
        print(f"  全体里「只提到」占 {mention_all:.1%}")
        print(f"\n  这批数字直接决定 `pair_sources` 产出的 49 对能不能当分母用。")

        OUT.write_text(json.dumps({
            "n_tasks": len(tasks), "n_labeled": len(labs),
            "dist": dict(dist),
            "rumor_side_precision": round(prec_r, 4),
            "debunk_side_precision": round(prec_d, 4),
            "mention_share": round(mention_all, 4),
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"  写入 {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
