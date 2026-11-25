"""预设句级分类器：判一句话有没有预设。

为什么做句级二分类而不是 BIO 标 span：
  L2（语篇级框架植入）只需要两件事 ——「这条帖有没有预设」+「预设说的是谁」。
  前半句是二分类；后半句复用 `attitude.extract()` 抽实体（已验证方向 F1 74.4%）。
  用 BIO 标「预设内容短语」等于把自由文本生成塞进标注，而且 L2 用不到。

数据：`data/presup/labels_4k.jsonl`（LLM 标，4,000 条 · 37.3% 有预设）。
切分：按 mid 切 10% 留出（同一个号/同一话题的帖文风相近，随机切会让验证集是训练集近邻）。

用法（WSL）：
  cd /mnt/d/代码/talk/weibo-farm
  HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \\
    PRESUP_OUT_DIR=models/presup_clf /opt/anaconda3/envs/tf_env/bin/python \\
    -u -m scripts.train_presup
"""
from __future__ import annotations

import json
import os
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np                                          # noqa: E402
import torch                                                # noqa: E402
import torch.nn as nn                                       # noqa: E402
from torch.utils.data import DataLoader, Dataset            # noqa: E402
from transformers import (AutoModelForSequenceClassification,  # noqa: E402
                          AutoTokenizer)

MODEL = os.environ.get("PRESUP_BASE", "hfl/chinese-roberta-wwm-ext")
OUT_DIR = os.environ.get("PRESUP_OUT_DIR", "models/presup_clf")
DATA = os.environ.get("PRESUP_DATA", "data/presup/labels_4k.jsonl")
MAX_LEN = int(os.environ.get("PRESUP_MAXLEN", "192"))
EPOCHS = int(os.environ.get("EPOCHS", "4"))
BATCH = int(os.environ.get("BATCH", "16"))
LR = float(os.environ.get("LR", "2e-5"))
HOLDOUT = float(os.environ.get("HOLDOUT", "0.1"))
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
# 4 GB 卡在 evaluate() 上崩过一次（train 跑完 218 批都没事，验证 batch 32 + max_len 256
# 直接 `CUDA error: unknown error`）。验证 batch 单独压到 8。
EVAL_BATCH = int(os.environ.get("EVAL_BATCH", "8"))


def load(path: str) -> list[dict]:
    rows = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            t = (r.get("text") or "").strip()
            if len(t) < 8:
                continue
            rows.append({"mid": str(r.get("mid") or ""), "text": t,
                         "y": 1 if r.get("items") else 0})
    return rows


def split(rows: list[dict], frac: float, seed: int = 20261124):
    """按 mid 切。同一个 mid 不会同时出现在训练和验证里。"""
    rnd = random.Random(seed)
    mids = sorted({r["mid"] for r in rows})
    rnd.shuffle(mids)
    hold = set(mids[:max(1, int(len(mids) * frac))])
    tr = [r for r in rows if r["mid"] not in hold]
    va = [r for r in rows if r["mid"] in hold]
    return tr, va


class DS(Dataset):
    def __init__(self, rows, tok):
        self.rows = rows
        self.tok = tok

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, i):
        r = self.rows[i]
        e = self.tok(r["text"][:1200], truncation=True, max_length=MAX_LEN,
                     padding="max_length", return_tensors=None)
        return {"input_ids": e["input_ids"],
                "attention_mask": e["attention_mask"],
                "labels": r["y"]}


def collate(xs):
    k = xs[0].keys()
    return {key: torch.tensor([x[key] for x in xs]) for key in k}


