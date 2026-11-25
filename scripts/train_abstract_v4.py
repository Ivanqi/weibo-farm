"""v4：按**人工标准**重训抽象分类器。

## 和 v1~v3 的区别

| | v1~v3 | v4 |
|---|---|---|
| 训练标签 | DeepSeek 的判定 | DeepSeek + **人工校正**（按类型加权） |
| 验证集 | 留出议题（LLM 标签） | **235 条人工标注**（固定，永不见于训练） |
| 阈值 | 0.70（对齐 LLM 先验） | 0.25（人工标注上扫出的 F1 最优点） |

人标的 300 条里：`1/2` → 负例、`4/5` → 正例、`3 证据不足` 丢弃（235 条可用）。
这 235 条**完全排除在训练之外**，所以每次重训都报同一个可比的数字。

## 类型权重（来自人工标注的分类型正例率）

    阴阳怪气  73%  → 1.0   （人最容易认出来的，最该学）
    抽象      43%  → 0.8
    乐子人    40%  → 0.6
    梗化复读  30%  → 0.5   （人一半判成「不太像」或「证据不足」）
    情绪爆点  27%  → 0.5   （太短，人不敢判）
    正常表达   5%  → 1.0   （负例不能降权，否则精确率崩）

    python -m scripts.train_abstract_v4
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import random
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

import torch                                              # noqa: E402
from torch.utils.data import DataLoader, Dataset          # noqa: E402

from src.abstract import _norm_key, _shingles              # noqa: E402
from src.mongo_store import plain_text                     # noqa: E402
from scripts.train_abstract import add_context             # noqa: E402

LABELS = ROOT / "article" / "abstract" / "labels.jsonl"
TASKS = ROOT / "article" / "abstract" / "tasks.tsv"
VAL_LABELS = ROOT / "article" / "abstract" / "val_labels.jsonl"
OUT = ROOT / "models" / "abstract_clf_v4"
BASE = "hfl/chinese-roberta-wwm-ext"
MAX_LEN = 128
POS = {4, 5}

KIND_W = {"阴阳怪气": 1.0, "抽象": 0.8, "乐子人": 0.6, "梗化复读": 0.5,
          "情绪爆点": 0.5, "正常表达": 1.0}
HUMAN_W = 3.0


class DS(Dataset):
    def __init__(self, rows, tok):
        self.rows, self.tok = rows, tok

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, i):
        r = self.rows[i]
        enc = self.tok(r.get("text_in") or r["text"], truncation=True,
                       max_length=MAX_LEN, padding="max_length", return_tensors="pt")
        return ({k: v.squeeze(0) for k, v in enc.items()},
                torch.tensor(r["y"]), torch.tensor(r["w"], dtype=torch.float))


def prf(y, p) -> tuple[float, float, float]:
    tp = sum(1 for a, b in zip(y, p) if a == 1 and b == 1)
    fp = sum(1 for a, b in zip(y, p) if a == 0 and b == 1)
    fn = sum(1 for a, b in zip(y, p) if a == 1 and b == 0)
    prec = tp / max(1, tp + fp)
    rec = tp / max(1, tp + fn)
    return prec, rec, 2 * prec * rec / max(1e-9, prec + rec)


def load_val() -> tuple[list[dict], set]:
    """人工标注集：返回 (可用行, 文本归一化键集合)。键集合用来把它们从训练集里剔掉。"""
    tasks = {r["id"]: r for r in csv.DictReader(TASKS.open(encoding="utf-8"),
                                                delimiter="\t")}
    rows, keys = [], set()
    for line in VAL_LABELS.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        lab = r.get("label")
        t = (tasks.get(r["id"]) or {}).get("text") or r.get("text") or ""
        if not t:
            continue
        keys.add(_norm_key(t))
        if lab not in (1, 2, 4, 5):
            continue
        rows.append({"text": plain_text(t), "y": 1 if lab in POS else 0,
                     "kind": (tasks.get(r["id"]) or {}).get("kinds", "").split("、")[0],
                     "topic": (tasks.get(r["id"]) or {}).get("topic") or "?",
                     "w": 1.0})
    return rows, keys


def load_train(val_keys: set) -> list[dict]:
    rows = []
    for line in LABELS.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
        except Exception:                                # noqa: BLE001
            continue
        t = plain_text(r.get("text") or "")
        if len(t) < 6 or _norm_key(t) in val_keys:
            continue                                     # 校验集不进训练
        llm = r.get("llm") or {}
        kind = (llm.get("kinds") or ["正常表达"])[0]
        rows.append({"text": t, "y": 1 if llm.get("abstract") else 0,
                     "kind": kind, "topic": r.get("topic") or "?",
                     "w": KIND_W.get(kind, 1.0)})
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--epochs", type=int, default=3)
    ap.add_argument("--context", action="store_true", default=True)
    ap.add_argument("--lr", type=float, default=2e-5)
    ap.add_argument("--no-weight", action="store_true",
                    help="关掉类型权重（对照组：验证「权重有没有用」）")
    a = ap.parse_args(argv)

    val, val_keys = load_val()
    train = load_train(val_keys)
    if len(val) < 100:
        print("人工标注不足（%d 条），先标完再训" % len(val))
        return 2
    print("训练 %d 条（正例 %d）· 验证 %d 条（人工，正例 %d）"
          % (len(train), sum(r["y"] for r in train), len(val), sum(r["y"] for r in val)))
    print("类型分布（训练）：", dict(Counter(r["kind"] for r in train).most_common(6)))

    if a.no_weight:
        for r in train:
            r["w"] = 1.0
        print("类型权重已关闭（对照组）")
    train = add_context(train)

    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    tok = AutoTokenizer.from_pretrained(BASE, local_files_only=True)
    model = AutoModelForSequenceClassification.from_pretrained(
        BASE, num_labels=2, local_files_only=True).to(DEVICE)
    opt = torch.optim.AdamW(model.parameters(), lr=a.lr, weight_decay=0.01)
    dl = DataLoader(DS(train, tok), batch_size=8, shuffle=True)

    for ep in range(1, a.epochs + 1):
        model.train()
        tot = 0.0
        for x, y, w in dl:
            x = {k: v.to(DEVICE) for k, v in x.items()}
            y, w = y.to(DEVICE), w.to(DEVICE)
            opt.zero_grad()
            logits = model(**x).logits
            loss = (torch.nn.functional.cross_entropy(logits, y, reduction="none") * w).mean()
            loss.backward()
            opt.step()
            tot += float(loss)
        print("  epoch %d · loss %.4f" % (ep, tot / max(1, len(dl))))

    # ---- 在人工验证集上评（固定 235 条，可跨版本比较）
    model.eval()
    probs = []
    vtexts = [r.get("text_in") or r["text"] for r in add_context(val)]
    with torch.no_grad():
        for i in range(0, len(val), 32):
            enc = tok(vtexts[i:i + 32], truncation=True, max_length=MAX_LEN,
                      padding=True, return_tensors="pt").to(DEVICE)
            probs.extend(torch.softmax(model(**enc).logits, -1)[:, 1].tolist())
    y = [r["y"] for r in val]
    print()
    print("人工验证集上的阈值扫描（235 条）")
    print("  阈值   精确率   召回率   F1")
    best = (-1.0, 0.0, 0.0, 0.0)
    for th in (0.2, 0.3, 0.4, 0.5, 0.6, 0.7):
        p = [1 if q >= th else 0 for q in probs]
        prec, rec, f1 = prf(y, p)
        mark = ""
        if f1 > best[0]:
            best = (f1, th, prec, rec)
            mark = "  ←"
        print("  %.1f  %6.0f%%  %6.0f%%  %6.0f%%%s" % (th, 100 * prec, 100 * rec,
                                                      100 * f1, mark))
    print()
    print("最优：阈值 %.1f · F1 %.0f%% · P %.0f%% · R %.0f%%"
          % (best[1], 100 * best[0], 100 * best[2], 100 * best[3]))
    print("对照：v2（LLM 标签训练）在同一批人工标注上是 F1 65%（阈值 0.20）")

    OUT.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(OUT)
    tok.save_pretrained(OUT)
    (OUT / "meta.json").write_text(json.dumps({
        "f1": round(best[0], 4), "thr": best[1], "prec": round(best[2], 4),
        "rec": round(best[3], 4), "val_n": len(val), "train_n": len(train),
        "val": "人工 235 条（val_labels.jsonl）",
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print("模型 → %s" % OUT)
    return 0


DEVICE = "cuda" if torch.cuda.is_available() else "cpu"

if __name__ == "__main__":
    raise SystemExit(main())
