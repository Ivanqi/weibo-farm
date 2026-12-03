"""否认型标注（150 条）：判「这句话是不是在否认某个说法」。

## 为什么又标一次

已有 `models/rumor_sent`（句级五分类，0.817）和 `claim_clf` 第二道闸，但它们的类目是
`fact / opinion / fiction / ad / unsure` —— **没有「否认某个说法」这一档**。实测：
66 条辟谣条目被它判成 fact（55 条），跟新闻通稿同一类。所以缺的是标签维度，不是数据量。

标完这 150 条就有第一个"没被模型污染"的否认型标签集，可以训二分类并在**历史数据**上扫。

## 五个键

    1  不是否认      普通陈述/新闻/观点/广告，没有针对某个说法说"它不实"
    2  不太像        带「不实/谣言」字样，但主体不是否认（例如"打击造谣"的通报）
    3  证据不足      太短、正文被截断、看不出在否认什么
    4  弱否认        有否认的意思，但没点明被否认的说法
    5  强否认        明确点出某个说法并说它不实/系谣言/系伪造

    s  保存退出      u  回退上一条      k  看判断规范

## 判断纪律

1. **判的是「有没有一个被否认的说法」，不是「有没有否定词」。**
   「网传 X 不实」= 5；「公安机关将依法打击造谣」= 1（没有具体说法）。
2. **不要看 group 列。** 屏幕故意不显示它 —— 显示了就会顺着答案标。
3. **截断的帖判 3。** 末尾是「…全文」说明只拿到前 150 字，别猜。
4. **拿不准就 3。** 猜错的标签比没标更坏。

用法：
    bash 辟谣标注.sh              # 从中断处接着标
    bash 辟谣标注.sh --stat       # 进度 + 分布
    bash 辟谣标注.sh --guide      # 看这份规范
    bash 辟谣标注.sh --all        # 从头重标
    bash 辟谣标注.sh --limit 30   # 先标 30 条试手感
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import textwrap
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TASKS = ROOT / "data" / "denial" / "tasks.tsv"
_DENY = ("辟谣", "不实", "否认", "造谣", "谣言", "澄清", "伪造", "虚假")
LABELS = ROOT / "data" / "denial" / "labels.jsonl"

KEYS = {"1": 1, "2": 2, "3": 3, "4": 4, "5": 5}
DESC = {1: "不是否认", 2: "不太像", 3: "证据不足", 4: "弱否认", 5: "强否认"}


def load_tasks() -> list[dict]:
    with TASKS.open(encoding="utf-8") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def load_labels() -> dict[str, dict]:
    out: dict[str, dict] = {}
    if LABELS.exists():
        for line in LABELS.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            out[str(d.get("id"))] = d
    return out


def save(labels: dict[str, dict]) -> None:
    LABELS.parent.mkdir(parents=True, exist_ok=True)
    with LABELS.open("w", encoding="utf-8") as f:
        for d in labels.values():
            f.write(json.dumps(d, ensure_ascii=False) + "\n")


def show(task: dict, i: int, total: int, left: int) -> None:
    print("\n" + "=" * 66)
    print("[%d/%d]  %s   剩余 %d" % (i, total, task["id"], left))
    print("-" * 66)
    for ln in textwrap.wrap(task["text"], 62)[:12]:
        print("  " + ln)
    print("-" * 66)
    print("  1 不是否认   2 不太像   3 证据不足   4 弱否认   5 强否认   (s 保存退出  u 回退  k 规范)")


def stat(tasks: list[dict], labels: dict[str, dict]) -> None:
    done = [labels[t["id"]] for t in tasks if t["id"] in labels]
    c = Counter(int(d["label"]) for d in done)
    print("进度 %d / %d" % (len(done), len(tasks)))
    for k in sorted(DESC):
        print("  %d %-6s %3d" % (k, DESC[k], c.get(k, 0)))
    if done:
        pos = sum(1 for d in done if int(d["label"]) >= 4)
        print("  强/弱否认合计 %d（%.0f%%）" % (pos, 100.0 * pos / len(done)))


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
    labels = {} if a.all else load_labels()
    if a.stat:
        stat(tasks, labels)
        return 0
    todo = [t for t in tasks if t["id"] not in labels]
    if a.limit:
        todo = todo[: a.limit]
    if not todo:
        print("全部标完（%d 条）。跑 --stat 看分布。" % len(tasks))
        return 0
    print("待标 %d 条（总 %d）· 每 10 条自动落盘" % (len(todo), len(tasks)))
    try:
        for n, t in enumerate(todo, 1):
            show(t, len(labels) + 1, len(tasks), len(todo) - n)
            while True:
                k = input("  > ").strip().lower()
                if k == "s":
                    save(labels)
                    print("已保存 %d 条" % len(labels))
                    return 0
                if k == "k":
                    guide()
                    continue
                if k == "u":
                    if labels:
                        last = list(labels)[-1]
                        labels.pop(last, None)
                        print("  退回：%s" % last)
                    break
                if k in KEYS:
                    # 标 4/5 但句中没有任何否认动词 → 大概率是「提到谣言的新闻」，
                    # 2026-12-03 实测对照组里有广告文案被标成 5。给一次复核机会。
                    if KEYS[k] >= 4 and not any(w in t["text"] for w in _DENY):
                        print("  ⚠ 这句里没有「辟谣/不实/否认/造谣/澄清」等字样，确认要标 %d 吗？" % KEYS[k])
                        print("    （回车 = 保留 %d；直接按 1/2/3 改判）" % KEYS[k])
                        k2 = input("  > ").strip().lower()
                        if k2 in KEYS:
                            k = k2
                    labels[t["id"]] = {"id": t["id"], "label": KEYS[k],
                                       "text": t["text"][:200], "source": t.get("source", ""),
                                       "at": time.strftime("%Y-%m-%d %H:%M:%S")}
                    if len(labels) % 10 == 0:
                        save(labels)
                    break
                print("  1~5 / s / u / k")
    except (KeyboardInterrupt, EOFError):
        pass
    save(labels)
    print("\n已保存 %d 条 → %s" % (len(labels), LABELS))
    stat(tasks, labels)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