@torch.no_grad()
def evaluate(model, dl, criterion):
    model.eval()
    tp = fp = fn = tn = 0
    loss_sum = 0.0
    for b in dl:
        b = {k: v.to(DEVICE) for k, v in b.items()}
        out = model(input_ids=b["input_ids"],
                    attention_mask=b["attention_mask"])
        loss = criterion(out.logits, b["labels"])
        loss_sum += loss.item() * len(b["labels"])
        pred = out.logits.argmax(-1).cpu().tolist()
        gold = b["labels"].cpu().tolist()
        for p, g in zip(pred, gold):
            if p == 1 and g == 1:
                tp += 1
            elif p == 1 and g == 0:
                fp += 1
            elif p == 0 and g == 1:
                fn += 1
            else:
                tn += 1
    P = tp / max(tp + fp, 1)
    R = tp / max(tp + fn, 1)
    F = 2 * P * R / max(P + R, 1e-9)
    spec = tn / max(tn + fp, 1)
    return {"loss": loss_sum / max(len(dl.dataset), 1),
            "P": P, "R": R, "F1": F, "spec": spec,
            "tp": tp, "fp": fp, "fn": fn, "tn": tn}


def train() -> None:
    rows = load(DATA)
    tr, va = split(rows, HOLDOUT)
    npos_tr = sum(r["y"] for r in tr)
    npos_va = sum(r["y"] for r in va)
    print(f"数据 {len(rows)} 条 · 正例 {sum(r['y'] for r in rows)} "
          f"({100*sum(r['y'] for r in rows)/max(len(rows),1):.1f}%)")
    print(f"训练 {len(tr)}（正 {npos_tr}） · 验证 {len(va)}（正 {npos_va}）")

    tok = AutoTokenizer.from_pretrained(MODEL)
    model = AutoModelForSequenceClassification.from_pretrained(
        MODEL, num_labels=2).to(DEVICE)

    dl_tr = DataLoader(DS(tr, tok), batch_size=BATCH, shuffle=True,
                       collate_fn=collate)
    dl_va = DataLoader(DS(va, tok), batch_size=EVAL_BATCH, shuffle=False,
                       collate_fn=collate)

    # 1:1.68 不算太偏，pos_weight 只给 1.3 —— 靶子那轮试过，
    # 权重给大了（9.0）模型直接塌成常数
    w = torch.tensor([1.0, float(os.environ.get("POS_W", "1.3"))]).to(DEVICE)
    criterion = nn.CrossEntropyLoss(weight=w)
    opt = torch.optim.AdamW(model.parameters(), lr=LR, weight_decay=0.01)
    total = len(dl_tr) * EPOCHS
    sched = torch.optim.lr_scheduler.LinearLR(
        opt, start_factor=1.0, end_factor=0.1, total_iters=max(total, 1))

    Path(OUT_DIR).mkdir(parents=True, exist_ok=True)
    best = -1.0
    for ep in range(1, EPOCHS + 1):
        model.train()
        t0 = time.time()
        run = 0.0
        for i, b in enumerate(dl_tr, 1):
            b = {k: v.to(DEVICE) for k, v in b.items()}
            out = model(input_ids=b["input_ids"],
                        attention_mask=b["attention_mask"])
            loss = criterion(out.logits, b["labels"])
            opt.zero_grad()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            sched.step()
            run += loss.item()
            if i % 40 == 0:
                print(f"  ep{ep} {i}/{len(dl_tr)} loss {run/i:.4f}", flush=True)

        m = evaluate(model, dl_va, criterion)
        dt = time.time() - t0
        print(f"ep{ep} loss {m['loss']:.4f}  P {m['P']:.1%} R {m['R']:.1%} "
              f"F1 {m['F1']:.1%}  特异度 {m['spec']:.1%}  "
              f"tp{m['tp']} fp{m['fp']} fn{m['fn']} tn{m['tn']}  {dt:.0f}s",
              flush=True)
        if m["F1"] > best:
            best = m["F1"]
            model.save_pretrained(OUT_DIR)
            tok.save_pretrained(OUT_DIR)
            print(f"  ↑ 保存（F1 {best:.1%}）", flush=True)
    print(f"最好 F1 {best:.1%}")


if __name__ == "__main__":
    train()
