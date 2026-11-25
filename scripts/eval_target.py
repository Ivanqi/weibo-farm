"""靶子抽取的端到端评估：一条帖抽出的靶子集合 vs 标注集合。

前面所有数字都是**候选级**的（19,644 个候选里哪几个是正的）。
用户真正关心的是**句级**：给一条帖，抽出来的靶子对不对。

## 切分说明

模型训练时按 pair 切了 10% 做验证，但一条帖有多个候选 ——
同一句会同时出现在训练和验证里（只换了候选词）。
所以这里的数字会比候选级**偏高**，是「同一批帖内」的上界。
真正的样本外测试需要另外一批没参与标注的帖。
"""
import json
import os
import sys

import torch
from transformers import AutoModelForSequenceClassification, AutoTokenizer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts.llm_target import load_jsonl
from src import cand

MODEL = "models/target_clf"
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
# 候选变多后 batch 128 会 OOM（4 GB 卡）：CUDA error: unknown error
BATCH = 48


def match(a: str, b: str) -> bool:
    a, b = (a or "").strip(), (b or "").strip()
    if not a or not b:
        return False
    return a == b or a in b or b in a


def score_set(got: list[str], want: list[str]) -> tuple[int, int, int]:
    """集合匹配：多对一算一次（一条帖里重复的靶子不重复计）。"""
    g, w = list(got), list(want)
    tp = 0
    for x in list(w):
        for y in g:
            if match(x, y):
                tp += 1
                w.remove(x)
                g.remove(y)
                break
    return tp, len(g), len(w)


def main():
    rows = [r for r in load_jsonl("data/target/llm.jsonl") if (r.get("text") or "").strip()]
    tok = AutoTokenizer.from_pretrained(MODEL)
    model = AutoModelForSequenceClassification.from_pretrained(MODEL).to(DEVICE).eval()
    print(f"设备 {DEVICE} · 样本 {len(rows)} 条")

    for thr in (0.3, 0.5, 0.7):
        TP = FP = FN = 0
        any_hit = any_true = 0
        empty_ok = 0
        empty_true = 0
        for i in range(0, len(rows), 32):
            chunk = rows[i:i + 32]
            pairs = []
            for r in chunk:
                cs = [c[0] for c in cand.candidates(r["text"])]
                for c in cs:
                    pairs.append((r["text"], c))
            if not pairs:
                continue
            with torch.no_grad():
                probs = []
                for j in range(0, len(pairs), BATCH):
                    b = pairs[j:j + BATCH]
                    enc = tok([t for t, _ in b], [w for _, w in b],
                              truncation=True, max_length=192,
                              padding=True, return_tensors="pt")
                    enc = {k: v.to(DEVICE) for k, v in enc.items()}
                    probs += torch.softmax(model(**enc).logits, -1)[:, 1].tolist()
            k = 0
            for r in chunk:
                n = len(cand.candidates(r["text"]))
                got = [pairs[k + x][1] for x in range(n) if probs[k + x] >= thr]
                k += n
                want = [t["entity"] for t in r["targets"]]
                tp, fp, fn = score_set(got, want)
                TP += tp
                FP += fp
                FN += fn
                if want:
                    any_true += 1
                    any_hit += 1 if tp else 0
                else:
                    empty_true += 1
                    empty_ok += 1 if not got else 0
        P = TP / (TP + FP) if TP + FP else 0
        R = TP / (TP + FN) if TP + FN else 0
        F = 2 * P * R / (P + R) if P + R else 0
        print(f"\nthr {thr}")
        print(f"  集合级  P {P:.1%}  R {R:.1%}  F1 {F:.1%}   (tp {TP} fp {FP} fn {FN})")
        print(f"  有靶子的帖 {any_true} 条 · 至少抽对一个 {any_hit} ({any_hit/max(any_true,1)*100:.1f}%)")
        print(f"  无靶子的帖 {empty_true} 条 · 正确留空 {empty_ok} ({empty_ok/max(empty_true,1)*100:.1f}%)")


if __name__ == "__main__":
    main()
