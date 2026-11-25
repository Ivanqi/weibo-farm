"""用 Ciron（真人标注）训反讽模型，对照 LLM 标注训的那个。

## 为什么要换数据

ACL 2026 那篇（LLMs in Sarcasm Detection? It's elementary!）的核心发现：
模型在**合成数据**上近乎完美、在**真人口语**上塌成随机猜，
根因是 shortcut learning —— 模型抓的是生成文本的低熵统计特征，
对反讽必需的语用线索「语义盲」。

我的情况正好中招：16,000 条标注全是 DeepSeek 标的。
留出集 47.9% → 真实数据 31.8%，那个 16 个点的落差就是这篇说的 collapse。

Ciron 是微博帖子、真人标注、五档：
    1 不反讽 · 2 不太可能反讽 · 3 证据不足 · 4 弱反讽 · 5 强反讽
Fleiss' Kappa 0.470（中等一致）。8,766 条。

## 二分类怎么切

**1,2 → 非反讽；4,5 → 反讽；3 丢掉**（「证据不足」是标注者自己也不确定）。

    train  1+2 = 6,189 · 4+5 = 774 · 丢 51   → 正例 11.1%
    dev    1+2 =   773 · 4+5 =  97 · 丢  6
    test   1+2 =   772 · 4+5 =  97 · 丢  7

正例 11.1%，和我自己标那批（9.7%）几乎一样。

## 和 LLM 标注那版的对照口径

同一套代码、同一个 base model、同一个 POS_REPEAT=3 / POS_WEIGHT=3.0 / THR 扫法。
唯一变量是**标注来源**。

用法：
    "$PY" -u scripts/train_irony_ciron.py
"""
import os
import sys
import json
import random
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

import numpy as np
import torch
import torch.nn as nn
from torch.utils.data import Dataset, DataLoader
from transformers import AutoTokenizer, AutoModelForSequenceClassification

MODEL = "hfl/chinese-roberta-wwm-ext"
OUT = os.environ.get("CIRON_OUT", "models/irony_ciron")
MAX_LEN = int(os.environ.get("MAX_LEN", "192"))
BATCH = int(os.environ.get("BATCH", "16"))
EPOCHS = int(os.environ.get("EPOCHS", "4"))
LR = float(os.environ.get("LR", "3e-5"))
POS_REPEAT = int(os.environ.get("POS_REPEAT", "3"))
POS_WEIGHT = float(os.environ.get("POS_WEIGHT", "3.0"))
SEED = 20261116

DATA = "data/external/ciron"


def load(split):
    """读一个 split。label 3（证据不足）丢掉。"""
    out = []
    path = os.path.join(DATA, f"{split}.tsv")
    with open(path, encoding="utf-8") as f:
        for line in f:
            p = line.rstrip("\n").split("\t")
            if len(p) < 2:
                continue
            text, lab = p[0].strip(), p[1].strip()
            if not text or not lab.isdigit():
                continue
            n = int(lab)
            if n == 3:
                continue
            out.append({"text": text, "irony": n >= 4, "raw": n})
    return out


class DS(Dataset):
    def __init__(self, rows, tok):
        self.rows, self.tok = rows, tok

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, i):
        r = self.rows[i]
        e = self.tok(r["text"][:800], truncation=True, max_length=MAX_LEN,
                     padding="max_length", return_tensors=None)
        return {"input_ids": e["input_ids"],
                "attention_mask": e["attention_mask"],
                "labels": 1 if r["irony"] else 0}


def collate(xs):
    return {k: torch.tensor([x[k] for x in xs]) for k in xs[0]}


def evaluate_all(model, dl, dev):
    """扫 95 档阈值找最佳 F1。

    反讽模型的 sigmoid 输出整体偏低，0.5 是二分类默认值，不是它的。
    上一轮在 Windows 上就是因为固定 0.5 得到 F1=0，白跑三轮。
    """
    model.eval()
    probs, golds = [], []
    with torch.no_grad():
        for b in dl:
            b = {k: v.to(dev) for k, v in b.items()}
            p = model(**{k: v for k, v in b.items() if k != "labels"})
            probs.extend(p.logits.softmax(-1)[:, 1].tolist())
            golds.extend(b["labels"].tolist())
    best = (0.0, 0.5, 0.0, 0.0, 0.0)
    for i in range(1, 96):
        thr = i / 100.0
        tp = sum(1 for p, g in zip(probs, golds) if p >= thr and g == 1)
        fp = sum(1 for p, g in zip(probs, golds) if p >= thr and g == 0)
        fn = sum(1 for p, g in zip(probs, golds) if p < thr and g == 1)
        tn = sum(1 for p, g in zip(probs, golds) if p < thr and g == 0)
        prec = tp / (tp + fp) if tp + fp else 0.0
        rec = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
        if f1 > best[0]:
            spec = tn / (tn + fp) if tn + fp else 0.0
            best = (f1, thr, prec, rec, spec)
    return best


