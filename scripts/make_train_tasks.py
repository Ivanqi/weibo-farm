"""生成**训练用**标注任务（默认 1,000 条），和校验集严格不重叠。

    python -m scripts.make_val_set                       # 校验集 300（已有）
    python -m scripts.make_train_tasks                   # 训练集 1,000
    python -m scripts.make_train_tasks --n 500           # 先标 500 试试

## 抽样策略：优先「分歧样本」

随机抽样里大部分是「LLM 和模型都判对」的容易样本，标它们对模型没有增量。
这 1,000 条按 60/40 混：

    60%  分歧样本   LLM 判定 ≠ 模型判定（阈值 0.25），或模型分落在 0.2~0.8 的灰色地带
    40%  随机样本   保证覆盖各种类型，不让训练集只长成「边界样本」

## 和校验集隔离

已标注的 300 条（`tasks.tsv` + `val_labels.jsonl`）按归一化文本排除，
否则训练集里出现校验集内容，F1 又会虚高（v2 就是这么废掉的）。

## 标注方式

    bash 抽象标注.sh --tasks article/abstract/tasks_train.tsv
    bash 抽象标注.sh --tasks article/abstract/tasks_train.tsv --stat
    bash 抽象标注.sh --tasks article/abstract/tasks_train.tsv --limit 50
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import abstract as A                       # noqa: E402

LABELS = ROOT / "article" / "abstract" / "labels.jsonl"
VAL_TASKS = ROOT / "article" / "abstract" / "tasks.tsv"
OUT = ROOT / "article" / "abstract" / "tasks_train.tsv"
SEED = 20261117


def _key(t: str) -> str:
    return A._norm_key(t)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=1000)
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--disagree", type=float, default=0.6, help="分歧样本占比")
    ap.add_argument("--model-thr", type=float, default=0.25)
    a = ap.parse_args(argv)

    # 1) 排除校验集
    val_keys = set()
    if VAL_TASKS.exists():
        for r in csv.DictReader(VAL_TASKS.open(encoding="utf-8"), delimiter="\t"):
            if r.get("text"):
                val_keys.add(_key(r["text"]))
    print("校验集文本 %d 条，将全部排除" % len(val_keys))

    # 2) 读全部伪标签
    rows = []
    for line in LABELS.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
        except Exception:                            # noqa: BLE001
            continue
        t = (r.get("text") or "").strip()
        if len(t) < 8 or _key(t) in val_keys:
            continue
        llm = r.get("llm") or {}
        rows.append({
            "text": t[:300],
            "topic": r.get("topic") or "?",
            "llm": 1 if llm.get("abstract") else 0,
            "kinds": "、".join(llm.get("kinds") or []),
            "lex": round(float(r.get("lex_score") or 0.0), 2),
        })
    print("候选样本 %d 条（已排除校验集）" % len(rows))

    # 3) 模型分（用来找灰色地带和分歧）
    try:
        from src import abstract_model as AM
        probs = AM.predict([r["text"] for r in rows],
                           contexts=A.neighbors([r["text"] for r in rows])) \
            if AM.available() else []
    except Exception:                                # noqa: BLE001
        probs = []
    for i, r in enumerate(rows):
        r["model"] = round(probs[i], 3) if i < len(probs) else -1

    # 4) 分两池抽
    gray, rest = [], []
    for r in rows:
        m = r["model"]
        disagree = m >= 0 and ((1 if m >= a.model_thr else 0) != r["llm"])
        middle = m >= 0 and 0.20 <= m <= 0.80
        (gray if (disagree or middle) else rest).append(r)
    print("分歧/灰色 %d 条 · 其余 %d 条" % (len(gray), len(rest)))

    rnd = random.Random(SEED)
    rnd.shuffle(gray)
    rnd.shuffle(rest)
    n_gray = int(a.n * a.disagree)
    picked = gray[:n_gray] + rest[: a.n - n_gray]
    rnd.shuffle(picked)

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t")
        w.writerow(["id", "topic", "llm", "kinds", "lex", "model", "text"])
        for i, r in enumerate(picked, 1):
            w.writerow([i, r["topic"], r["llm"], r["kinds"], r["lex"],
                        r["model"], r["text"].replace("\n", " ")])

    print()
    print("已写 %s（%d 条）" % (out, len(picked)))
    print("  LLM 正例 %d · 负例 %d" % (sum(r["llm"] for r in picked),
                                     sum(1 - r["llm"] for r in picked)))
    print("  类型：" + "、".join("%s %d" % (k, v) for k, v in
                               Counter(r["kinds"].split("、")[0] for r in picked)
                               .most_common(6)))
    print("  议题覆盖 %d 个" % len({r["topic"] for r in picked}))
    print()
    print("开始标：bash 抽象标注.sh --tasks article/abstract/tasks_train.tsv")
    print("  中断后接着标：同上（默认从断点续）")
    print("  看进度：      bash 抽象标注.sh --tasks article/abstract/tasks_train.tsv --stat")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
