"""训练「意图」八分类（flex / self_moralize / victim_credit / seek_validation /
accuse / mock / assert / promo）。

数据：`data/intent/llm_labels.jsonl` —— DeepSeek 按七标签 rubric 打的弱标签。
底座：`hfl/chinese-roberta-wwm-ext`（本机连不上 HF，用本地缓存 + offline 模式）。

与 `src/intent.py`（规则版）的关系：规则版是「词表 + 结构」，变体一换就漏；
这里训的是同一个分类目标的学生模型，把「他图什么」的语义泛化出来。
规则版保留为特征与兜底（`intent_rule`），模型上线后 `intent` 以模型为准。

**切分**：标签里没有时间戳，按 id 的 sha1 分桶切 80/20。
副作用是同一事件的两条帖可能分到两侧（同义文本 → dev 略乐观），
所以 dev 指标只用来选 epoch，**交付前必须过人工核验集**（100~150 条，用户标）。

用法：
    python -m scripts.train_intent --epochs 3
    python -m scripts.train_intent --eval-only --ckpt models/intent_clf
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

SRC = ROOT / "data" / "intent" / "llm_labels.jsonl"
OUT = ROOT / "models" / "intent_clf"
BASE = "hfl/chinese-roberta-wwm-ext"
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

# 2026-12-04 合并：self_moralize（41 条）与 victim_credit（63 条）是同一笔道德债的两端
# （「我值得」/「我亏了所以他欠我」），各自样本太少学不出来，合成 moral_credit 才有意义。
MERGE = {"self_moralize": "moral_credit", "victim_credit": "moral_credit"}
LABELS = ("assert", "mock", "accuse", "promo",
          "seek_validation", "flex", "moral_credit")
IDX = {k: i for i, k in enumerate(LABELS)}


def load_rows(min_len: int = 12) -> list[dict]:
    rows: list[dict] = []
    for line in SRC.open(encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except Exception:                                  # noqa: BLE001
            continue
        it = str(r.get("intent") or "").strip()
        it = MERGE.get(it, it)
        t = str(r.get("text") or "").strip()
        if it not in IDX or len(t) < min_len:
            continue                                    # 空标签/太短：不进训练
        from src.intent import feature_prefix as _fp
        rows.append({"text": _fp(t) + t, "label": IDX[it], "name": it,
                     "id": str(r.get("id") or "")})
    return rows


def split(rows: list[dict], dev_ratio: float = 0.2) -> tuple[list, list]:
    tr, dv = [], []
    for r in rows:
        h = int(hashlib.sha1(r["id"].encode()).hexdigest()[:8], 16) % 1000
        (dv if h < int(dev_ratio * 1000) else tr).append(r)
    return tr, dv


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--epochs", type=int, default=3)
    ap.add_argument("--bs", type=int, default=16)
    ap.add_argument("--lr", type=float, default=3e-5)
    ap.add_argument("--max-len", type=int, default=128)
    ap.add_argument("--dev-ratio", type=float, default=0.2)
    ap.add_argument("--eval-only", action="store_true")
    ap.add_argument("--ckpt", default=str(OUT))
    a = ap.parse_args()

    import torch
    from torch.utils.data import DataLoader, Dataset
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    rows = load_rows()
    if not rows:
        print("没有可用标签（data/intent/llm_labels.jsonl 为空？）")
        return 1
    cnt = collections.Counter(r["name"] for r in rows)
    print("样本 %d · 分布：%s" % (len(rows), dict(cnt.most_common())))
    tr, dv = split(rows, a.dev_ratio)
    print("train %d / dev %d" % (len(tr), len(dv)))

    tok = AutoTokenizer.from_pretrained(BASE if not a.eval_only else a.ckpt)

    class DS(Dataset):
        def __init__(self, rs):
            self.rs = rs

        def __len__(self):
            return len(self.rs)

        def __getitem__(self, i):
            r = self.rs[i]
            enc = tok(r["text"], truncation=True, max_length=a.max_len,
                      padding="max_length", return_tensors="pt")
            return {k: v.squeeze(0) for k, v in enc.items()}, r["label"]

    model = (AutoModelForSequenceClassification.from_pretrained(a.ckpt, num_labels=len(LABELS))
             if a.eval_only else
             AutoModelForSequenceClassification.from_pretrained(BASE, num_labels=len(LABELS)))

    def evaluate(rs: list[dict]) -> dict:
        if not rs:
            return {}
        model.eval()
        dl = DataLoader(DS(rs), batch_size=a.bs)
        gold = collections.Counter()
        pred = collections.Counter()
        hit = collections.Counter()
        right = 0
        with torch.no_grad():
            for batch, y in dl:
                p = model(**batch).logits.argmax(dim=-1).tolist()
                for pi, ti in zip(p, y.tolist()):
                    gold[ti] += 1
                    pred[pi] += 1
                    if pi == ti:
                        hit[ti] += 1
                        right += 1
        per = {}
        for i, name in enumerate(LABELS):
            tp = hit[i]
            per[name] = {"n": gold[i], "P": round(tp / max(pred[i], 1), 2),
                         "R": round(tp / max(gold[i], 1), 2)}
        macro = sum(per[n]["R"] for n in LABELS) / len(LABELS)
        return {"acc": round(right / max(len(rs), 1), 3),
                "macro_R": round(macro, 3),
                "per": {k: v for k, v in per.items() if v["n"] > 0}}

    if a.eval_only:
        print("dev:", json.dumps(evaluate(dv), ensure_ascii=False))
        return 0

    dl = DataLoader(DS(tr), batch_size=a.bs, shuffle=True)
    # 类别极不平衡（assert 50%+，victim_credit 2%）：不加权时模型会退化成「全判 assert」，
    # 第一版 dev acc 0.79 但 macro_R 0.31 就是这个原因。用 sqrt(逆频率) 做权重。
    cnt_tr = collections.Counter(r["label"] for r in tr)
    w = torch.tensor([(1.0 / max(cnt_tr.get(i, 0), 1)) ** 0.5 for i in range(len(LABELS))])
    w = w / w.mean()
    print("类别权重:", {LABELS[i]: round(float(w[i]), 2) for i in range(len(LABELS))}, flush=True)
    lossf = torch.nn.CrossEntropyLoss(weight=w)
    opt = torch.optim.AdamW(model.parameters(), lr=a.lr)
    t0 = time.time()
    best = (-1.0, -1)
    for ep in range(1, a.epochs + 1):
        model.train()
        tot = 0.0
        for batch, y in dl:
            out = model(**batch)
            loss = lossf(out.logits, y)
            loss.backward()
            opt.step()
            opt.zero_grad()
            tot += float(loss)
        ev = evaluate(dv)
        print("  epoch %d · loss %.4f · %.0fs · dev acc %.3f · macro_R %.3f"
              % (ep, tot / max(len(dl), 1), time.time() - t0,
                 ev.get("acc", 0), ev.get("macro_R", 0)), flush=True)
        print("    per-class:", json.dumps(ev.get("per", {}), ensure_ascii=False), flush=True)
        if ev.get("macro_R", 0) > best[0]:
            best = (ev.get("macro_R", 0), ep)
            OUT.mkdir(parents=True, exist_ok=True)
            model.save_pretrained(str(OUT))
            tok.save_pretrained(str(OUT))
            print("    ↑ 当前最优（macro_R %.3f），已存盘" % best[0], flush=True)

    OUT.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(str(OUT))
    tok.save_pretrained(str(OUT))
    print("已保存 →", OUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
