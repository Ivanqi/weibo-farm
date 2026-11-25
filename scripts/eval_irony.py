"""扫反讽分类器的阈值。

`pos_weight=6` 让模型偏保守，0.5 这个阈值是从别处沿用的，不该照搬
（靶子抽取上照搬 0.5 把召回砍了一半，掉了 20 个点）。
"""
from __future__ import annotations

import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts.train_irony import load, split

THRS = (0.05, 0.10, 0.15, 0.20, 0.30, 0.40, 0.50, 0.70, 0.90)


def main():
    os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    path = os.environ.get("IRONY_OUT", "models/irony_clf")
    rows = load()
    _, va = split(rows)
    tok = AutoTokenizer.from_pretrained(path)
    m = AutoModelForSequenceClassification.from_pretrained(path).to("cuda").eval()

    scores, ys = [], []
    with torch.no_grad():
        for r in va:
            b = tok(r["text"][:600], truncation=True, max_length=160,
                    padding=True, return_tensors="pt")
            b = {k: v.to("cuda") for k, v in b.items()}
            scores.append(float(m(**b).logits.softmax(-1)[0, 1]))
            ys.append(1 if r["irony"] else 0)

    print(f"验证 {len(va)} 条 · 正 {sum(ys)}\n")
    print(f"{'阈值':>6}{'精确率':>9}{'召回率':>9}{'F1':>8}{'特异度':>9}{'判正数':>8}")
    best = (0, 0)
    for t in THRS:
        tp = sum(1 for s, y in zip(scores, ys) if s >= t and y)
        fp = sum(1 for s, y in zip(scores, ys) if s >= t and not y)
        fn = sum(1 for s, y in zip(scores, ys) if s < t and y)
        tn = sum(1 for s, y in zip(scores, ys) if s < t and not y)
        P = tp / (tp + fp) if tp + fp else 0
        R = tp / (tp + fn) if tp + fn else 0
        F = 2 * P * R / (P + R) if P + R else 0
        spec = tn / max(tn + fp, 1)
        mark = ""
        if F > best[0]:
            best = (F, t)
            mark = "  ←"
        print(f"{t:>6.2f}{P:>8.1%}{R:>9.1%}{F:>8.1%}{spec:>9.1%}{tp+fp:>8}{mark}")
    print(f"\n最好 F1 {best[0]:.1%} @ 阈值 {best[1]}")

    # 基线：全判否 / 全判是
    print(f"\n基线：全判否 F1 0.0% · 全判是 F1 "
          f"{2*sum(ys)/len(ys)/(1+sum(ys)/len(ys)):.1%}")


if __name__ == "__main__":
    main()
