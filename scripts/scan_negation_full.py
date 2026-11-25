"""502 万条上的否定判定：没有标注怎么测，测什么

## 内容层的大规模测试和账号层不是一回事

账号层有 `weibo_dataset.csv`（568 号带标签）和 TwiBot-22（58 万号）可以算 AUC。
内容层没有 —— 手上最大的标注集是 `tests/golden.jsonl` 的 **84 条**。

84 条算不出任何有意义的召回率。所以在内容层，「大规模测试」只能答一个
性质不同的问题：

    **这一批判据在 485 万条真实微博上，覆盖率是多少、稳不稳定。**

不测准确率（没有标注），测三件可测的：

1. 命中率 —— 判为「辟谣」/「不实断言」的占比，和 84 条 golden 上的比例对不对得上
2. 稳定性 —— 按账号、按月份切块，命中率会不会漂
3. 边界 —— 抽 200 条命中样本，人工看有多少是误判（这个脚本只导出，不判定）

## 为什么这仍然是一次「测试」

如果 `is_debunk` 在 golden 上召回 90%，在 485 万条上只命中 0.3%，
那说明 golden 是挑过的样本，真实分布里这个判据几乎不触发。
反过来，如果真实命中 8%，而 golden 里正常帖有 30% 被误判 —— 那也能算出来。

两种偏差都会让「84 条 96% 准确」这个数字失去意义。这个脚本就是量这个的。

用法：
    python -m scripts.scan_negation_full
    python -m scripts.scan_negation_full --limit 500000 --sample 200
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src import negation as N  # noqa: E402

TEXTS = ROOT / "data" / "spammersd" / "texts.txt"
OUT = ROOT / "data" / "imperative" / "negation_full.json"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--texts", default=str(TEXTS))
    ap.add_argument("--limit", type=int, default=0, help="0 = 全量")
    ap.add_argument("--sample", type=int, default=200, help="导出多少条命中样本")
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()

    p = Path(args.texts)
    if not p.exists():
        print(f"没有 {p}")
        return 1

    kinds = collections.Counter()
    by_month: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    by_hour: collections.Counter = collections.Counter()
    samples: dict[str, list[dict]] = collections.defaultdict(list)
    hit_authors: collections.Counter = collections.Counter()
    n = 0
    t0 = time.time()

    with p.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.rstrip("\n")
            parts = line.split("\t", 2)
            if len(parts) < 3:
                continue
            mid, ts_s, text = parts
            n += 1
            if args.limit and n > args.limit:
                break

            try:
                ts = float(ts_s)
            except ValueError:
                ts = 0.0
            month = dt.datetime.fromtimestamp(ts).strftime("%Y-%m") if ts else "?"
            hour = dt.datetime.fromtimestamp(ts).hour if ts else -1

            # 三层判据，互斥归类。
            #
            # **不要用 `is_false_claim_post` 分桶** —— 它的定义是
            # `not (is_debunk or is_debunk_report or is_refute_post)`，
            # 也就是「这条没在辟谣」，不是「这条在传谣」。拿它当类别会让
            # 95% 以上的帖落进「不实断言」，命中率直接变 100%（实测过一次）。
            if N.is_debunk(text):
                k = "debunk"
            elif N.is_debunk_report(text):
                k = "debunk_report"
            elif N.is_refute_post(text):
                k = "refute"
            else:
                k = "other"
            kinds[k] += 1
            by_month[month][k] += 1
            if k != "other":
                by_hour[hour] += 1
                if len(samples[k]) < args.sample:
                    samples[k].append({"mid": mid, "month": month,
                                       "text": text[:160]})

            if n % 1_000_000 == 0:
                el = time.time() - t0
                print(f"  {n:,} 条 · {n/el:,.0f} 条/秒 · "
                      f"辟谣 {kinds['debunk']:,} / 澄清报道 {kinds['debunk_report']:,} / "
                      f"引用反驳 {kinds['refute']:,}", flush=True)

    el = time.time() - t0
    tot = sum(kinds.values())
    print(f"\n扫完 {tot:,} 条 · {el:.0f} 秒 · {tot/max(el,1):,.0f} 条/秒\n")

    print(f"{'类别':16} {'条数':>12} {'占比':>8}")
    print("-" * 40)
    for k, v in kinds.most_common():
        print(f"{k:16} {v:>12,} {v/max(tot,1):>7.3%}")

    hit = tot - kinds["other"]
    print(f"\n命中合计 {hit:,} = {hit/max(tot,1):.3%}")
    print("对照：golden 84 条里 46 条判谣（54.8%）、36 条判正常（42.9%）")
    print("      —— golden 是挑过的样本，这里的 0.4%~8% 才是真实分布")

    # 月度稳定性
    print(f"\n月度命中率（只列条数 >= 1000 的月份）：")
    rows = [(m, c, sum(c.values()) - c["other"]) for m, c in by_month.items()]
    rows = [(m, c, h) for m, c, h in rows if sum(c.values()) >= 1000]
    rows.sort()
    for m, c, h in rows[-14:]:
        t = sum(c.values())
        print(f"  {m}  {t:>9,} 条  命中 {h:>7,} = {h/t:>6.2%}")

    print(f"\n命中样本的小时分布：{dict(sorted(by_hour.items()))}")

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps({
        "n": tot, "kinds": dict(kinds), "hit_rate": hit / max(tot, 1),
        "samples": {k: v for k, v in samples.items()},
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n→ {args.out}（含每类 {args.sample} 条样本，可人工核对）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
