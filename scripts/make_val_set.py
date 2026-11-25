"""生成抽象标注任务文件（300 条），给 `label_abstract.py` 用。

    python -m scripts.make_val_set              # → article/abstract/tasks.tsv

## 抽样方式（分层，不是随机）

    LLM 判正例 150 条：按 kinds 平均分层（梗化复读/乐子人/阴阳怪气/抽象/情绪爆点 各 30）
    LLM 判负例 150 条：议题语料一半 + 定向捞取一半（怀疑负例里混着正例）

`model` 列是 roberta 的概率、`lex` 是词表分 —— 标注时显示出来，
是为了让人知道自己在推翻什么，不是让人跟着它标。

正例按 kinds 平分，是为了检验「阴阳怪气」和「梗化复读」能不能合成一个二分类：
如果人工给「阴阳怪气」那 30 条的正例率明显低于「梗化复读」那 30 条，
就说明该拆标签（路径 B）。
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
OUT = ROOT / "article" / "abstract" / "tasks.tsv"
SEED = 20261117


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=300)
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args(argv)

    rows = []
    for line in LABELS.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
        except Exception:                            # noqa: BLE001
            continue
        t = (r.get("text") or "").strip()
        if len(t) < 8:
            continue
        llm = r.get("llm") or {}
        rows.append({
            "text": t[:300],
            "topic": r.get("topic") or "?",
            "llm": 1 if llm.get("abstract") else 0,
            "kinds": "、".join(llm.get("kinds") or []),
            "lex": round(float(r.get("lex_score") or 0.0), 2),
        })
    rnd = random.Random(SEED)

    pos = [r for r in rows if r["llm"] == 1]
    neg = [r for r in rows if r["llm"] == 0]
    rnd.shuffle(pos)
    rnd.shuffle(neg)
    n_pos = min(len(pos), a.n // 2)
    n_neg = min(len(neg), a.n - n_pos)

    # 正例按 kinds 平均分层：五种类型都要够，否则「拆标签」的判断没依据
    by_kind: dict[str, list[dict]] = defaultdict(list)
    for r in pos:
        by_kind[(r["kinds"].split("、")[0] or "?")].append(r)
    picked_pos: list[dict] = []
    kinds = sorted(by_kind, key=lambda k: -len(by_kind[k]))
    while len(picked_pos) < n_pos and kinds:
        for k in list(kinds):
            if by_kind[k] and len(picked_pos) < n_pos:
                picked_pos.append(by_kind[k].pop())
            if not by_kind[k]:
                kinds.remove(k)

    picked = picked_pos + neg[:n_neg]
    rnd.shuffle(picked)

    try:
        from src import abstract_model as AM
        scores = AM.predict([r["text"] for r in picked]) if AM.available() else []
    except Exception:                                # noqa: BLE001
        scores = []

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t")
        w.writerow(["id", "topic", "llm", "kinds", "lex", "model", "text"])
        for i, r in enumerate(picked, 1):
            w.writerow([i, r["topic"], r["llm"], r["kinds"], r["lex"],
                        round(scores[i - 1], 3) if i <= len(scores) else -1,
                        r["text"].replace("\n", " ")])

    print("已写 %s（%d 条）" % (out, len(picked)))
    print("  LLM 正例 %d · 负例 %d" % (sum(r["llm"] for r in picked),
                                     sum(1 - r["llm"] for r in picked)))
    print("  正例类型：" + "、".join(
        "%s %d" % (k, v) for k, v in
        Counter(r["kinds"].split("、")[0] for r in picked if r["llm"]).most_common()))
    print("  议题覆盖：%d 个" % len({r["topic"] for r in picked}))
    print()
    print("下一步：bash 抽象标注.sh")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
