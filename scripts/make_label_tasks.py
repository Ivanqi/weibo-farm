"""把「断言级」标注改造成「帖级」标注：551 条任务，每条问一个真正未知的问题

## 为什么换题目

原来的 `--file pairs` 标的是 132 条**断言**（`claim`）。这些断言来自
`data/factlib/facts.json` 和 `@止谣君` 的辟谣帖 —— 全部是**已经被官方辟谣平台
判定为假的说法**。

所以「这条断言是不是谣言」的答案是**事先已知**的：全是。上一次标注得到
`rumor 132 / normal 0`，不是标注者连按，是题目本身决定的 —— 131 条全对，
零信息量。

## 真正未知的是什么

同一条断言底下挂着两类帖：

```
132 条断言
  ├─ 传谣帖  202 条（去重后 179 条）
  └─ 辟谣帖  527 条（去重后 372 条）
```

`scripts/pair_sources.py` 用 4-gram 重叠（阈值 0.15）把帖和断言配起来。
**重叠够不等于真的在传/在辟**：

```
断言：多地-32℃，一天内温差近50℃？实为iPhone数据异常
帖  ：@大皖新闻  转68 赞134
      #iPhone天气Bug一键速冻全国##苹果客服回应天气数据异常# 11月4日凌晨，iPhone天气下周五出现温差冲上热搜
```

大皖新闻在**报道这件事**，标题还带「客服回应」——它算传谣吗？不一定。
但重叠够了，就被算进来了。**这类边界正是需要人看的地方。**

## 五个标签

| 键 | 标签 | 含义 |
|---|---|---|
| 1 | `spread` | **在传**：把这个说法当成事实陈述出来 |
| 2 | `debunk` | **在辟**：指出这个说法是假的/已被回应 |
| 3 | `mention` | **只提到**：报道、评论、玩梗，既不肯定也不否定 |
| 4 | `unrelated` | **无关**：重叠是巧合，说的不是同一件事 |
| 5 | `unsure` | 拿不准（比猜错好） |

**`mention` 是关键一档。** 二分类（传/不传）会把「媒体报道」和「营销号搬运」
压成同一个标签，而这两者在真实监控里要区别对待 —— 前者是信源，后者是噪声。

## 判断只看正文，不看标签预设

工具里会显示「这条帖原本被分到 rumor 侧还是 debunk 侧」，**那是配对算法的猜想，
不是答案**。179 条 rumor 侧的帖里，会有相当一部分其实是 `mention`。

用法：
    python -m scripts.make_label_tasks          # 生成 data/labels/tasks_posts.jsonl
    python -m scripts.label_posts               # 开始标
    python -m scripts.label_posts --stat        # 看分布 + 节奏
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

PAIRS = ROOT / "data" / "source_pair" / "pairs.jsonl"
# 多文件合并：v3 是 133 条人工断言搜出来的，auto 是 723 条自动抽取的断言
# 搜出来的。两个池子的帖几乎不重叠（v3 239 帖 / auto 1045 帖 / 合并去重 1,143 帖）。
PAIR_SETS = ("pairs_v3.jsonl", "pairs_auto.jsonl")
OUT = ROOT / "data" / "labels" / "tasks_posts.jsonl"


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


def build(max_n: int = 0) -> list[dict]:
    """断言 × 帖 展开成帖级任务，按 mid 去重。

    一条帖可能挂在多条断言下（26 条这样）。保留全部 `claim`，
    但任务只出一次 —— 否则同一段文字要标三四遍。
    """
    rows: list[dict] = []
    for name in PAIR_SETS:
        f = PAIRS.parent / name
        if f.exists():
            got = load_jsonl(f)
            print(f"[load] {name}: {len(got)} 条断言 · "
                  f"{sum(1 for r in got if r.get('rumor') and r.get('debunk'))} 条成对")
            rows += got
    claims = {r["id"]: r.get("claim", "") for r in rows}
    seen: dict[str, dict] = {}

    for r in rows:
        for side in ("rumor", "debunk"):
            for p in (r.get(side) or []):
                mid = str(p.get("mid") or "")
                text = str(p.get("text") or "").strip()
                if not mid or len(text) < 10:
                    continue
                if mid in seen:
                    seen[mid]["claims"].append(r["id"])
                    continue
                seen[mid] = {
                    "mid": mid,
                    "text": text,
                    "name": p.get("name", ""),
                    "uid": p.get("uid", ""),
                    "when": p.get("ts", ""),
                    "reposts": p.get("reposts", 0),
                    "likes": p.get("likes", 0),
                    "side": side,                 # 配对算法的猜想，不是答案
                    "claims": [r["id"]],
                    "claim": claims.get(r["id"], ""),
                }

    # 按「更有信息量」排序：正文长的先（短的往往只剩一个话题标签）
    out = sorted(seen.values(), key=lambda x: -len(x["text"]))
    if max_n:
        out = out[:max_n]
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--max", type=int, default=0, help="最多出多少条（0 = 全部）")
    ap.add_argument("--side", choices=["all", "rumor", "debunk"], default="all",
                    help="只出某一侧。rumor 侧是精确率问题所在，先标它")
    ap.add_argument("--shuffle", action="store_true",
                    help="打散顺序，别让同一断言的帖挤在一起（会看出算法偏好）")
    args = ap.parse_args(argv)

    rows = build()
    if args.side != "all":
        rows = [r for r in rows if r["side"] == args.side]
    if args.shuffle:
        import random
        random.Random(20261110).shuffle(rows)
    if args.max:
        rows = rows[:args.max]
    p = Path(args.out)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    n_r = sum(1 for r in rows if r["side"] == "rumor")
    print(f"写入 {p} · {len(rows)} 条帖级任务")
    print(f"  配对算法分到 rumor 侧 {n_r} · debunk 侧 {len(rows)-n_r}")
    print(f"  跨多条断言 {sum(1 for r in rows if len(r['claims']) > 1)} 条")
    print(f"\n下一步：python -m scripts.label_posts")
    print(f"标完算分：python -m scripts.score_label_posts")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
