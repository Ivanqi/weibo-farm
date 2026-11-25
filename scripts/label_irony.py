"""反讽标注：313 条，人工给「这句话是不是反讽」。

## 为什么必须人来标

现有的 31.8% / 44.1% 两个数，**gold 都是 LLM 给的**，而模型又是拿 LLM 标的 16,000 条
训出来的 —— 两边同源。「模型和 LLM 一致度多少」不等于「模型准确率多少」。
这 313 条标完，第一次得到没被污染的数字。

参照 Ciron（LREC 2020）的中文反讽基准，它的 Fleiss' Kappa 只有 **0.470** ——
人类自己只有一半共识。所以标尺故意做得粗：五档，中间那档明确标成「证据不足」。

## 五个键

    1  不反讽        字面就是本意（「这家店太贵了」）
    2  不太可能反讽   有点阴阳，但更像直说
    3  证据不足      短、缺上下文、看判不了
    4  弱反讽        能读出反意，但也能当正话说
    5  强反讽        字面和本意明显相反（「真是个好领导」）

    s  保存退出      u  回退上一条      k  看判断规范

## 判断纪律

1. **判据只有一条：把字面当真了，这句话是不是就说不通？**
   「真是个好领导，把公司搞成这样」—— 字面是夸，但下文在骂 → 说不通 → 反讽。
   「这家店太贵了」—— 字面是抱怨，下文没有别的东西 → 说得通 → 不反讽。

2. **反问不是反讽。** 「怎么一堆棒槌呀？」字面就是骂，不违反「字面≠本意」。
   只有字面是夸、实际在骂的时候才算（「您可真是个人才」）。

3. **并置嘲讽单独处理。** 「卫生巾缺斤少两，但男生虚报身高弥补了这点」——
   两件事都是事实，字面没说反话。**判 `1`（不反讽）**，它靠并置产生效果不靠反转。
   那条归 `src/juxta.py` 管，不归反讽管。

4. **拿不准就 `3`。** 猜错的标签比没标更坏 —— 它会让后续所有评估都偏。

## 工具会显示什么

- 正文（带 `//@` 转发前缀，那是这句话的上下文，别剥）
- 出自哪份事件
- **模型的当前判断**（`bert=0.0022`）

第三项存在的唯一目的：**让你知道自己在推翻什么**。它标错了正是我们想找的。
不要因为它说「反讽」就跟着标 —— 那等于什么都没测。

用法：
    bash 反讽标注.sh             # 从中断处接着标
    bash 反讽标注.sh --stat      # 进度 + 分布
    bash 反讽标注.sh --all       # 从头重标
    bash 反讽标注.sh --eval      # 标完算无偏 F1
    bash 反讽标注.sh --guide     # 看这份规范
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

TASKS = ROOT / "data" / "irony" / "tasks_events.tsv"
LABELS = ROOT / "data" / "irony" / "labels_events.jsonl"

# 五档，和 Ciron 的 1~5 对齐（1=不反讽 … 5=强反讽），3 是「证据不足」。
KEYS = {"1": 1, "2": 2, "3": 3, "4": 4, "5": 5}
DESC = {
    1: "不反讽（字面即本意）",
    2: "不太可能反讽",
    3: "证据不足",
    4: "弱反讽",
    5: "强反讽",
}
# 二分类口径：1,2 → False；4,5 → True；3 丢弃（和 Ciron 一致）
POS = {4, 5}


def load_tasks() -> list[dict]:
    if not TASKS.exists():
        print(f"任务文件不存在：{TASKS}")
        sys.exit(1)
    rows = []
    with TASKS.open(encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            rows.append(r)
    return rows


def load_done() -> dict[str, dict]:
    done: dict[str, dict] = {}
    if LABELS.exists():
        with LABELS.open(encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if r.get("id"):
                    done[str(r["id"])] = r
    return done


def save(rows: list[dict]) -> None:
    LABELS.parent.mkdir(parents=True, exist_ok=True)
    tmp = LABELS.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    tmp.replace(LABELS)


def stat(tasks: list[dict], done: dict[str, dict]) -> None:
    n = len(tasks)
    k = len([t for t in tasks if str(t.get("id")) in done])
    print(f"总数 {n} · 已标 {k} · 剩 {n - k} · 进度 {100 * k / max(n, 1):.1f}%")
    if not k:
        return
    from collections import Counter

    c = Counter(v["label"] for v in done.values() if isinstance(v.get("label"), int))
    print("")
    for i in (1, 2, 3, 4, 5):
        if c.get(i):
            print(f"  {i} {DESC[i]:<14} {c[i]:>4}  ({100 * c[i] / max(sum(c.values()), 1):.1f}%)")
    pos = c.get(4, 0) + c.get(5, 0)
    tot = c.get(1, 0) + c.get(2, 0) + pos
    if tot:
        print(f"\n  二分类可用 {tot} 条 · 正例 {pos} ({100 * pos / tot:.1f}%) · 证据不足 {c.get(3, 0)} 丢弃")
    times = [v.get("ts") for v in done.values() if v.get("ts")]
    if len(times) >= 3:
        times.sort()
        gaps = [b - a for a, b in zip(times, times[1:])]
        med = sorted(gaps)[len(gaps) // 2]
        print(f"  节奏 中位 {med:.1f} 秒/条 · 剩 {n - k} 条约 {med * (n - k) / 60:.0f} 分钟")
        if med < 1.0:
            print("  ⚠ 中位间隔 < 1 秒 —— 可能连按了，建议回头抽查")


def evaluate() -> None:
    """标完算无偏 F1。这是这个工具存在的唯一目的。"""
    tasks = load_tasks()
    done = load_done()
    by_id = {str(t.get("id")): t for t in tasks}
    pairs = []
    for tid, v in done.items():
        lab = v.get("label")
        if not isinstance(lab, int) or lab == 3:
            continue
        if tid not in by_id:
            continue
        t = by_id[tid]
        try:
            bert = float(t.get("bert") or v.get("bert") or 0)
        except (TypeError, ValueError):
            continue
        pairs.append((bert, lab in POS, t.get("text") or ""))
    if not pairs:
        print("还没有可评估的标注（需要至少一条 1/2/4/5）")
        return
    n_pos = sum(1 for _, g, _ in pairs if g)
    print(f"可用 {len(pairs)} 条 · 正例 {n_pos} ({100 * n_pos / len(pairs):.1f}%)")
    print("")
    print("阈值   精确率   召回率   F1     判正")
    best: tuple[float, float | None] = (-1.0, None)
    for thr in (0.02, 0.05, 0.10, 0.20, 0.30, 0.35, 0.50, 0.70):
        tp = sum(1 for b, g, _ in pairs if b >= thr and g)
        fp = sum(1 for b, g, _ in pairs if b >= thr and not g)
        fn = sum(1 for b, g, _ in pairs if b < thr and g)
        p = tp / max(tp + fp, 1)
        r = tp / max(tp + fn, 1)
        f = 2 * p * r / max(p + r, 1e-9)
        mark = ""
        if f > best[0]:
            best = (f, thr)
            mark = "  ←"
        print(f"{thr:.2f}  {100 * p:5.1f}%  {100 * r:5.1f}%  {100 * f:5.1f}%  {tp + fp:>4}{mark}")
    print("")
    if best[1] is None:
        print("没有正例被判出 —— 所有阈值 F1 都 0。要么没标够，要么正例确实不在这一批。")
    else:
        print(f"最优阈值 {best[1]:.2f} · F1 {100 * best[0]:.1f}%")
    print("对照：LLM 当 gold 时是 31.8%（bert 原始）· 44.1%（融合后）")
    print("这两个数如果差很多，说明 LLM 的 gold 有系统性偏差。")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true", help="从头重标")
    ap.add_argument("--stat", action="store_true", help="看进度和分布")
    ap.add_argument("--eval", action="store_true", help="算无偏 F1")
    ap.add_argument("--guide", action="store_true", help="看判断规范")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--tasks", default="", help="换一份任务文件")
    args = ap.parse_args()

    if args.guide:
        print(__doc__)
        return

    global TASKS, LABELS
    if args.tasks:
        TASKS = Path(args.tasks) if Path(args.tasks).is_absolute() else ROOT / args.tasks
        LABELS = TASKS.with_name(TASKS.stem + "_labels.jsonl")

    tasks = load_tasks()
    if args.stat:
        stat(tasks, load_done())
        return
    if args.eval:
        evaluate()
        return

    done = {} if args.all else load_done()
    todo = [t for t in tasks if str(t.get("id")) not in done]
    if args.limit:
        todo = todo[: args.limit]
    if not todo:
        print(f"全部标完（{len(tasks)} 条）。跑 --eval 看结果，或 --stat 看分布。")
        return

    print(f"待标 {len(todo)} 条 · 已标 {len(done)} · 输入 1~5，s 保存退出，u 回退，k 看规范")
    print("")
    rows = list(done.values())
    hist: list[str] = []
    i = 0
    while i < len(todo):
        t = todo[i]
        tid = str(t.get("id"))
        text = (t.get("text") or "").replace("\r", " ").strip()
        print("-" * 72)
        print(f"[{i + 1}/{len(todo)}] {t.get('event') or ''} · {t.get('src') or ''} · {len(text)} 字")
        print(f"  {text}")
        try:
            print(f"  · bert={float(t.get('bert') or 0):.4f}")
        except (TypeError, ValueError):
            pass
        print("")
        try:
            ans = input("1不 2弱不 3不足 4弱讽 5强讽 | s存 u退 k规范 > ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print("\n保存退出")
            break
        if ans == "s":
            break
        if ans == "k":
            print(__doc__)
            continue
        if ans == "u":
            if hist:
                last = hist.pop()
                rows = [r for r in rows if str(r.get("id")) != last]
                i = max(0, i - 1)
                print(f"  回退 {last}")
            continue
        if ans not in KEYS:
            print("  只认 1~5 / s / u / k")
            continue
        rows.append({
            "id": tid,
            "label": KEYS[ans],
            "text": text,
            "event": t.get("event") or "",
            "src": t.get("src") or "",
            "bert": t.get("bert") or "",
            "ts": time.time(),
        })
        hist.append(tid)
        if len(rows) % 10 == 0:
            save(rows)
            print(f"  · 已保存 {len(rows)}")
        i += 1

    save(rows)
    print("")
    print(f"已存 {LABELS}（{len(rows)} 条）")
    stat(tasks, {str(r["id"]): r for r in rows})


if __name__ == "__main__":
    main()
