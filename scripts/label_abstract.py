"""抽象标注：给 300 条校验集人工判「是不是整活/抽象」。

## 为什么必须人来标

现在的 F1（0.63~0.67）全是**对着 DeepSeek 自己的标签**算的 —— 标签有噪声，
分数就有噪声，而且方向未知。这 300 条标完，第一次得到没被污染的数字。

参照：中文反讽基准 Ciron（LREC 2020）的人类 Fleiss' Kappa 只有 0.470 ——
人自己也只有一半共识。所以标尺做成五档，中间那档明确叫「证据不足」。

## 五个键

    1  不抽象        正经表达、陈述、论证、个人经历
    2  不太像        有点玩梗的意思，但主要是想说话
    3  证据不足      太短 / 纯图 / 看不懂上下文
    4  弱抽象        能看出在玩梗/阴阳，但也能当正话说
    5  强抽象        明确的整活：「典」「急了」「要素过多」、纯情绪、无厘头

    s  保存退出      u  回退上一条      k  看判断规范

## 判断纪律

1. **判据只有一条：这条帖的主要意图是「表演/取乐/解构」，还是「表达观点/陈述事实」？**
2. **不要被分数带着走。** 屏幕上会显示 LLM/词表/模型的判断 —— 那是让你知道
   自己在推翻什么。它标错了正是要找的东西；跟着它标等于什么都没测。
3. **直接骂人不算抽象。**「拳师就是典型的婊子」是攻击，有明确对象和态度 → 判 1。
4. **截图里的字也要看。** 正文只有「小猫好惨」，但截图里有 200 字内容 →
   按截图内容判，不按那四个字判。
5. **拿不准就 3。** 猜错的标签比没标更坏。

用法：
    bash 抽象标注.sh             # 从中断处接着标
    bash 抽象标注.sh --stat      # 进度 + 分布 + 节奏
    bash 抽象标注.sh --eval      # 标完算三者的真实 P/R/F1
    bash 抽象标注.sh --guide     # 看这份规范
    bash 抽象标注.sh --all       # 从头重标
    bash 抽象标注.sh --limit 30  # 先标 30 条试手感
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import abstract as A                       # noqa: E402

TASKS = ROOT / "article" / "abstract" / "tasks.tsv"
LABELS = ROOT / "article" / "abstract" / "val_labels.jsonl"

KEYS = {"1": 1, "2": 2, "3": 3, "4": 4, "5": 5}
DESC = {
    1: "不抽象（正经表达）",
    2: "不太像",
    3: "证据不足",
    4: "弱抽象",
    5: "强抽象",
}
# 二分类口径：1,2 → 否；4,5 → 是；3 丢弃
POS = {4, 5}


def load_tasks() -> list[dict]:
    if not TASKS.exists():
        print("任务文件不存在：%s" % TASKS)
        print("先生成：python -m scripts.make_val_set")
        sys.exit(1)
    with TASKS.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def load_done() -> dict[str, dict]:
    done: dict[str, dict] = {}
    if LABELS.exists():
        for line in LABELS.read_text(encoding="utf-8").splitlines():
            if not line.strip():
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
    print("总数 %d · 已标 %d · 剩 %d · 进度 %.1f%%" % (n, k, n - k, 100 * k / max(n, 1)))
    if not k:
        return
    c = Counter(v["label"] for v in done.values() if isinstance(v.get("label"), int))
    print()
    for i in (1, 2, 3, 4, 5):
        if c.get(i):
            print("  %d %-16s %4d  (%.1f%%)" % (i, DESC[i], c[i],
                                               100 * c[i] / max(sum(c.values()), 1)))
    pos = c.get(4, 0) + c.get(5, 0)
    tot = c.get(1, 0) + c.get(2, 0) + pos
    if tot:
        print("\n  二分类可用 %d 条 · 正例 %d (%.1f%%) · 证据不足 %d 丢弃"
              % (tot, pos, 100 * pos / tot, c.get(3, 0)))
    times = [v.get("ts") for v in done.values() if v.get("ts")]
    if len(times) >= 3:
        times.sort()
        gaps = [b - a for a, b in zip(times, times[1:])]
        med = sorted(gaps)[len(gaps) // 2]
        print("  节奏 中位 %.1f 秒/条 · 剩 %d 条约 %.0f 分钟"
              % (med, n - k, med * (n - k) / 60))
        if med < 1.0:
            print("  ⚠ 中位间隔 < 1 秒 —— 可能连按了，建议回头抽查")


def _prf(y, p) -> tuple[float, float, float]:
    tp = sum(1 for a, b in zip(y, p) if a == 1 and b == 1)
    fp = sum(1 for a, b in zip(y, p) if a == 0 and b == 1)
    fn = sum(1 for a, b in zip(y, p) if a == 1 and b == 0)
    prec = tp / max(1, tp + fp)
    rec = tp / max(1, tp + fn)
    return prec, rec, 2 * prec * rec / max(1e-9, prec + rec)


def evaluate() -> None:
    """标完算三者的真实 P/R/F1 —— 这是这个工具存在的唯一目的。"""
    tasks = load_tasks()
    by_id = {str(t.get("id")): t for t in tasks}
    done = load_done()
    rows = []
    for tid, v in done.items():
        lab = v.get("label")
        if not isinstance(lab, int) or lab == 3 or tid not in by_id:
            continue
        t = by_id[tid]
        rows.append({
            "y": 1 if lab in POS else 0,
            "llm": int(t.get("llm") or 0),
            "lex": 1 if float(t.get("lex") or 0) >= A.HIT_THR else 0,
            "model": float(t.get("model") or -1),
            "text": t.get("text") or "",
        })
    if not rows:
        print("还没有可评估的标注（需要至少一条 1/2/4/5）")
        return
    y = [r["y"] for r in rows]
    n_pos = sum(y)
    print("可用 %d 条 · 人工正例 %d (%.1f%%)" % (len(rows), n_pos, 100 * n_pos / len(rows)))
    print()
    print("%-22s %8s %8s %8s" % ("方法", "精确率", "召回率", "F1"))
    print("-" * 50)
    for name, key in (("词表（lex_score）", "lex"), ("DeepSeek 标签", "llm")):
        p = [r[key] for r in rows]
        prec, rec, f1 = _prf(y, p)
        print("%-22s %7.0f%% %7.0f%% %7.0f%%" % (name, 100 * prec, 100 * rec, 100 * f1))
    # 模型：扫阈值
    best = (-1.0, 0.0, 0.0, 0.0)
    print()
    print("模型阈值扫描")
    print("  阈值   精确率   召回率   F1")
    for thr in (0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8):
        p = [1 if r["model"] >= thr else 0 for r in rows]
        prec, rec, f1 = _prf(y, p)
        mark = ""
        if f1 > best[0]:
            best = (f1, thr, prec, rec)
            mark = "  ←"
        print("  %.1f  %6.0f%%  %6.0f%%  %6.0f%%%s" % (thr, 100 * prec, 100 * rec,
                                                      100 * f1, mark))
    print()
    print("最优：阈值 %.1f · F1 %.0f%% · P %.0f%% · R %.0f%%"
          % (best[1], 100 * best[0], 100 * best[2], 100 * best[3]))
    try:
        meta = json.loads((ROOT / "models" / "abstract_clf_ctx" / "meta.json").read_text(
            encoding="utf-8"))
        print("训练时的留出集 F1：%.3f（阈值 %.2f）—— 和人标的比一比"
              % (meta.get("f1", 0), meta.get("thr", 0)))
    except Exception:                               # noqa: BLE001
        pass


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true", help="从头重标")
    ap.add_argument("--stat", action="store_true", help="看进度和分布")
    ap.add_argument("--eval", action="store_true", help="算真实 P/R/F1")
    ap.add_argument("--guide", action="store_true", help="看判断规范")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--tasks", default="")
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
        print("全部标完（%d 条）。跑 --eval 看结果，或 --stat 看分布。" % len(tasks))
        return

    print("待标 %d 条 · 已标 %d · 输入 1~5，s 保存退出，u 回退，k 看规范"
          % (len(todo), len(done)))
    print()
    rows = list(done.values())
    hist: list[str] = []
    i = 0
    while i < len(todo):
        t = todo[i]
        tid = str(t.get("id"))
        text = (t.get("text") or "").replace("\r", " ").strip()
        print("-" * 72)
        print("[%d/%d] %s · %d 字 · kinds=%s" % (i + 1, len(todo),
                                                 t.get("topic") or "", len(text),
                                                 t.get("kinds") or "-"))
        print("  %s" % text)
        # 三个分数：让你知道自己在推翻什么，不是让你跟着它标
        print("  · LLM=%s 词表=%s 模型=%s"
              % (t.get("llm") or "-", t.get("lex") or "-", t.get("model") or "-"))
        print()
        try:
            ans = input("1不 2不太 3不足 4弱 5强 | s存 u退 k规范 > ").strip().lower()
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
                print("  回退 %s" % last)
            continue
        if ans not in KEYS:
            print("  只认 1~5 / s / u / k")
            continue
        rows.append({
            "id": tid,
            "label": KEYS[ans],
            "text": text,
            "topic": t.get("topic") or "",
            "kinds": t.get("kinds") or "",
            "llm": t.get("llm") or "",
            "lex": t.get("lex") or "",
            "model": t.get("model") or "",
            "ts": time.time(),
        })
        hist.append(tid)
        if len(rows) % 10 == 0:
            save(rows)
            print("  · 已保存 %d" % len(rows))
        i += 1

    save(rows)
    print()
    print("已存 %s（%d 条）" % (LABELS, len(rows)))
    stat(tasks, {str(r["id"]): r for r in rows})


if __name__ == "__main__":
    main()
