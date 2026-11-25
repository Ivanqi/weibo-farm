"""帖级标注：551 条，判断「这条帖对这个说法做了什么」

## 和 `label_tool.py` 的区别

`label_tool.py --file pairs` 标的是**断言**（132 条），而断言的答案事先已知
（它们全部取自官方辟谣平台，全是谣言）—— 那次标注得到 `rumor 132 / normal 0`，
不是标错了，是题目没有区分度。

这个工具标的是**帖**（551 条），问的是真正未知的事：

    这条帖，对「<断言>」这个说法，做了什么？

## 五个键

```
[1] spread     在传：把这个说法当事实陈述
[2] debunk     在辟：指出它是假的 / 已被回应
[3] mention    只提到：报道、评论、玩梗，既不肯定也不否定
[4] unrelated  无关：重叠是巧合，说的不是同一件事
[5] unsure     拿不准
[s] 保存退出
```

**`mention` 是最重要的一档。** 二分类把「媒体报道」和「营销号搬运」压成同一类，
前者是信源、后者是噪声，在真实监控里要区别对待。

## 判断纪律

1. **只看正文。** 转发数、点赞数、是谁发的，都不看 —— 大 V 也在搬运，
   小号也在辟谣。那几行是灰色的，只是方便你定位。
2. **`side` 不是答案。** 工具会显示「配对算法把它分到 rumor 侧」，那是
   4-gram 重叠 ≥0.15 猜出来的，179 条 rumor 侧里会有相当一部分其实是 `mention`。
   **这条提示存在的唯一目的，是让你知道自己在推翻什么。**
3. **拿不准就 `5`。** 猜错的标签比没标更坏 —— 它会让后续所有评估都偏。

用法：
    python -m scripts.label_posts             # 从中断处接着标
    python -m scripts.label_posts --all       # 从头重标
    python -m scripts.label_posts --stat      # 分布 + 节奏检查
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TASKS = Path(__file__).resolve().parents[1] / "data" / "labels" / "tasks_posts.jsonl"
LABELS = Path(__file__).resolve().parents[1] / "data" / "labels" / "posts.jsonl"

KEYS = {
    "1": "spread",
    "2": "debunk",
    "3": "mention",
    "4": "unrelated",
    "5": "unsure",
}
DESC = {
    "spread": "在传（当事实陈述）",
    "debunk": "在辟（指出是假的）",
    "mention": "只提到（报道/评论/玩梗）",
    "unrelated": "无关（重叠是巧合）",
    "unsure": "拿不准",
}

GUIDE = """
=== 帖级标注 ===

只回答一个问题：**这条帖，对上面那个说法，做了什么？**

[1] spread     在传 —— 把说法当事实陈述出来
               「据说」「网传」「有消息称」+ 完整叙事；带情绪要求你信/转
[2] debunk     在辟 —— 指出它是假的，或给出相反的事实
               「这是假的」「已核实不实」「警方回应」「实为…」
[3] mention    只提到 —— 报道、评论、玩梗、追问，自己不站边
               媒体转述「网传…官方回应…」；「真的假的？」；「笑死，又来了」
[4] unrelated  无关 —— 这几个字碰巧一样，说的不是一件事
[5] unsure     拿不准

=== 三条纪律 ===

1. **只看正文。** 不看转发数、不看点赞、不看是谁发的。
   灰色的那几行只是帮你定位，不是判据。

2. **side 不是答案。** 显示「配对算法分到 rumor/debunk 侧」是 4-gram 重叠
   ≥0.15 猜出来的。179 条 rumor 侧里，媒体转述和大 V 追问都该标 `mention`。
   你标的东西如果和 side 一致率 100%，那说明没在判断。

3. **拿不准按 5。** 猜错的标签比没标更坏。

=== 没有「说法」的那些帖 ===

池子里 1,751 / 3,000 条**没有配对断言**（`@止谣君` 和辟谣号转发的原帖、
争议帖评论）。它们上面那行会显示「无配对断言 · 来源：XXX」。

这些帖**不挂在某条具体谣言上**，只问一句：

    这条帖本身在做什么？

