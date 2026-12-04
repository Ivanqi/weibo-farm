"""人标「意图」核验集（交互式，键位和 辟谣标注.sh / 抽象标注.sh 一致）。

用法：
    bash 意图标注.sh            # 继续标
    bash 意图标注.sh --stat     # 看进度与分布
    bash 意图标注.sh --guide    # 看判定标准
    bash 意图标注.sh --all      # 重标（忽略已有）

键位（一个字符，回车提交）：
    1 flex            炫示：想让别人知道自己有（钱/被爱/被优待/资源）
    2 self_moralize   自我道德升华：我值得、我善良、我没错、对方"应该"
    3 victim_credit   以受害或付出兑换道德资本：我亏了/我扛了 → 他必须补偿
    4 seek_validation 求认同：把判断权交给读者（你们说、该不该、A/B/C/D）
    5 accuse          指控他人：骂某一方（这种人、双标、白嫖、吸血）
    6 mock            反讽：说反话、阴阳、"不愧是"
    7 assert          陈述事实/转述/科普（默认）
    8 promo           推广：带货、券、链接
    0 判不出（太短/纯表情/无实质）
    s 跳过（不错，留空，下次还会出现）
    u 撤销上一条     q 保存退出

标完写 `data/intent/val_labels.jsonl`，每 10 条落盘一次。
**屏幕不显示任何模型/规则预测**——否则你会被它带偏，核验就失去意义。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

TASK_FILES = [os.path.join(ROOT, "data", "intent", "val_tasks.tsv"),
              os.path.join(ROOT, "data", "intent", "val_tasks2.tsv")]
LABELS = os.path.join(ROOT, "data", "intent", "val_labels.jsonl")

NAMES = {
    "1": ("flex", "炫示（说自己有：钱/被爱/被优待）"),
    "2": ("self_moralize", "自我道德升华（我值得/我没错/他应该）"),
    "3": ("victim_credit", "以受害或付出兑换道德资本（我扛了→他欠我）"),
    "4": ("seek_validation", "求认同（你们说/该不该/A-B-C-D）"),
    "5": ("accuse", "指控他人（这种人/双标/吸血）"),
    "6": ("mock", "反讽（说反话/阴阳）"),
    "7": ("assert", "陈述事实/转述/科普"),
    "8": ("promo", "推广（带货/券/链接）"),
    "0": ("", "判不出"),
}


def load_tasks() -> list[dict]:
    """读所有批次：val_tasks.tsv（常规）+ val_tasks2.tsv（稀有类定向补样）。"""
    out: list[dict] = []
    seen: set[str] = set()
    for path in TASK_FILES:
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as f:
            head = f.readline()
            if not head.startswith("id\t"):
                f.seek(0)
            for line in f:
                parts = line.rstrip("\n").split("\t")
                if len(parts) < 3 or parts[0] in seen:
                    continue
                seen.add(parts[0])
                out.append({"id": parts[0], "tag": parts[1], "text": "\t".join(parts[2:])})
    return out


def load_labels() -> dict[str, dict]:
    out: dict[str, dict] = {}
    if not os.path.exists(LABELS):
        return out
    with open(LABELS, encoding="utf-8") as f:
        for line in f:
            try:
                d = json.loads(line)
                out[d["id"]] = d
            except Exception:                              # noqa: BLE001
                continue
    return out


def save(labels: dict[str, dict]) -> None:
    os.makedirs(os.path.dirname(LABELS), exist_ok=True)
    with open(LABELS, "w", encoding="utf-8") as f:
        for d in labels.values():
            f.write(json.dumps(d, ensure_ascii=False) + "\n")


def show(t: dict, i: int, total: int, left: int) -> None:
    print("\n" + "─" * 66)
    print("[%d/%d] 剩 %d 条 · 来源 %s" % (i, total, left, t["tag"]))
    print("─" * 66)
    txt = t["text"]
    for k in range(0, len(txt), 46):
        print("  " + txt[k:k + 46])
    print("─" * 66)
    for k in ("1", "2", "3", "4"):
        print("  %s  %-16s %s" % (k, NAMES[k][0], NAMES[k][1]))
    for k in ("5", "6", "7", "8"):
        print("  %s  %-16s %s" % (k, NAMES[k][0], NAMES[k][1]))
    print("  0  判不出            s 跳过 · u 撤销 · q 退出")


def stat(tasks: list[dict], labels: dict[str, dict]) -> None:
    done = [labels[t["id"]] for t in tasks if t["id"] in labels]
    c = Counter((d.get("intent") or "(判不出)") for d in done)
    print("进度 %d / %d" % (len(done), len(tasks)))
    for k, v in c.most_common():
        print("  %-16s %d" % (k, v))


def guide() -> None:
    print(__doc__)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stat", action="store_true")
    ap.add_argument("--guide", action="store_true")
    ap.add_argument("--all", action="store_true", help="重标：忽略已有标签")
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()

    if a.guide:
        guide()
        return 0
    tasks = load_tasks()
    if not tasks:
        print("没有任务：先跑 python -m scripts.build_intent_val")
        return 1
    labels = {} if a.all else load_labels()
    if a.stat:
        stat(tasks, labels)
        return 0

    todo = [t for t in tasks if t["id"] not in labels]
    if a.limit:
        todo = todo[:a.limit]
    if not todo:
        print("全部标完。")
        stat(tasks, labels)
        return 0

    n = 0
    for t in todo:
        show(t, len(labels) + 1, len(tasks), len(todo) - n)
        while True:
            k = input("  > ").strip().lower()
            if k == "q":
                save(labels)
                stat(tasks, labels)
                return 0
            if k == "s":
                break
            if k == "u":
                if labels:
                    labels.pop(list(labels)[-1], None)
                    print("  撤销了一条，现在 %d 条" % len(labels))
                continue
            if k in NAMES:
                name, _ = NAMES[k]
                labels[t["id"]] = {"id": t["id"], "intent": name,
                                   "tag": t["tag"], "text": t["text"][:400]}
                n += 1
                if len(labels) % 10 == 0:
                    save(labels)
                break
            print("  键位：1~8 / 0 / s / u / q")
    save(labels)
    print("\n已保存 →", LABELS)
    stat(tasks, labels)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
