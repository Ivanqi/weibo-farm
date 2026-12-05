"""人标「反讽边界」核验集（交互式，键位和 意图标注.sh / 辟谣标注.sh 一致）。

用法：
    bash 反讽标注.sh            # 继续标
    bash 反讽标注.sh --stat     # 看进度与分布
    bash 反讽标注.sh --guide    # 看判定标准
    bash 反讽标注.sh --all      # 重标（忽略已有）

键位（一个字符，回车提交）：
    1 不是反讽    字面意思就是他想说的（真提问、真转述、真骂人）
    2 不太像      有一点阴阳，但拿不准
    3 证据不足    太短、只有链接、只有表情
    4 是反讽（弱）能读出反话，但也可以照字面理解
    5 是反讽（强）字面与意图明显相反（「不愧是」「呵呵」「这是什么神仙操作」）
    0 判不出
    s 跳过（不错，留空，下次还会出现）
    u 撤销上一条     q 保存退出

标完写 `data/intent/mock_labels.jsonl`，每 10 条落盘一次。
**屏幕不显示任何规则/模型预测，也不显示这条来自哪个抽样池**——否则你会被带偏。

判定要点（2026-12-04 定）：
- 反问自带答案（「这市场正常吗」在语境里等于「不正常」）→ 4 或 5。
- 只是提问、真想得到答案（「有人知道这是哪家吗」）→ 1。
- 转述别人的话（`//@某某：…`、「他说「……」」）→ 如果作者自己没加态度，判 1；
  作者在转述后加了一句反话（「好家伙」「学到了」）→ 4。
- 脏话质问（「那来尼玛的男女对立啊」）→ 只要是在**指控某一方**，判 1（那是 accuse，不是反讽）；
  如果脏话是在**假装赞同**（「对对对，都是我们的错」）→ 5。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

TASKS = os.path.join(ROOT, "data", "intent", "mock_tasks.tsv")
LABELS = os.path.join(ROOT, "data", "intent", "mock_labels.jsonl")

KEYS = {"1": 1, "2": 2, "3": 3, "4": 4, "5": 5, "0": 0}
NAMES = {0: "判不出", 1: "不是反讽", 2: "不太像", 3: "证据不足", 4: "反讽（弱）", 5: "反讽（强）"}


def load_tasks() -> list[dict]:
    if not os.path.exists(TASKS):
        print("没有任务文件 %s —— 先跑 python -m scripts.build_mock_tasks" % TASKS)
        return []
    out = []
    with open(TASKS, encoding="utf-8") as f:
        head = f.readline()
        for line in f:
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 3:
                continue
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


def show(task: dict, i: int, total: int, left: int) -> None:
    print("=" * 70)
    print("[%d/%d] 剩余 %d · id %s" % (i, total, left, task["id"]))
    print()
    print(task["text"])
    print()
    print("  1 不是反讽   2 不太像   3 证据不足   4 反讽（弱）   5 反讽（强）")
    print("  0 判不出     s 跳过     u 撤销     q 退出")


def stat(tasks: list[dict], labels: dict[str, dict]) -> None:
    done = [labels[t["id"]] for t in tasks if t["id"] in labels]
    c = Counter(int(d["label"]) for d in done)
    print("进度 %d / %d" % (len(done), len(tasks)))
    for k in (5, 4, 3, 2, 1, 0):
        if c.get(k):
            print("  %-8s %d" % (NAMES[k], c[k]))
    pos = sum(1 for d in done if int(d["label"]) >= 4)
    if done:
        print("  阳性（4/5）%.1f%%" % (100.0 * pos / len(done)))
    # 分组统计（只有标完才知道哪类最难）
    for g in ("反问", "转述", "脏话", "对照"):
        sub = [labels[t["id"]] for t in tasks if t["group"] == g and t["id"] in labels]
        if sub:
            p = sum(1 for d in sub if int(d["label"]) >= 4)
            print("  [%s] %d 条 · 阳性 %d（%.0f%%）" % (g, len(sub), p, 100.0 * p / len(sub)))


def guide() -> None:
    print(__doc__)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stat", action="store_true")
    ap.add_argument("--guide", action="store_true")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    if a.guide:
        guide()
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
            show(t, len(labels) + 1, len(tasks), len(todo) - n)
            while True:
                k = input("  > ").strip().lower()
                if k == "q":
                    save(labels)
                    print("已保存 %d 条" % len(labels))
                    stat(tasks, labels)
                    return 0
                if k == "s":
                    n += 1
                    break
                if k == "u":
                    if labels:
                        last = list(labels)[-1]
                        labels.pop(last, None)
                        print("  撤销 %s" % last)
                    break
                if k in KEYS:
                    labels[t["id"]] = {"id": t["id"], "label": KEYS[k],
                                       "group": t["group"], "text": t["text"]}
                    n += 1
                    if len(labels) % 10 == 0:
                        save(labels)
                    break
                if k:
                    print("  键位：1~5 / 0 / s / u / q")
    except (KeyboardInterrupt, EOFError):
        print()
    save(labels)
    print("\n已保存 %d 条 → %s" % (len(labels), LABELS))
    stat(tasks, labels)
    return 0


if __name__ == "__main__":
    sys.exit(main())
