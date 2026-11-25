"""靶子标注 v2：按**句式**采样，不按话题。

## 为什么换采样口径

v1 的 3,393 条来自「6 个狗哨话题 + 随机日常」，训出来的 BIO 三轮就过拟合
（loss 0.058 → 0.011，F1 31.1%）。根因不是正例少，是**句式同构**：

    商家太黑心了              X + 形容词
    这些企业不该担责吗         指示词 + 名词 + 疑问
    有些不理性的粉丝           修饰 + 名词

632 句全是从狗哨帖里挑的，模型记住的是「这几个话题里靶子长什么样」。

## 换什么口径

靶子的本质是**句式**，不是话题。所以从 485 万条里抽「含群体标记的句子」，
不限话题 —— 话题自然就散了：

    these   这些X / 那些X / 某些X / 这类X / 那帮X / 那群X
    plural  X们
    some    有些X / 有的X / 部分X
    de      X的人 / X的网友 / X的粉丝
    shell   你们X / 他们X

每条帖最多取一句（含标记的第一句），按 `#话题#` 分组，每话题封顶 60 条
—— 既保多样性，又不让「肖战」一个话题吃掉两千条。

## 成本

2 万条 × 0.11 秒（8 并发）= 37 分钟 · 约 12 元。
"""
from __future__ import annotations

import json
import os
import random
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

TARGET = 20000
PER_TOPIC = 60
MIN_LEN = 12
MAX_LEN = 220

RE_TOPIC = re.compile(r"#([^#]{2,30})#")
RE_SENT = re.compile(r"[^。！？!?；;\n]{6,200}")
PATTERNS = [
    (re.compile(r"(这些|那些|某些|这类|那类|这种|那种|这帮|那帮|这群|那群)"
                r"[\u4e00-\u9fa5]{2,8}"), "these"),
    (re.compile(r"[\u4e00-\u9fa5]{2,6}们"), "plural"),
    (re.compile(r"(有些|有的|部分)[\u4e00-\u9fa5]{2,8}"), "some"),
    (re.compile(r"[\u4e00-\u9fa5]{2,10}的(?:人|网友|粉丝|博主|家伙)"), "de"),
    (re.compile(r"(你们|他们|她们)[\u4e00-\u9fa5]{2,8}"), "shell"),
]


def sentence_of(body: str) -> str:
    """取第一条含群体标记的句子。"""
    for s in RE_SENT.findall(body):
        s = s.strip()
        if not (MIN_LEN <= len(s) <= MAX_LEN):
            continue
        if any(p.search(s) for p, _ in PATTERNS):
            return s
    return ""


def why_of(s: str) -> str:
    hits = [k for p, k in PATTERNS if p.search(s)]
    return hits[0] if hits else ""


def main():
    rng = random.Random(20261112)
    per_topic: dict[str, int] = {}
    seen: set[str] = set()
    out: list[dict] = []
    n = 0
    with open("data/spammersd/texts.txt", encoding="utf-8", errors="ignore") as f:
        for line in f:
            n += 1
            parts = line.rstrip("\n").split("\t", 2)
            if len(parts) < 3:
                continue
            mid, _ts, body = parts
            s = sentence_of(body)
            if not s or s in seen:
                continue
            topics = RE_TOPIC.findall(body)
            key = topics[0] if topics else "（无话题）"
            if per_topic.get(key, 0) >= PER_TOPIC:
                continue
            seen.add(s)
            per_topic[key] = per_topic.get(key, 0) + 1
            out.append({"mid": mid, "text": s, "topic": key, "why": why_of(s)})
            if len(out) >= TARGET:
                break
    rng.shuffle(out)
    os.makedirs("data/target", exist_ok=True)
    with open("data/target/tasks2.jsonl", "w", encoding="utf-8") as f:
        for r in out:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"扫 {n} 条 → 抽 {len(out)} 条 · {len(per_topic)} 个话题")
    from collections import Counter
    print("句式：", Counter(r["why"] for r in out).most_common())
    print("话题 top12：", Counter(r["topic"] for r in out).most_common(12))
    print("长度：", min(len(r["text"]) for r in out), "~", max(len(r["text"]) for r in out))


if __name__ == "__main__":
    main()
