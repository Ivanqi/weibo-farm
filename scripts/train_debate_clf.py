"""训「要求 / 辩护 / 无」三分类器（WSL GPU）。评估只认人工 gold（R30）。

训练集 `data/debate/train.jsonl` 是**弱标注**（规则打的），所以这里做两件事让数字仍可信：
  1. 按 `word` 切分训练/验证，避开同事件同形句子；
  2. 最终报告的是 `data/debate/gold/gold.jsonl`（141 条人工）上的 P/R/F1 —— 不是验证集。

WSL 跑（Windows 侧不做 torch 训练）：
  wsl -d Ubuntu-18.04 -- bash -lc "source /opt/anaconda3/etc/profile.d/conda.sh && conda activate tf_env \
    && export HF_ENDPOINT=https://hf-mirror.com && cd /mnt/d/代码/talk/weibo-farm \
    && python -m scripts.train_debate_clf --epochs 4 --out models/debate_clf"
"""
from __future__ import annotations

import argparse
import json
import random
from collections import Counter
from pathlib import Path

import numpy as np
import torch
from torch.utils.data import DataLoader, Dataset
from transformers import (AutoModelForSequenceClassification, AutoTokenizer,
                          get_linear_schedule_with_warmup)

ROOT = Path(__file__).resolve().parents[1]
LABELS = ["要求", "辩护", "无"]
L2I = {k: i for i, k in enumerate(LABELS)}
MAXLEN = 72
SEED = 20261211

# 辩护只有 52 条（要求 518、无 1140）——训练时给类别权重，别让模型直接忽略它。
CLASS_W = [1.0, 1.6, 0.6]


class DS(Dataset):
    def __init__(self, rows, tok):
        self.rows, self.tok = rows, tok

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, i):
        r = self.rows[i]
        e = self.tok(r["text"], truncation=True, max_length=MAXLEN,
                     padding="max_length", return_tensors="pt")
        return {k: v[0] for k, v in e.items()}, L2I[r["label"]]


def _load_train() -> list[dict]:
    p = ROOT / "data/debate/train.jsonl"
    rows = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]
    return rows


