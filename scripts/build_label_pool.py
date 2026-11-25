"""把标注池扩到 3,000 条 —— 主要是补 rumor 侧。

## 为什么要扩

上一轮的真实成绩：

    rumor  侧 n=445  判对 217 = 48.8%   ← 这套判据最差的地方
    debunk 侧 n=301  判对 229 = 76.1%

**48.8% 的置信区间是 ±4.7%**（n=445，p=0.488）。要压到 ±2.7% 需要 n≈1,300。
而 debunk 侧 76.1% 已经够用，再标一千条只是把 ±5.0% 压到 ±2.7%，边际价值低。

所以扩的是 rumor 侧 —— 但 `pairs_auto` 的 rumor 侧只有 446 条（去重后），
池子见底了。**扩池要靠新的「天然正例」来源**。

## 什么是天然正例

`@止谣君` 和五个辟谣号的转发源：`retweeted_status` 里那条原帖，是**被辟谣号
亲手认领的「有人在传的说法」**。这不是猜的，是辟谣号自己贴出来说「这个不对」。

实测：

    data/zyj/posts.jsonl          1,605 条带转发源 → 974 个唯一 mid
    data/debunkers/posts.jsonl    1,333 条带转发源 → 1,229 个唯一 mid
    合计 2,202 个唯一 mid

要剔掉一种：**辟谣号转自己的帖**。`@止谣君` 有时把上一轮辟谣链一起转出来，
`retweeted.uid` 等于他自己 —— 那不是「被传的说法」，那是他自己的旧文。

## 输出

`data/labels/pool.jsonl` —— 一条一行
    {mid, text, name, uid, when, side, src, claim}

`side` 是**建议侧**（`rumor` / `debunk` / `mention`），`src` 是来源标记。
标注时不要照抄 `side` —— `scripts/label_posts.py` 的 `--stat` 会算「与建议侧
的一致率」，≥95% 就报「照抄了」。

用法：

    python -m scripts.build_label_pool --target 3000
    python -m scripts.build_label_pool --stat
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

OUT = ROOT / "data" / "labels" / "pool.jsonl"

# 辟谣号自己的 uid —— 转自己的帖要剔掉
DEBUNKERS = {
    "1837234894",   # @止谣君
    "1866405545",   # @微博辟谣
    "7753228982",   # @北京网络举报
    "6525943125",   # @全国网络辟谣
    "7754806583",   # @湖北网络辟谣
    "8211679460",   # @全国教育辟谣
}


def _add(seen: dict, mid: str, text: str, name: str, uid: str,
         when: str, side: str, src: str, claim: str = "") -> None:
    mid = str(mid or "")
    if not mid.isdigit() or len(mid) < 10:
        return
    if mid in seen:
        return
    body = (text or "").strip()
    if len(body) < 8:
        return
    seen[mid] = {"mid": mid, "text": body, "name": name or "", "uid": str(uid or ""),
                 "when": when or "", "side": side, "src": src, "claim": claim or ""}


def from_pairs(seen: dict) -> int:
    """`pairs_v3` + `pairs_auto` 的四档帖。"""
    n = 0
    for f in ("pairs_v3.jsonl", "pairs_auto.jsonl"):
        p = ROOT / "data" / "source_pair" / f
        if not p.exists():
            continue
        for line in p.open(encoding="utf-8"):
            r = json.loads(line)
            claim = r.get("claim") or ""
            for sd in ("rumor", "debunk", "mention"):
                for x in r.get(sd) or []:
                    before = len(seen)
                    _add(seen, x.get("mid"), x.get("text"), x.get("name"),
                         x.get("uid"), x.get("when"), sd, f"pair:{sd}", claim)
                    n += len(seen) - before
    return n


def from_retweeted(seen: dict) -> int:
    """辟谣号的转发源 = 被认领的「有人在传的说法」。"""
    n = 0
    for path, src in ((ROOT / "data" / "zyj" / "posts.jsonl", "zyj_rt"),
                      (ROOT / "data" / "debunkers" / "posts.jsonl", "debunker_rt")):
        if not path.exists():
            continue
        for line in path.open(encoding="utf-8"):
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            rt = r.get("retweeted") or {}
            ru = str(rt.get("uid") or "")
            if not rt.get("mid"):
                continue
            # 辟谣号转自己的帖 —— 剔掉
            if ru in DEBUNKERS:
                continue
            before = len(seen)
            _add(seen, rt.get("mid"), rt.get("text"), rt.get("name"), ru,
                 rt.get("created_at") or "", "rumor", src)
            n += len(seen) - before
    return n


def from_dispute(seen: dict) -> int:
    """争议帖评论区里的一级评论 —— 都不是谣言，是**对线时说的话**。

    `side` 标 `mention`（中性：只是提到了这件事）。这批的价值不是判谣，
    是给「评论 vs 正文」的措辞差异提供样本。
    """
    p = ROOT / "data" / "dispute" / "comments.jsonl"
    if not p.exists():
        return 0
    n = 0
    for line in p.open(encoding="utf-8"):
        r = json.loads(line)
        before = len(seen)
        _add(seen, r.get("cid"), r.get("text"), r.get("name"), r.get("uid"),
             "", "mention", "dispute")
        n += len(seen) - before
    return n


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", type=int, default=3000)
    ap.add_argument("--seed", type=int, default=20261110)
    ap.add_argument("--stat", action="store_true", help="只看已有池子的分布")
    ap.add_argument("--out", default="data/labels/pool.jsonl")
    args = ap.parse_args(argv)

    out = ROOT / args.out
    if args.stat:
        if not out.exists():
            print(f"没有 {out}")
            return 1
        rows = [json.loads(l) for l in out.open(encoding="utf-8")]
        print(f"池子 {len(rows)} 条")
        print("  建议侧:", dict(Counter(r["side"] for r in rows)))
        print("  来源:", dict(Counter(r["src"].split(":")[0] for r in rows)))
        print("  长度: 中位", sorted(len(r["text"]) for r in rows)[len(rows)//2])
        return 0

    seen: dict[str, dict] = {}
    a = from_pairs(seen)
    b = from_retweeted(seen)
    c = from_dispute(seen)
    print(f"pair 档新增 {a} · 辟谣号转发源新增 {b} · 争议评论新增 {c}")
    rows = list(seen.values())
    print(f"合计 {len(rows)} 条 · 建议侧 {dict(Counter(r['side'] for r in rows))}")

    # 打散 —— 固定种子，两次生成顺序一致，否则标到一半重跑就对不上
    random.Random(args.seed).shuffle(rows)
    if args.target and len(rows) > args.target:
        # 保 rumor 侧 —— 那是 48.8% 的地方。
        # 先全收 rumor，再用其他侧补到 target（不是「各留一半」：
        # debunk 侧 76.1% 已经够用，多标只是把置信区间从 ±5.0% 压到 ±2.7%）。
        rumor = [r for r in rows if r["side"] == "rumor"]
        other = [r for r in rows if r["side"] != "rumor"]
        rows = rumor[:args.target] + other[:max(0, args.target - len(rumor))]
        rows = rows[:args.target]
        print(f"截到 {len(rows)} 条（保 rumor {sum(1 for r in rows if r['side']=='rumor')}）")

    # 有配对断言的排前面。
    # 理由：`pair:*` 来源的帖挂在一条具体说法上，标注者能对照「这条帖对该说法做了什么」；
    # 辟谣号转发的原帖（1,751 条）没有参照物，只能判「这条帖自己在说什么」，
    # 难度更高、也更主观。先把好判的标完，能立刻得到一版可用的精确率。
    rows.sort(key=lambda r: (0 if str(r.get("claim") or "").strip() else 1,
                             -len(r.get("text") or "")))
    print(f"排序后：有断言 {sum(1 for r in rows if str(r.get('claim') or '').strip())}"
          f" · 无断言 {sum(1 for r in rows if not str(r.get('claim') or '').strip())}")

    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"→ {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