「在传」= 它自己在陈述一个可疑的说法（不是在辟谣）；「在辟」= 它在反驳。
和上面五档的含义一样，只是没有「参照的说法」可比。
"""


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


def done() -> dict[str, str]:
    return {r["key"]: r["label"] for r in load_jsonl(LABELS) if r.get("key")}


def append(key: str, label: str) -> None:
    LABELS.parent.mkdir(parents=True, exist_ok=True)
    with LABELS.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"key": key, "label": label, "ts": int(time.time())},
                           ensure_ascii=False) + "\n")


SRC_DESC = {
    "zyj_rt": "@止谣君 转发的原帖",
    "debunker_rt": "辟谣号转发的原帖",
    "dispute": "争议帖评论区",
}


def show(r: dict, i: int, total: int) -> None:
    print("\x1b[2J\x1b[H", end="")
    side = "rumor 侧" if r.get("side") == "rumor" else "debunk 侧"
    print(f"── {i}/{total} ──  @{r.get('name','?')}  {str(r.get('when',''))[:25]}")
    print(f"\x1b[90m   配对算法分到 {side}（不是答案）· 转 {r.get('reposts',0)} "
          f"赞 {r.get('likes',0)} · {len(r.get('claims') or [])} 条断言\x1b[0m")

    claim = str(r.get("claim") or "").strip()
    src = str(r.get("src") or "")
    if claim:
        print(f"\n  说法：{claim[:150]}")
    else:
        # 池子里的 1,751 条没有配对断言（辟谣号转发的原帖、争议评论），
        # 它们不挂在某个「说法」上，只问一句：这条帖自己在说什么。
        desc = SRC_DESC.get(src.split(":")[0], src or "未知来源")
        print(f"\n  说法：\x1b[90m（无配对断言 · 来源：{desc}）\x1b[0m")
        print(f"  \x1b[90m      → 只判断「这条帖本身在做什么」，不看它对应哪条谣言\x1b[0m")

    print("  " + "─" * 70)
    text = str(r.get("text") or "")
    for j in range(0, min(len(text), 420), 76):
        print("  " + text[j:j+76])
    if len(text) > 420:
        print("  …")
    print()
    print("  [1]在传 [2]在辟 [3]只提到 [4]无关 [5]拿不准 [s]退出")


def stat() -> None:
    rows = load_jsonl(LABELS)
    if not rows:
        print("还没标。")
        return
    import collections

    d = collections.Counter(r.get("label", "?") for r in rows)
    tot = sum(d.values())
    print(f"已标 {tot} 行 · 唯一 key {len({r['key'] for r in rows})}")
    for k, n in d.most_common():
        print(f"  {k:10} {n:5}  {n/max(tot,1):.1%}")

    # 节奏只算人自己标的 —— LLM 预标的 ts 是程序写的，混进来必然「0 秒连按」
    ai = [r for r in rows if r.get("src") == "llm"]
    mine = [r for r in rows if r.get("src") != "llm"]
    if ai:
        print("")
        print("其中 LLM 预标 %d 条 · 人工自己标 %d 条" % (len(ai), len(mine)))
    ts = sorted(float(r.get("ts") or 0) for r in mine if r.get("ts"))
    if len(ts) >= 10:
        gaps = [ts[i + 1] - ts[i] for i in range(len(ts) - 1)]
        gaps = [g for g in gaps if g < 3600]
        if gaps:
            gaps.sort()
            med = gaps[len(gaps) // 2]
            fast = sum(1 for g in gaps if g < 3)
            print(f"\n节奏：相邻中位 {med:.1f}s · 低于 3s 的 {fast}/{len(gaps)}")
            if fast / len(gaps) >= 0.5:
                print("  ⚠ 过半是连按，这份标注缺乏判断，建议 --all 重来")

    # 和 side 的一致率 —— 100% 说明没在判断
    tasks = {r["mid"]: r for r in load_jsonl(TASKS)}
    agree = n = 0
    for r in rows:
        t = tasks.get(r["key"])
        if not t:
            continue
        n += 1
        if (t.get("side") == "rumor") == (r["label"] == "spread"):
            agree += 1
    if n:
        print(f"\n与配对算法猜想的一致率：{agree}/{n} = {agree/n:.1%}")
        if agree / n >= 0.95:
            print("  ⚠ 几乎完全一致 —— 配对算法的结论被照抄了，标注没有加信息")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true", help="从头重标")
    ap.add_argument("--stat", action="store_true")
    ap.add_argument("--guide", action="store_true")
    ap.add_argument("--tasks", default="",
                    help="任务文件；默认 tasks_posts.jsonl，可传 data/labels/pool.jsonl")
    ap.add_argument("--limit", type=int, default=0,
                    help="这一轮最多标几条（0=不限）。标不完的不会丢，下次接着标")
    args = ap.parse_args(argv)

    if args.guide:
        print(GUIDE)
        return 0
    if args.stat:
        stat()
        return 0

    global TASKS
    if args.tasks:
        TASKS = (Path(__file__).resolve().parents[1] / args.tasks
                 if not Path(args.tasks).is_absolute() else Path(args.tasks))
    tasks = load_jsonl(TASKS)
    if not tasks:
        print("没有任务。先跑：python -m scripts.make_label_tasks")
        return 0
    d = {} if args.all else done()
    q = [t for t in tasks if t["mid"] not in d]
    if args.limit and args.limit > 0:
        q = q[: args.limit]
    if not q:
        print(f"全部标完（{len(tasks)} 条）。--stat 看分布。")
        return 0

    print(f"待标 {len(q)} / {len(tasks)} 条。--guide 看规范，s 保存退出。")
    for i, r in enumerate(q, 1):
        show(r, i, len(q))
        while True:
            try:
                k = input("  > ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                print("\n保存退出。")
                return 0
            if k == "s":
                print("保存退出。")
                return 0
            if k in KEYS:
                append(str(r["mid"]), KEYS[k])
                break
            if k:
                print("  1/2/3/4/5/s")
    print("全部标完。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
