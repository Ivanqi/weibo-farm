"""`RE_CLAIM` 补词的效果与代价：拿 913 条真实标注量一遍。

## 为什么不能直接看 `score_label_posts`

那个脚本读的是 `tasks_posts.jsonl`（445 条 rumor 侧任务），而那一侧的分法是
**旧算法**跑出来的。补词之后：

    is_refute_post 命中更多 → 新跑 pair_sources 时这些帖子会被分到 debunk 侧
                            → 不再出现在 rumor 侧任务表里

所以「rumor 侧精确率」这个数字在补词前后**不会变**，它测的是旧划分。
要测补词效果，必须在**同一批已知标签的帖子**上跑新旧两版判据：

    A. 标成 debunk（550 条）里，`is_refute_post` 从命中几条变到几条  → 收益
    B. 标成 spread（306 条）里，从命中几条变到几条                  → 代价（误报）
    C. 随机热搜语料 9,809 条，整体命中率                             → 泛化误报

**只看 A 不看 B 会得出「补得越多越好」**，所以三个一起量。

用法：
    python -m scripts.probe_claim_verbs
    python -m scripts.probe_claim_verbs --show 8
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import negation as N  # noqa: E402

# 旧动词表（补词前），用于对照
OLD_VERBS = ("称|说|表示|宣布|传出|网传|谣言|据说|声称|爆料|消息|报道|流传|疯传")
NEW_VERBS = OLD_VERBS + "|扯|提|喊|挂|吹|叫|讲|传|编|造|冒|抬|嚷|忽悠"

RE_OLD = re.compile(
    r"(?:" + OLD_VERBS + r")"
    r"[^。！？\n]{0,40}?[“\"「]([^”\"」]{8,120})[”\"」]")
RE_NEW = re.compile(
    r"(?:" + NEW_VERBS + r")"
    r"[^。！？\n]{0,40}?[“\"「]([^”\"」]{8,120})[”\"」]")

# 补进去的 14 个新词，逐个算「单独靠它命中」的贡献
ADDED = ["扯", "提", "喊", "挂", "吹", "叫", "讲", "传", "编", "造", "冒", "抬", "嚷", "忽悠"]


def load_posts() -> list[dict]:
    """把 913 条标注对上原文。"""
    labels = {}
    lp = ROOT / "data" / "labels" / "posts.jsonl"
    with lp.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            labels[str(r.get("key"))] = r.get("label")

    out: list[dict] = []
    seen: set[str] = set()
    for name in ("tasks_posts_all.jsonl", "tasks_posts.jsonl"):
        p = ROOT / "data" / "labels" / name
        if not p.exists():
            continue
        with p.open(encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except json.JSONDecodeError:
                    continue
                mid = str(r.get("mid") or r.get("key") or "")
                if not mid or mid in seen:
                    continue
                lab = labels.get(mid)
                if not lab:
                    continue
                seen.add(mid)
                out.append({"mid": mid, "label": lab,
                            "text": r.get("text") or "",
                            "name": r.get("name") or ""})
    return out


def body_of(text: str) -> str:
    """和 `is_refute_post` 一致：剥转发链、截前 500 字。"""
    return N.RE_CHAIN_TAIL.sub("", (text or "")[:500])


def hit(pat: re.Pattern, text: str) -> bool:
    b = body_of(text)
    return bool(pat.search(b) and N.RE_REFUTE.search(b))


def report_group(posts: list[dict], label: str) -> None:
    rows = [p for p in posts if p["label"] == label]
    if not rows:
        return
    old_n = sum(1 for p in rows if hit(RE_OLD, p["text"]))
    new_n = sum(1 for p in rows if hit(RE_NEW, p["text"]))
    print(f"\n  {label:10} n={len(rows):>4}   旧 {old_n:>3} ({old_n/len(rows):5.1%})"
          f"   新 {new_n:>3} ({new_n/len(rows):5.1%})   净增 {new_n-old_n:+d}")
    gained = [p for p in rows if hit(RE_NEW, p["text"]) and not hit(RE_OLD, p["text"])]
    lost = [p for p in rows if hit(RE_OLD, p["text"]) and not hit(RE_NEW, p["text"])]
    if lost:
        print(f"     ⚠ 丢了 {len(lost)} 条（不该发生，新表是超集）")
    return gained


def which_verb(text: str) -> str:
    """这条帖靠哪个新增动词命中。"""
    b = body_of(text)
    for v in ADDED:
        try:
            pat = re.compile(r"(?:" + v + r")[^。！？\n]{0,40}?[“\"「]([^”\"」]{8,120})[”\"」]")
        except re.error:
            continue
        if pat.search(b) and N.RE_REFUTE.search(b):
            return v
    return "（旧表已能命中）"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--show", type=int, default=6)
    args = ap.parse_args()

    posts = load_posts()
    print(f"对上原文的标注 {len(posts)} 条")
    if not posts:
        print("没有可用的标注")
        return

    dist = Counter(p["label"] for p in posts)
    print("标签分布：" + " · ".join(f"{k} {v}" for k, v in dist.most_common()))

    print("\n=== 新旧判据在同一批标注上的命中 ===")
    for lab in ("debunk", "spread", "mention", "unrelated", "unsure"):
        report_group(posts, lab)

    # 逐词贡献
    print("\n=== 新增动词的贡献（只看 debunk 组）===")
    deb = [p for p in posts if p["label"] == "debunk"]
    gained = [p for p in deb if hit(RE_NEW, p["text"]) and not hit(RE_OLD, p["text"])]
    cnt = Counter(which_verb(p["text"]) for p in gained)
    if cnt:
        for v, n in cnt.most_common():
            print(f"   {v:8} {n:>3}")
    else:
        print("   （没有一条是靠新词才命中的）")

    if gained and args.show:
        print(f"\n=== 靠新词才命中的 {len(gained)} 条（前 {args.show}）===")
        for p in gained[:args.show]:
            body = body_of(p["text"]).replace("\n", " ")[:150]
            print(f"\n  [{which_verb(p['text'])}] @{p['name']}")
            print(f"     {body}")

    # 代价：标成 spread 却被新判据命中的，逐条看是不是误报
    spr = [p for p in posts if p["label"] == "spread"]
    newhit = [p for p in spr if hit(RE_NEW, p["text"]) and not hit(RE_OLD, p["text"])]
    if newhit:
        print(f"\n=== 代价：spread 组被新词误命中的 {len(newhit)} 条 ===")
        for p in newhit[:args.show]:
            body = body_of(p["text"]).replace("\n", " ")[:150]
            print(f"\n  [{which_verb(p['text'])}] @{p['name']}")
            print(f"     {body}")

    # 泛化误报：随机热搜语料
    cp = ROOT / "data" / "corpus" / "posts.jsonl"
    if cp.exists():
        texts: list[str] = []
        with cp.open(encoding="utf-8", errors="ignore") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except json.JSONDecodeError:
                    continue
                t = r.get("text") or ""
                if t:
                    texts.append(t)
        if texts:
            o = sum(1 for t in texts if hit(RE_OLD, t))
            n = sum(1 for t in texts if hit(RE_NEW, t))
            print(f"\n=== 泛化（corpus {len(texts):,} 条）===")
            print(f"   旧 {o} ({o/len(texts):.3%})   新 {n} ({n/len(texts):.3%})"
                  f"   净增 {n-o:+d}")


if __name__ == "__main__":
    main()
