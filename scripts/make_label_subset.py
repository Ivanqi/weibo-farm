"""从标注池里按统计需要抽一个子集，别一条条标 3,000 条。

## 为什么可以抽

`rumor` 侧现在 n=445、精确率 0.488，95% 置信区间 **±4.64%**。
置信区间只跟 n 有关（`±1.96·sqrt(p(1-p)/n)`），所以要收紧它，
**只需要补若干条，不需要把池子标完**：

```
n=445  ±4.64%   ← 现在
n=745  ±3.59%
n=1045 ±3.03%
n=1300 ±2.72%
n=2181 ±2.10%   ← 全标完（3,000 条池子里 rumor 侧的上限）
```

按 15 秒/条估：300 条 ≈ 1 小时，600 条 ≈ 2 小时，855 条 ≈ 3.5 小时。

## 分层规则

池子已经自然分层了：

```
('rumor',  有断言)  446    ← 已经全标完（这就是那 445 条）
('rumor',  无断言) 1735    ← 唯一还能扩 rumor 侧的地方
('debunk', 有断言)  595
('mention',有断言)  208
```

`pair:rumor` 那 446 条一条不剩地标过了 —— **想扩 rumor 样本，只能从这 1,735 条里抽。**

所以本工具按侧先定配额，再在每侧内部随机抽（固定种子，两次生成同一个子集）。

用法：
    python -m scripts.make_label_subset --n 300      # 快档，约 1 小时
    python -m scripts.make_label_subset --n 600      # 标准，约 2 小时
    python -m scripts.make_label_subset --n 855      # 到位，±2.7%
    python -m scripts.make_label_subset --stat       # 看现在离目标差多少
"""
from __future__ import annotations

import argparse
import collections
import json
import math
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
POOL = ROOT / "data/labels/pool.jsonl"
LABELS = ROOT / "data/labels/posts.jsonl"
OUT = ROOT / "data/labels/pool_small.jsonl"

# 目标：两侧都到 ±3% 附近。rumor 侧是短板（0.488 靠近 0.5，方差最大），优先补它。
P_RUMOR = 0.488
P_DEBUNK = 0.761


def load(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    with path.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return out


def ci(n: int, p: float) -> float:
    if n <= 0:
        return 1.0
    return 1.96 * math.sqrt(p * (1 - p) / n)


def stat() -> None:
    pool = load(POOL)
    done = {r["key"] for r in load(LABELS) if r.get("key")}
    have = collections.Counter()
    for r in pool:
        if r["mid"] in done:
            have[r["side"]] += 1
    print(f"池子 {len(pool)} · 已标（池内）{sum(have.values())} · 待标 {len(pool) - sum(have.values())}")
    for side, p in (("rumor", P_RUMOR), ("debunk", P_DEBUNK)):
        n = have[side]
        left = sum(1 for r in pool if r["side"] == side and r["mid"] not in done)
        print(f"\n  {side}:  已标 {n}（±{ci(n,p)*100:.2f}%）· 池里还剩 {left}")
        for target in (745, 1045, 1300):
            if n < target <= n + left:
                print(f"         补到 {target} 条（再标 {target - n}）→ "
                      f"±{ci(target,p)*100:.2f}%")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=300, help="一共标多少条")
    ap.add_argument("--rumor-share", type=float, default=0.75,
                    help="其中 rumor 侧占比（默认 0.75，因为那是短板）")
    ap.add_argument("--seed", type=int, default=20261110)
    ap.add_argument("--pool", default=str(POOL))
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--stat", action="store_true")
    args = ap.parse_args(argv)

    if args.stat:
        stat()
        return 0

    pool = load(Path(args.pool))
    done = {r["key"] for r in load(LABELS) if r.get("key")}
    todo = [r for r in pool if r["mid"] not in done]
    if not todo:
        print("池子已标完。")
        return 0

    # 分侧配额。某一侧不够就把它剩下的全收，缺口挪给另一侧。
    want_rumor = int(round(args.n * args.rumor_share))
    want_other = args.n - want_rumor
    rumor = [r for r in todo if r["side"] == "rumor"]
    other = [r for r in todo if r["side"] != "rumor"]

    rng = random.Random(args.seed)
    rng.shuffle(rumor)
    rng.shuffle(other)

    take_r = min(want_rumor, len(rumor))
    take_o = min(args.n - take_r, len(other))
    if take_o < want_other:                       # rumor 不够，补到 other
        take_o = min(args.n - take_r, len(other))

    picked = rumor[:take_r] + other[:take_o]
    picked.sort(key=lambda r: -len(r.get("text") or ""))   # 长的先标，别让累活留到最后

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as f:
        for r in picked:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    have = collections.Counter()
    for r in pool:
        if r["mid"] in done:
            have[r["side"]] += 1
    got = collections.Counter(r["side"] for r in picked)

    print(f"抽了 {len(picked)} 条 → {out}")
    print("  本次：", dict(got))
    print("  标完后：", {s: f"{have[s]+got[s]} (±{ci(have[s]+got[s], P_RUMOR if s=='rumor' else P_DEBUNK)*100:.2f}%)"
                        for s in ("rumor", "debunk")})
    print(f"\n按 15 秒/条估：约 {len(picked)*15/60:.0f} 分钟")
    print(f'开始标：bash "D:/代码/talk/weibo-farm/标注.sh" --tasks {out.relative_to(ROOT).as_posix()}')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
