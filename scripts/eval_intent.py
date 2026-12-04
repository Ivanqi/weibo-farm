"""用人工核验集评 `models/intent_clf`（这是唯一能当交付依据的数字）。

为什么必须人标：教师标签是 DeepSeek 按我写的 rubric 打的，学生在同一套 rubric 上
拿高分不代表它对人有用——`denial_clf` 曾报 F1 0.985，实际只是把「有没有辟谣词」
这条规则学了出来。人工集是唯一不共享这个偏差的尺子。

用法：
    python -m scripts.eval_intent                     # 默认 data/intent/val_labels.jsonl
    python -m scripts.eval_intent --model models/intent_clf --show 15
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

VAL = ROOT / "data" / "intent" / "val_labels.jsonl"
MERGE = {"self_moralize": "moral_credit", "victim_credit": "moral_credit"}
LABELS = ("assert", "mock", "accuse", "promo", "seek_validation", "flex", "moral_credit")


def load_human(path: Path) -> list[dict]:
    rows: list[dict] = []
    for line in path.open(encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except Exception:                                  # noqa: BLE001
            continue
        gold = MERGE.get(r.get("intent") or "", r.get("intent") or "")
        txt = (r.get("text") or "").strip()
        if gold not in LABELS or len(txt) < 8:
            continue                                    # 「判不出」与太短的不进评测
        rows.append({"text": txt, "gold": gold, "id": r.get("id")})
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=str(ROOT / "models" / "intent_clf"))
    ap.add_argument("--labels", default=str(VAL))
    ap.add_argument("--show", type=int, default=0, help="打印 N 条判错的样例")
    a = ap.parse_args()

    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    rows = load_human(Path(a.labels))
    if not rows:
        print("人工集为空：先跑 bash 意图标注.sh")
        return 1
    tok = AutoTokenizer.from_pretrained(a.model)
    model = AutoModelForSequenceClassification.from_pretrained(a.model)
    model.eval()

    preds: list[str] = []
    with torch.no_grad():
        for i in range(0, len(rows), 16):
            batch = rows[i:i + 16]
            enc = tok([r["text"] for r in batch], truncation=True, max_length=160,
                      padding=True, return_tensors="pt")
            logits = model(**enc).logits
            idx = logits.argmax(dim=-1).tolist()
            preds += [LABELS[k] if k < len(LABELS) else "?" for k in idx]

    gold_c = collections.Counter(r["gold"] for r in rows)
    pred_c = collections.Counter(preds)
    hit_c = collections.Counter(r["gold"] for r, p in zip(rows, preds) if r["gold"] == p)
    print("人工集 %d 条（不含「判不出」）" % len(rows))
    print("\n%-16s %4s %6s %6s %6s" % ("标签", "n", "P", "R", "命中"))
    macro = 0.0
    n_cls = 0
    for k in LABELS:
        n = gold_c.get(k, 0)
        if not n:
            continue
        p = hit_c.get(k, 0) / max(pred_c.get(k, 0), 1)
        r = hit_c.get(k, 0) / n
        macro += r
        n_cls += 1
        print("%-16s %4d %6.2f %6.2f %6d" % (k, n, p, r, hit_c.get(k, 0)))
    acc = sum(1 for r, p in zip(rows, preds) if r["gold"] == p) / len(rows)
    print("\n准确率 %.3f · 宏平均召回 %.3f（%d 类）" % (acc, macro / max(n_cls, 1), n_cls))

    # 混淆矩阵（只看有人工样本的类）
    cols = [k for k in LABELS if gold_c.get(k)]
    print("\n混淆（行=人工，列=模型）：")
    print("%-16s" % "" + "".join("%10s" % c[:9] for c in cols))
    for g in cols:
        line = "%-16s" % g
        for c in cols:
            v = sum(1 for r, p in zip(rows, preds) if r["gold"] == g and p == c)
            line += "%10d" % v
        print(line)

    if a.show:
        print("\n判错样例（前 %d 条）：" % a.show)
        n = 0
        for r, p in zip(rows, preds):
            if r["gold"] == p:
                continue
            n += 1
            print("  [人工 %s / 模型 %s] %s" % (r["gold"], p, r["text"][:70].replace("\n", " ")))
            if n >= a.show:
                break
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
