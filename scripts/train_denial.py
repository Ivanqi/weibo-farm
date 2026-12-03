"""训练「否认句」二分类（0 陈述 / 1 否认）。

数据：`data/denial/train.jsonl`（正例来自 1019 个微博存档挖出的 564 条，
负例来自同 40 个存档的 800 条同分布句子）。
按 `src`（zip 名）切分 train/dev，避免同一个人的句子同时在两侧。

为什么单独训一个，而不是复用 `models/rumor_sent`：那个五分类判的是
「这句话是不是可核查的事实主张」（fact/opinion/fiction/ad/unsure），
没有「否认」这一档——实测拿它判 66 条辟谣条目，55 条被判成 fact。
「他在辟谣」和「他在陈述」是两个维度。

用法：
    python -m scripts.train_denial --epochs 3
    python -m scripts.train_denial --eval-only --ckpt models/denial_clf
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

SRC = ROOT / "data" / "denial" / "train.jsonl"
OUT = ROOT / "models" / "denial_clf"
BASE = "hfl/chinese-roberta-wwm-ext"
# 本机连不上 huggingface（connect timeout），用本地已有的 roberta-wwm 权重做底座
import os as _os
_os.environ.setdefault("HF_HUB_OFFLINE", "1")
_os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
MAX_LEN = 96


def load_rows() -> list[dict]:
    rows = []
    for line in SRC.open(encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        r = json.loads(line)
        t = str(r.get("text") or "").strip()
        if len(t) < 6:
            continue
        rows.append({"text": t, "label": int(r.get("label") or 0), "src": str(r.get("src") or "")})
    return rows


def split(rows: list[dict], dev_ratio: float = 0.2, seed: int = 0) -> tuple[list, list]:
    srcs = sorted({r["src"] for r in rows})
    random.Random(seed).shuffle(srcs)
    n_dev = max(1, int(len(srcs) * dev_ratio))
    dev_src = set(srcs[:n_dev])
    tr = [r for r in rows if r["src"] not in dev_src]
    dv = [r for r in rows if r["src"] in dev_src]
    return tr, dv


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--epochs", type=int, default=3)
    ap.add_argument("--bs", type=int, default=16)
    ap.add_argument("--lr", type=float, default=3e-5)
    ap.add_argument("--max-len", type=int, default=MAX_LEN)
    ap.add_argument("--dev-ratio", type=float, default=0.2)
    ap.add_argument("--eval-only", action="store_true")
    ap.add_argument("--ckpt", default=str(OUT))
    args = ap.parse_args()

    import torch
    from torch.utils.data import DataLoader, Dataset
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    tok = AutoTokenizer.from_pretrained(BASE)

    class DS(Dataset):
        def __init__(self, rows):
            self.rows = rows

        def __len__(self):
            return len(self.rows)

        def __getitem__(self, i):
            r = self.rows[i]
            enc = tok(r["text"], truncation=True, max_length=args.max_len,
                      padding="max_length", return_tensors="pt")
            return {k: v.squeeze(0) for k, v in enc.items()}, r["label"]

    rows = load_rows()
    tr, dv = split(rows, args.dev_ratio)
    print("样本 %d（train %d / dev %d）· 正例占比 train %.1f%%"
          % (len(rows), len(tr), len(dv), 100.0 * sum(r["label"] for r in tr) / max(len(tr), 1)))

    model = AutoModelForSequenceClassification.from_pretrained(BASE, num_labels=2)
    if args.eval_only or Path(args.ckpt).exists() and args.eval_only:
        model = AutoModelForSequenceClassification.from_pretrained(args.ckpt)
        tok = AutoTokenizer.from_pretrained(args.ckpt)

    def evaluate(rows_eval: list[dict]) -> dict:
        model.eval()
        dl = DataLoader(DS(rows_eval), batch_size=args.bs)
        tp = fp = fn = tn = 0
        with torch.no_grad():
            for batch, y in dl:
                logits = model(**batch).logits
                pred = logits.argmax(dim=-1).tolist()
                for p, t in zip(pred, y.tolist()):
                    if p == 1 and t == 1:
                        tp += 1
                    elif p == 1 and t == 0:
                        fp += 1
                    elif p == 0 and t == 1:
                        fn += 1
                    else:
                        tn += 1
        prec = tp / max(tp + fp, 1)
        rec = tp / max(tp + fn, 1)
        f1 = 2 * prec * rec / max(prec + rec, 1e-9)
        return {"P": round(prec, 3), "R": round(rec, 3), "F1": round(f1, 3),
                "tp": tp, "fp": fp, "fn": fn, "tn": tn}

    if not args.eval_only:
        dl = DataLoader(DS(tr), batch_size=args.bs, shuffle=True)
        opt = torch.optim.AdamW(model.parameters(), lr=args.lr)
        model.train()
        t0 = time.time()
        for ep in range(1, args.epochs + 1):
            tot = 0.0
            for batch, y in dl:
                out = model(**batch, labels=y)
                out.loss.backward()
                opt.step()
                opt.zero_grad()
                tot += float(out.loss)
            print("  epoch %d · loss %.4f · %.0fs · dev %s"
                  % (ep, tot / max(len(dl), 1), time.time() - t0, evaluate(dv)))
        OUT.mkdir(parents=True, exist_ok=True)
        model.save_pretrained(OUT)
        tok.save_pretrained(OUT)
        print("saved", OUT)

    print("dev:", evaluate(dv))


if __name__ == "__main__":
    main()