def main():
    t0 = time.time()
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"设备 {dev}")
    tr, va, te = load("train"), load("dev"), load("test")
    print(f"Ciron  train {len(tr)}（正 {sum(1 for r in tr if r['irony'])}）"
          f" · dev {len(va)}（正 {sum(1 for r in va if r['irony'])}）"
          f" · test {len(te)}（正 {sum(1 for r in te if r['irony'])}）")

    if POS_REPEAT > 1:
        pos = [r for r in tr if r["irony"]]
        neg = [r for r in tr if not r["irony"]]
        tr = pos * POS_REPEAT + neg
        random.Random(SEED).shuffle(tr)
        print(f"正例 ×{POS_REPEAT} → {len(tr)}（正 {len(pos)*POS_REPEAT}）")

    tok = AutoTokenizer.from_pretrained(MODEL)
    model = AutoModelForSequenceClassification.from_pretrained(
        MODEL, num_labels=2).to(dev)

    dt = DataLoader(DS(tr, tok), batch_size=BATCH, shuffle=True,
                    collate_fn=collate, drop_last=True)
    dv = DataLoader(DS(va, tok), batch_size=32, shuffle=False, collate_fn=collate)
    dte = DataLoader(DS(te, tok), batch_size=32, shuffle=False, collate_fn=collate)

    w = torch.tensor([1.0, POS_WEIGHT], dtype=torch.float, device=dev)
    lossf = nn.CrossEntropyLoss(weight=w)
    opt = torch.optim.AdamW(model.parameters(), lr=LR)
    total = EPOCHS * len(dt)
    sched = torch.optim.lr_scheduler.LambdaLR(
        opt, lambda s: max(0.0, 1.0 - s / total))

    best = 0.0
    os.makedirs(OUT, exist_ok=True)
    for ep in range(1, EPOCHS + 1):
        model.train()
        run = 0.0
        t1 = time.time()
        for i, b in enumerate(dt):
            b = {k: v.to(dev) for k, v in b.items()}
            opt.zero_grad()
            out = model(**b)
            loss = lossf(out.logits, b["labels"])
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            sched.step()
            run += loss.item()
        f1, thr, prec, rec, spec = evaluate_all(model, dv, dev)
        print(f"ep{ep} loss {run/max(1,len(dt)):.4f}  P {prec:.1%} R {rec:.1%} "
              f"F1 {f1:.1%}  阈值 {thr:.2f}  特异度 {spec:.1%}  {time.time()-t1:.0f}s",
              flush=True)
        if f1 > best:
            best = f1
            model.save_pretrained(OUT)
            tok.save_pretrained(OUT)
            print(f"  ↑ 保存（F1 {f1:.1%}）")

    # test 上用 dev 选出的阈值
    model = AutoModelForSequenceClassification.from_pretrained(OUT).to(dev)
    f1v, thrv, _, _, _ = evaluate_all(model, dv, dev)
    f1t, _, prec, rec, spec = evaluate_all(model, dte, dev)
    print(f"\n最好 dev F1 {best:.1%} · dev 最优阈值 {thrv:.2f}")
    print(f"test（用 dev 的阈值）：P {prec:.1%} R {rec:.1%} F1 {f1t:.1%} 特异度 {spec:.1%}")
    json.dump({"dev_f1": f1v, "thr": thrv, "test_f1": f1t,
               "test_prec": prec, "test_rec": rec,
               "n_train": len(tr), "n_dev": len(va), "n_test": len(te)},
              open("data/irony/ciron_metrics.json", "w"), ensure_ascii=False, indent=2)
    # 同 test 上再跑一遍 LLM 标注训的那个 —— 唯一变量是标注来源
    other = "models/irony_wsl"
    if os.path.isdir(other):
        tok2 = AutoTokenizer.from_pretrained(other)
        m2 = AutoModelForSequenceClassification.from_pretrained(other).to(dev)
        f1o, thro, po, ro, _ = evaluate_all(m2, dte, dev)
        print(f"对照 LLM 标注版（同 test）：P {po:.1%} R {ro:.1%} F1 {f1o:.1%} 阈值 {thro:.2f}")
    print(f"用时 {time.time()-t0:.0f}s → {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
