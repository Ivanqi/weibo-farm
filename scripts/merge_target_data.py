"""合并两批靶子标注。

## 为什么值得合

    llm.jsonl    3,383 条 · 6 个话题   · 正例 18.7%（632 个）
    llm2.jsonl  20,000 条 · 14,496 话题 · 正例 14.8%（2,878 个）

前者的正例密度高 26%，合并后白捡 632 个正例 —— 按 llm2 的密度折算等于 4,300 条。

## 两个坑

1. **v1 没有 `topic` 字段**。按话题切分时它会全落进同一个桶，如果那个桶
   落在验证集，等于验证集里塞了 3,383 条训练集的近邻。修法是给它标
   `topic = "__v1__"`，切分时强制留在训练集。

2. **重合**。两批都从 `texts.txt` 抽，可能有交集。按 `text` 的 60 字头去重。
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts.llm_target import load_jsonl

SRC = ("data/target/llm.jsonl", "data/target/llm2.jsonl")
OUT = "data/target/merged.jsonl"


def key_of(r: dict) -> str:
    return (r.get("text") or "")[:60]


def main():
    seen: set[str] = set()
    rows: list[dict] = []
    dup = 0
    for path in SRC:
        for r in load_jsonl(path):
            t = (r.get("text") or "").strip()
            if len(t) < 6:
                continue
            k = key_of(r)
            if k in seen:
                dup += 1
                continue
            seen.add(k)
            r = dict(r)
            if not r.get("topic"):
                r["topic"] = "__v1__"      # 强制留在训练集，见 docstring
            rows.append(r)
    import json
    with open(OUT, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    pos = sum(1 for r in rows if r.get("targets"))
    print(f"合并 {len(rows)} 条（去重 {dup}）· 有靶子 {pos} ({pos/len(rows):.1%}) → {OUT}")


if __name__ == "__main__":
    main()
