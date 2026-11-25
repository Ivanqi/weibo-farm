"""给标注池打弱标签：只标「判据能自证」的那部分，其余丢弃。

## 为什么不再人工标那 1,735 条

抽 8 条 `zyj_rt` / `debunker_rt` 看，形状是这样的：

```
[debunker_rt] 央视一套  #长期久坐会增加患血栓风险#【血栓"不挑年龄"#血栓只找老年人是误区#】
[debunker_rt] 北京时间  【京锐评｜#后备箱装十箱矿泉水被罚是谣言#】…网传处罚…
[zyj_rt] 财入门      中国石化上半年营收1.44万亿元，净利润256.27亿元。
[zyj_rt] 西溪历史    1944年衡阳保卫战真实录像，1.7万守军杀伤日军7万人…
[zyj_rt] 张如__      20世纪二三十年代…纪德应苏联作家协会之邀访问苏联…
```

**包罗万象**：有辟谣通报、有科普、有财报、有历史视频、有事件叙述、有书评。
「这条帖在传还是在辟」这个问题对它们**没有定义** —— 没有参照的说法，
判断全靠主观。硬标只会把评估带偏。

## 所以：弱标签 + 弃标

四条判据各自能自证（用的是已经过测试的模块），命中的打标并记下理由：

```
is_debunk / is_debunk_report / is_refute_post  → debunk
is_mention（机构号 + 报道动词）                  → mention
fact_flip（与断言矛盾）/ stale_ref               → spread
其余                                            → 丢弃（标签留空，不猜）
```

**弃标不是偷懒**：`unrelated` 和 `spread` 在没有参照说法时无法区分，
硬分出来的标签会让精确率虚高或虚低，比不标更坏。

## 产出

`data/labels/weak.jsonl`：`{key, label, why, conf}`，`conf` 只有两档
（`high` = 结构判据命中；`medium` = 只有关键词）。

用法：
    python -m scripts.weak_label --stat
    python -m scripts.weak_label --pool data/labels/pool.jsonl --out data/labels/weak.jsonl
"""
from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import negation as N                                    # noqa: E402
from src.negation import is_mention                              # noqa: E402

POOL = ROOT / "data/labels/pool.jsonl"
OUT = ROOT / "data/labels/weak.jsonl"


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


def label_one(r: dict) -> tuple[str, str, str]:
    """-> (标签, why, conf)。标签为空串 = 弃标。"""
    text = str(r.get("text") or "")
    if len(text) < 8:
        return "", "too_short", ""

    # 一、结构判据：否定 + 引文，或引文在前否定在后
    if N.is_debunk(text):
        return "debunk", "is_debunk", "high"
    if N.is_debunk_report(text):
        return "debunk", "is_debunk_report", "high"
    if N.is_refute_post(text):
        return "debunk", "is_refute_post", "high"

    # 二、机构号 + 报道动词 = 通报/转述，不站边
    vt = str(r.get("verified_type") or r.get("vt") or "")
    if is_mention(text, vt):
        return "mention", "is_mention", "high"

    # 三、与断言矛盾 = 它在传一个被推翻的说法
    claim = str(r.get("claim") or "").strip()
    if claim:
        flip = N.fact_flip(text, claim)
        if flip:
            return "spread", f"fact_flip:{flip}", "high"

    # 四、弱信号：有传谣话术但没有否定 —— 只能给 medium
    if N.is_false_claim_post(text):
        if N.RE_HEDGE.search(text) if hasattr(N, "RE_HEDGE") else False:
            return "spread", "hedge_only", "medium"

    return "", "no_signal", ""


def stat(path: Path) -> None:
    rows = load(path)
    if not rows:
        print(f"没有 {path}")
        return
    d = collections.Counter(r.get("label") or "(弃标)" for r in rows)
    w = collections.Counter(r.get("why") or "?" for r in rows)
    tot = len(rows)
    print(f"{tot} 条")
    for k, n in d.most_common():
        print(f"  {k:10} {n:5}  {n/tot:.1%}")
    print("\n理由：")
    for k, n in w.most_common(10):
        print(f"  {k:22} {n:5}")
    conf = collections.Counter(r.get("conf") or "-" for r in rows)
    print("\n置信度：", dict(conf))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pool", default=str(POOL))
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--stat", action="store_true")
    args = ap.parse_args(argv)

    if args.stat:
        stat(Path(args.out))
        return 0

    pool = load(Path(args.pool))
    if not pool:
        print(f"没有 {args.pool}")
        return 1

    out_rows = []
    why = collections.Counter()
    for r in pool:
        lab, reason, conf = label_one(r)
        why[reason] += 1
        out_rows.append({"key": r["mid"], "label": lab, "why": reason,
                         "conf": conf, "side": r.get("side"), "src": r.get("src")})

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as f:
        for r in out_rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    labelled = sum(1 for r in out_rows if r["label"])
    print(f"{len(out_rows)} 条 → 打标 {labelled}（{labelled/len(out_rows):.1%}）· "
          f"弃标 {len(out_rows)-labelled}")
    print("  理由：", dict(why.most_common(8)))
    print(f"\n→ {out}")
    print("\n分布：")
    stat(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
