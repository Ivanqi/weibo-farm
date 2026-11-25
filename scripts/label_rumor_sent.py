"""谣言句子标注：给 300 条「候选断言句」人工判一句——这是不是一句可核查的事实主张？

## 为什么需要这一层

`det_rumor` 现在的输入是**整帖前 60 字**，实测 510 条候选里 86.5% 是长文开头
（科普、攻略、事件总结），不是「可核查的说法」。2026-11-24 已改成句级抽取，
但抽出来的句子仍然混着广告文案、辱骂、接梗 —— 规则能挡长文，挡不住语义。

这一步要的是一条**很小的判别边界**：这句话是不是在陈述「有主体、有动作、
可以被查证」的事？不是问它真假（真假只能靠权威源）。

## 五个键

    1  事实主张    有主体 + 动作 + 可核查的落点（时间/数字/机构/地点）
                   例：「8月1日 babysheep 上线安睡裤广告，被罚 45 万」
    2  观点/反讽   「有一说一，拳师们人品差但能力挺强」——在表达态度，不是陈述
    3  创作/连载   「轻轻控局-第41集-沈羽轻本是顶级大女主爽文的通关者」
    4  广告/营销   「下拉详情拍‼28.8元 薇尔组合装94片」——带货话术
    5  无法判断    太短 / 缺上下文 / 看不懂

    s  保存退出    u  回退上一条    k  看规范

## 判断纪律

1. **只问一句：这句话能不能拿去核对？** 能 → 1；不能（是态度、是故事、是卖货）→ 2/3/4。
2. **带数字不等于事实主张。**「94 片只要 28.8 元」是商品参数，判 4。
3. **转发链、@ 昵称、接梗** 一律 5（不是一段独立陈述）。
4. **拿不准就 5。** 猜错的标签比没标更坏。

用法：
    bash 谣言句标注.sh              # 从中断处接着标
    bash 谣言句标注.sh --stat       # 进度
    bash 谣言句标注.sh --limit 30   # 先标 30 条试手感
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "labels" / "rumor_sent"
TASKS = OUT / "tasks.tsv"
LABELS = OUT / "labels.jsonl"

KEYS = {
    "1": ("claim", "事实主张"),
    "2": ("opinion", "观点/反讽"),
    "3": ("story", "创作/连载"),
    "4": ("ad", "广告/营销"),
    "5": ("unsure", "无法判断"),
}

GUIDE = """
判断规范（谣言句子标注）
────────────────────────────────────────────
问自己一句：**这句话能不能拿去核对？**

  能核对  → 1  事实主张（谁、做了什么、什么时候/多少钱/哪个机构）
  只是态度 → 2  观点/反讽
  是故事   → 3  创作/连载/小说/剧集
  是卖货   → 4  广告/营销
  看不懂   → 5  无法判断（含转发链、@ 接梗、太短）

三个容易错的地方：
  ① 带数字 ≠ 事实主张。「94片28.8元」是商品参数 → 4
  ② 新闻转述算 1。「据新京报报道，该公司被罚 45 万」→ 1（它有出处，正因为它可核查）
  ③ 骂人不算事实主张。「想出这广告词的全家无了」→ 2
"""


def load_tasks() -> list[dict]:
    if not TASKS.exists():
        print(f"没有任务文件：{TASKS}\n先跑 python -m scripts.prep_rumor_sents")
        return []
    rows = []
    for line in TASKS.read_text(encoding="utf-8").splitlines()[1:]:
        f = line.split("\t")
        if len(f) >= 5:
            rows.append({"id": f[0], "topic": f[1], "spread": f[2], "text": f[3], "mid": f[4]})
    return rows


def load_done() -> dict[str, str]:
    done = {}
    if LABELS.exists():
        for line in LABELS.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("id"):
                done[r["id"]] = r.get("label", "")
    return done


def save(row: dict, label: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    rec = {"id": row["id"], "label": label, "text": row["text"],
           "topic": row["topic"], "spread": row["spread"], "at": int(time.time())}
    with LABELS.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def cmd_stat(tasks: list[dict], done: dict[str, str]) -> int:
    from collections import Counter
    c = Counter(done.values())
    print(f"任务 {len(tasks)} 条 · 已标 {len(done)} 条 · 剩 {len(tasks) - len(done)}")
    for k, (code, name) in KEYS.items():
        print(f"  {k} {name:<8} {c.get(code, 0)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stat", action="store_true")
    ap.add_argument("--guide", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--all", action="store_true")
    args = ap.parse_args(argv)

    if args.guide:
        print(GUIDE)
        return 0

    tasks = load_tasks()
    if not tasks:
        return 1
    done = {} if args.all else load_done()
    if args.stat:
        return cmd_stat(tasks, done)

    todo = [t for t in tasks if t["id"] not in done]
    if args.limit:
        todo = todo[:args.limit]
    if not todo:
        print("全部标完了。用 --stat 看分布。")
        return 0

    print(GUIDE)
    print(f"待标 {len(todo)} 条（回车跳过到下一批 / s 保存退出 / u 撤销上一条）\n")
    for i, row in enumerate(todo, 1):
        print("─" * 62)
        print(f"[{i}/{len(todo)}] 议题 {row['topic']} · 复读号数 {row['spread']} · mid {row['mid']}")
        print()
        print("  " + row["text"])
        print()
        while True:
            k = input("  1事实 2观点 3创作 4广告 5不确定 > ").strip().lower()
            if k in ("k",):
                print(GUIDE)
                continue
            if k in ("s", ""):
                print(f"已停在第 {i} 条。")
                return 0
            if k == "u":
                print("  （回退请手动删 labels.jsonl 最后一行）")
                continue
            if k in KEYS:
                save(row, KEYS[k][0])
                break
            print("  只认 1~5")
    print("\n这一批标完了。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