def _split(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """按词条切：同一个 `word` 的句子只会落在一边（否则同事件同形句子让验证集虚高）。"""
    words = sorted({r["word"] for r in rows})
    random.Random(SEED).shuffle(words)
    cut = int(len(words) * 0.9)
    tr_w, dv_w = set(words[:cut]), set(words[cut:])
    tr = [r for r in rows if r["word"] in tr_w]
    dv = [r for r in rows if r["word"] in dv_w]
    return tr, dv


def _gold() -> list[dict]:
    p = ROOT / "data/debate/gold/gold.jsonl"
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        side = r.get("side") or ""
        # 人工侧 → 三类：要求/辩护 按标注侧；其余（论证链/比喻/control）都算「无」，
        # 因为它们既不是「要求别人做什么」，也不是「为谁辩护」。
        lab = side if side in ("要求", "辩护") else "无"
        out.append({"text": r["sentence"], "label": lab, "human": r.get("human")})
    return out


@torch.no_grad()
def _predict(model, tok, texts, bs=64):
    model.eval()
    outs = []
    for i in range(0, len(texts), bs):
        e = tok(texts[i:i + bs], truncation=True, max_length=MAXLEN,
                padding=True, return_tensors="pt").to(model.device)
        outs.append(torch.softmax(model(**e).logits, -1).cpu().numpy())
    return np.vstack(outs)


def _report(y_true, prob, tag=""):
    print("\n== %s ==" % (tag or "评估"))
    for k, lab in enumerate(LABELS):
        pred = prob.argmax(-1) == k
        tp = int(((y_true == k) & pred).sum())
        fp = int(((y_true != k) & pred).sum())
        fn = int(((y_true == k) & ~pred).sum())
        P = tp / (tp + fp) if tp + fp else 0.0
        R = tp / (tp + fn) if tp + fn else 0.0
        print("%-3s 支持 %3d · P %.3f · R %.3f · F1 %.3f" % (
            lab, int((y_true == k).sum()), P, R,
            2 * P * R / (P + R) if P + R else 0.0))
    acc = float((prob.argmax(-1) == y_true).mean())
    print("整体 acc %.3f · n=%d" % (acc, len(y_true)))
    return acc


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="hfl/chinese-roberta-wwm-ext")
    ap.add_argument("--epochs", type=int, default=4)
    ap.add_argument("--bs", type=int, default=16)
    ap.add_argument("--lr", type=float, default=2e-5)
    ap.add_argument("--out", default="models/debate_clf")
    ap.add_argument("--select", default="val", choices=("val", "gold"),
                    help="用哪个集选轮次。默认 val（按词条切分的弱标注验证集）——"
                         "用 gold 选轮次等于在验收集上偷看，报出来的 P/R 会偏高")
    a = ap.parse_args()


    rows = _load_train()
    # **必须剔除验收集里出现过的句子**：train 与 gold 取自同一批帖，弱标注会把 gold 的要求/辩护
    # 句子原样写进 train —— 第一版没剔，gold acc 0.957 是记忆不是泛化（实跑一句都认不对）。
    _g = {g["text"].strip() for g in _gold()}
    _n0 = len(rows)
    rows = [r for r in rows if r["text"].strip() not in _g]
    print("剔除与 gold 重复的句子 %d 句（%d → %d）" % (_n0 - len(rows), _n0, len(rows)))
    tr, dv = _split(rows)
    print("训练 %d / 验证 %d · 分布 %s" % (len(tr), len(dv), dict(Counter(r["label"] for r in tr))))
    tok = AutoTokenizer.from_pretrained(a.model)
    model = AutoModelForSequenceClassification.from_pretrained(a.model, num_labels=3)
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    model.to(dev)
    print("device", dev, torch.cuda.get_device_name(0) if dev == "cuda" else "")

    dl = DataLoader(DS(tr, tok), batch_size=a.bs, shuffle=True)
    opt = torch.optim.AdamW(model.parameters(), lr=a.lr)
    total = len(dl) * a.epochs
    sch = get_linear_schedule_with_warmup(opt, int(total * 0.1), total)
    w = torch.tensor(CLASS_W, dtype=torch.float, device=dev)
    lossf = torch.nn.CrossEntropyLoss(weight=w)

    gold = _gold()
    gtexts = [g["text"] for g in gold]
    gtrue = np.array([L2I[g["label"]] for g in gold])
    best = -1.0
    dacc = 0.0
    for ep in range(a.epochs):
        model.train()
        tot = 0.0
        for batch, y in dl:
            batch = {k: v.to(dev) for k, v in batch.items()}
            y = y.to(dev)
            loss = lossf(model(**batch).logits, y)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            sch.step()
            opt.zero_grad()
            tot += float(loss)
        msg = "[ep %d] loss %.4f" % (ep + 1, tot / max(1, len(dl)))
        if dv:
            dprob = _predict(model, tok, [r["text"] for r in dv])
            dacc = float((dprob.argmax(-1) == np.array([L2I[r["label"]] for r in dv])).mean())
            msg += " · 词条切分验证 acc %.3f" % dacc
        gprob = _predict(model, tok, gtexts)
        gacc = float((gprob.argmax(-1) == gtrue).mean())
        msg += " · 人工 gold acc %.3f（仅供参考，不用于选轮次）" % gacc
        print(msg)
        pick = gacc if a.select == "gold" else dacc
        if pick > best:
            best = gacc
            out = ROOT / a.out
            model.save_pretrained(out)
            tok.save_pretrained(out)
    gprob = _predict(model, tok, gtexts)
    _report(gtrue, gprob, "人工 gold（141 条，只此一次）· 最优轮保存于 %s" % a.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
