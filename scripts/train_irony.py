"""训反讽二分类器。

## 为什么是句级二分类不是 BIO

反讽是**整句属性**（「真是个好领导」整句是反讽，不是某个词是反讽）。
靶子抽取要 BIO 是因为「骂谁」落在具体片段上；反讽没有片段。

## 数据

`data/irony/labels.jsonl`：3,614 条 LLM 标注，反讽 222（6.1%）。
形态：夸反 93 / 反问 72 / 误读 47 / 假赞同 10。

**正例少是这个任务的硬约束** —— 语料里反讽本来就稀。用 `pos_weight`
不做重采样：上采样会让模型把「像反讽的词」全判成正，精确率塌掉
（靶子抽那轮验证过）。喂的负例**不砍**（每多一条负例，模型多见到一个不
同的「看起来像反讽但不是」的句式），只把正例按 `POS_WEIGHT` 加权。

## 切分

按话题切，不随机切。同一话题的帖子用词高度相似，随机切让验证集全是
训练集近邻 —— 靶子抽取上踩过，F1 虚高 5~10 点。
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

MODEL = "hfl/chinese-roberta-wwm-ext"
OUT_DIR = os.environ.get("IRONY_OUT", "models/irony_clf")
MAX_LEN = int(os.environ.get("MAX_LEN", "256"))
POS_REPEAT = int(os.environ.get("POS_REPEAT", "3"))
SRC_FILTER = os.environ.get("IRONY_SRC", "")
EPOCHS = int(os.environ.get("EPOCHS", "4"))
BATCH = int(os.environ.get("BATCH", "4"))
LR = 3e-5


def load(path: str = "data/irony/labels.jsonl") -> list[dict]:
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("irony") is None:
                continue
            t = (r.get("text") or "").strip()
            if len(t) < 8:
                continue
            # 按来源过滤。llm2 那批（有 topic）是第一批标的，质量好；
            # texts.txt 那批（无 topic）把「反问」误当成反讽，会污染训练。
            if SRC_FILTER == "topic" and not r.get("topic"):
                continue
            if SRC_FILTER == "file" and r.get("topic"):
                continue
            out.append(r)
    return out


def split(rows: list[dict], seed: int = 20261112, frac: float = 0.2):
    """按话题切。没有 topic 的（从 llm2 来的有，events 来的没有）单独分桶。"""
    import random
    # 没有 topic 的行（texts.txt 那批全没有）必须各自成桶，否则全落进
    # 「（无话题）」一个桶 → 整桶被切成验证集，训练集只剩几百条。
    # 02:11 那轮就是这么崩的：训练 461 条 / 验证 15,539 条。
    def bucket(r):
        t = r.get("topic") or ""
        return t if t else f"mid:{r.get('mid') or id(r)}"

    topics = sorted({bucket(r) for r in rows})
    rnd = random.Random(seed)
    hold = set(rnd.sample(topics, max(1, int(len(topics) * frac))))
    tr = [r for r in rows if bucket(r) not in hold]
    va = [r for r in rows if bucket(r) in hold]
    return tr, va


def main():
    os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
    import torch
    import torch.nn as nn
    from torch.utils.data import DataLoader, Dataset
    from transformers import (AutoModelForSequenceClassification, AutoTokenizer,
                              DataCollatorWithPadding)

    dev = "cuda" if torch.cuda.is_available() else "cpu"
    rows = load()
    tr, va = split(rows)
    tok = AutoTokenizer.from_pretrained(MODEL)
    n_pos = sum(1 for r in rows if r["irony"])
    print(f"数据 {len(rows)} 条 · 反讽 {n_pos} ({n_pos/len(rows):.1%})")
    print(f"训练 {len(tr)}（正 {sum(1 for r in tr if r['irony'])}） · "
          f"验证 {len(va)}（正 {sum(1 for r in va if r['irony'])}）")

    class DS(Dataset):
        def __init__(self, rs):
            self.rs = rs

        def __len__(self):
            return len(self.rs)

        def __getitem__(self, i):
            r = self.rs[i]
            # 不打 padding —— 交给 DataCollatorWithPadding。
            # 第一版写 padding="max_length" + return_tensors=None，DataLoader 的
            # 默认 collate 原样保留 list，训练循环 `.to(dev)` 直接
            # AttributeError: 'list' object has no attribute 'to'
            # padding="max_length" 而不是让 collator 按 batch 内最长 pad ——
            # 长度固定，显存分配的形状就固定，不会因为某个 batch 突然变长而
            # 触发重分配（4 GB 卡上这是 `illegal memory access` 的常见来源）。
            e = tok(r["text"][:800], truncation=True, max_length=MAX_LEN,
                    padding="max_length", return_tensors=None)
            e["labels"] = 1 if r["irony"] else 0
            return e

    # 正例重采样。13:18 那轮实验（200 正 + 600 负）：
    #   基线 1:3 无权重 → 正负分差 +0.0018（等于没学）
    #   1:3 + pos_w=3 + clip1.0 → 差 +0.1221（最好）
    #   1:9 + pos_w=9 + clip3.0 → 差 -0.0002（模型输出常数，完全塌）
    # 结论：正负比压到 1:3 比加大 pos_weight 有效得多。
    if POS_REPEAT > 1:
        pos_part = [r for r in tr if r.get("irony")]
        neg_part = [r for r in tr if not r.get("irony")]
        tr = pos_part * POS_REPEAT + neg_part
        import random as _rnd2
        _rnd2.Random(20261114).shuffle(tr)
        print(f"正例 ×{POS_REPEAT} → 训练 {len(tr)}（正 {len(pos_part)*POS_REPEAT}）")

    model = AutoModelForSequenceClassification.from_pretrained(
        MODEL, num_labels=2).to(dev)
    pos_w = torch.tensor([1.0, float(os.environ.get("POS_WEIGHT", "6"))]).to(dev)
    lossf = nn.CrossEntropyLoss(weight=pos_w)
    opt = torch.optim.AdamW(model.parameters(), lr=LR)
    dl = DataLoader(DS(tr), batch_size=BATCH, shuffle=True, collate_fn=lambda xs: {k: torch.tensor([x[k] for x in xs]) for k in xs[0]})
    dv = DataLoader(DS(va), batch_size=16, collate_fn=lambda xs: {k: torch.tensor([x[k] for x in xs]) for k in xs[0]})

    def evaluate_all():
        """扫阈值找最佳 F1。
        固定 thr=0.5 在加权训练下必然 F1=0 —— 实测 pos_w=3 训练出的模型
        正例中位 0.1433、负例 0.0212，两个都 < 0.5。
        反讽这一类模型的 sigmoid 输出整体偏低，0.5 是二分类的默认值，不是它的。"""
        model.eval()
        ps, ys = [], []
        with torch.no_grad():
            for b in dv:
                y = b.pop("labels").to(dev)
                b = {k: v.to(dev) for k, v in b.items()}
                p = model(**b).logits.softmax(-1)[:, 1]
                ps.extend(p.tolist()); ys.extend(y.tolist())
        best = (0.0, 0.5, 0.0, 0.0)
        for thr in [x / 100 for x in range(1, 96)]:
            tp = fp = fn = tn = 0
            for pi, yi in zip(ps, ys):
                pred = 1 if pi >= thr else 0
                if pred and yi: tp += 1
                elif pred: fp += 1
                elif yi: fn += 1
                else: tn += 1
            P = tp / (tp + fp) if tp + fp else 0
            R = tp / (tp + fn) if tp + fn else 0
            F = 2 * P * R / (P + R) if P + R else 0
            if F > best[0]:
                best = (F, thr, P, R)
        return best, tn / (tn + fp) if (tn + fp) else 0

    def evaluate(thr=0.5):
        model.eval()
        tp = fp = fn = tn = 0
        with torch.no_grad():
            for b in dv:
                y = b.pop("labels").to(dev)
                b = {k: v.to(dev) for k, v in b.items()}
                p = model(**b).logits.softmax(-1)[:, 1]
                for pi, yi in zip(p.tolist(), y.tolist()):
                    pred = 1 if pi >= thr else 0
                    if pred and yi:
                        tp += 1
                    elif pred:
                        fp += 1
                    elif yi:
                        fn += 1
                    else:
                        tn += 1
        P = tp / (tp + fp) if tp + fp else 0
        R = tp / (tp + fn) if tp + fn else 0
        F = 2 * P * R / (P + R) if P + R else 0
        return P, R, F, tn / max(tn + fp, 1)

    best = 0.0
    os.makedirs(OUT_DIR, exist_ok=True)
    for ep in range(1, EPOCHS + 1):
        model.train()
        tot = n = 0
        for b in dl:
            y = b.pop("labels").to(dev)
            b = {k: v.to(dev) for k, v in b.items()}
            out = model(**b)
            loss = lossf(out.logits, y)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            opt.zero_grad()
            tot += loss.item()
            n += 1

        (F, bthr, P, R), spec = evaluate_all()
        print(f"ep{ep} loss {tot/n:.4f}  P {P:.1%} R {R:.1%} F1 {F:.1%}  阈值 {bthr:.2f}  特异度 {spec:.1%}")
        if F > best:
            best = F
            model.save_pretrained(OUT_DIR)
            tok.save_pretrained(OUT_DIR)
            print(f"  ↑ 保存（F1 {F:.1%}）")
    print(f"最好 F1 {best:.1%}")


if __name__ == "__main__":
    main()
