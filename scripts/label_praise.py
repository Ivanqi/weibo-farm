"""人标「夸 / 骂」二选一核验集（交互式，键位和 意图标注.sh / 反讽边界标注.sh 一致）。

用法：
    bash 褒贬标注.sh              # 继续标
    bash 褒贬标注.sh --stat       # 进度 + 分组阳性率（哪类最难）
    bash 褒贬标注.sh --guide      # 判定标准

键位（一个字符，回车提交）：
    1 夸    在赞美/羡慕/认可某个人或某件事
    2 骂    在贬低/嘲讽/指责某个人或某件事
    0 判不出    3 证据不足（太短、只有链接/表情、纯转述）
    s 跳过     u 撤销     q 保存退出

标完写 `data/intent/praise_labels.jsonl`，每 10 条落盘。

为什么二选一：反讽五分判定两批人标下来 P .50 / R .59，两条错一条（见 docs/rules.md R30）。
「夸还是骂」是强制表态，人标得稳，而且**够用**——我们真正要筛的是「骂」，因为这批帖
才是能拿去二创的素材；夸的帖子再多也没有可反驳点。

边界（2026-12-04 定）：
- 反讽式夸奖（「不愧是」「真好啊」但明显在阴阳）→ 判 2（骂）。
- 纯转述别人的骂（「//@某某：…」且自己没加话）→ 判 3（证据不足）。
- 骂某个群体 vs 骂某个人：都判 2，不区分。
- 自嘲（「我就是那个傻子」）→ 判 1（夸）还是 2？看有没有指向他人：只笑自己判 1，
  借自嘲骂别人判 2。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

TASKS = os.path.join(ROOT, "data", "intent", "praise_tasks.tsv")
LABELS = os.path.join(ROOT, "data", "intent", "praise_labels.jsonl")

KEYS = {"1": 1, "2": 2, "3": 3, "0": 0}
NAMES = {0: "判不出", 1: "夸", 2: "骂", 3: "证据不足"}


def load_tasks() -> list[dict]:
    if not os.path.exists(TASKS):
        print("没有任务文件 %s —— 先跑 python -m scripts.build_praise_tasks" % TASKS)
        return []
    out = []
    with open(TASKS, encoding="utf-8") as f:
        f.readline()
        for line in f:
            parts = line.rstrip("\n").split("\t")
            if len(parts) >= 3:
                out.append({"id": parts[0], "group": parts[1], "text": "\t".join(parts[2:])})
    return out


def load_labels() -> dict[str, dict]:
    out: dict[str, dict] = {}
    if os.path.exists(LABELS):
        with open(LABELS, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                out[d["id"]] = d
    return out


def save(labels: dict[str, dict]) -> None:
    os.makedirs(os.path.dirname(LABELS), exist_ok=True)
    with open(LABELS, "w", encoding="utf-8") as f:
        for d in labels.values():
            f.write(json.dumps(d, ensure_ascii=False) + "\n")


def stat(tasks, labels) -> None:
    done = [labels[t["id"]] for t in tasks if t["id"] in labels]
    c = Counter(int(d["label"]) for d in done)
    print("进度 %d / %d" % (len(done), len(tasks)))
    for k in (2, 1, 3, 0):
        if c.get(k):
            print("  %-8s %d" % (NAMES[k], c[k]))
    if done:
        blame = c.get(2, 0)
        print("  骂占比 %.1f%% · 夸占比 %.1f%%" % (100.0 * blame / len(done), 100.0 * c.get(1, 0) / len(done)))
    for g in ("夸", "骂", "反问", "对照"):
        sub = [labels[t["id"]] for t in tasks if t["group"] == g and t["id"] in labels]
        if sub:
            b = sum(1 for d in sub if int(d["label"]) == 2)
            print("  [%s] %d 条 · 判骂 %d（%.0f%%）" % (g, len(sub), b, 100.0 * b / len(sub)))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stat", action="store_true")
    ap.add_argument("--guide", action="store_true")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    if a.guide:
        print(__doc__)
        return 0
    tasks = load_tasks()
    if not tasks:
        return 1
    labels = {} if a.all else load_labels()
    if a.stat:
        stat(tasks, labels)
        return 0
    todo = [t for t in tasks if t["id"] not in labels]
    if a.limit:
        todo = todo[:a.limit]
    n = 0
    try:
        for t in todo:
            print("=" * 70)
            print("[%d/%d] 剩余 %d · id %s" % (len(labels) + 1, len(tasks), len(todo) - n, t["id"]))
            print()
            print(t["text"])
            print()
            print("  1 夸    2 骂    3 证据不足    0 判不出    s 跳过  u 撤销  q 退出")
            while True:
                k = input("  > ").strip().lower()
                if k == "q":
                    save(labels)
                    stat(tasks, labels)
                    return 0
                if k == "s":
                    n += 1
                    break
                if k == "u":
                    if labels:
                        print("  撤销 %s" % list(labels).pop())
                    break
                if k in KEYS:
                    labels[t["id"]] = {"id": t["id"], "label": KEYS[k], "group": t["group"], "text": t["text"]}
                    n += 1
                    if len(labels) % 10 == 0:
                        save(labels)
                    break
                if k:
                    print("  键位：1 夸 / 2 骂 / 3 证据不足 / 0 判不出 / s / u / q")
    except (KeyboardInterrupt, EOFError):
        print()
    save(labels)
    print("\n已保存 %d 条 → %s" % (len(labels), LABELS))
    stat(tasks, labels)
    return 0


if __name__ == "__main__":
    sys.exit(main())
