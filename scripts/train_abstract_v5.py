"""v5：用 1,000 条人工标注重训抽象分类器。

## 数据集

    训练：人工 843 条（可用）×2.0 权重 + LLM 伪标签 ~2,600 条 ×0.5 权重
    验证：**235 条人工校验集**（`val_labels.jsonl`，永不参与训练）

人工标签是主导（权重 2.0），LLM 伪标签只当补充（0.5）—— 防过拟合到 843 条上，
又不让 LLM 的噪声主导（它自己的 F1 只有 69%）。

同一段文本如果既有人工标签又有伪标签，**只保留人工标签**（去重按 `_norm_key`）。

## 和之前版本的唯一区别

v1~v4 的标签全是 LLM 的，模型学的是「复述 LLM」；v5 第一次学人的边界。
对照基准：v4（LLM 标签、无泄漏）在 235 条上是 **F1 52%**，LLM 单次是 **69%**。

    python -m scripts.train_abstract_v5
    python -m scripts.train_abstract_v5 --no-pseudo   # 只用人工，看伪标签有没有帮上忙
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

import torch                                              # noqa: E402
from torch.utils.data import DataLoader, Dataset          # noqa: E402

from src.abstract import _norm_key                         # noqa: E402
from src.mongo_store import plain_text                     # noqa: E402
from scripts.train_abstract import add_context             # noqa: E402

LABELS = ROOT / "article" / "abstract" / "labels.jsonl"
VAL_TASKS = ROOT / "article" / "abstract" / "tasks.tsv"
VAL_LABELS = ROOT / "article" / "abstract" / "val_labels.jsonl"
TRAIN_TASKS = ROOT / "article" / "abstract" / "tasks_train.tsv"
TRAIN_LABELS = ROOT / "article" / "abstract" / "tasks_train_labels.jsonl"
OUT = ROOT / "models" / "abstract_clf_v5"
BASE = "hfl/chinese-roberta-wwm-ext"
MAX_LEN = 128
POS = {4, 5}
W_HUMAN = 2.0
W_PSEUDO = 0.5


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


def _read_human(tasks_path: Path, labels_path: Path) -> list[dict]:
    tasks = {r["id"]: r for r in csv.DictReader(tasks_path.open(encoding="utf-8"),
                                                delimiter="\t")}
    out = []
    for line in labels_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        lab = r.get("label")
        t = (tasks.get(r["id"]) or {}).get("text") or r.get("text") or ""
        if not t or lab not in (1, 2, 4, 5):
            continue
        k = _norm_key(t)
        out.append({"text": plain_text(t), "y": 1 if lab in POS else 0,
                    "kind": (tasks.get(r["id"]) or {}).get("kinds", "").split("、")[0],
                    "topic": (tasks.get(r["id"]) or {}).get("topic") or "?",
                    "w": W_HUMAN, "key": k})
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--epochs", type=int, default=3)
    ap.add_argument("--lr", type=float, default=2e-5)
    ap.add_argument("--no-pseudo", action="store_true", help="只用人工标签")
    ap.add_argument("--save-to", default=str(OUT))
    ap.add_argument("--extra-neg", default="",
                    help="额外人工负例 jsonl（用户抽检标错的帖，权重同人工标签）")
    a = ap.parse_args(argv)

    val, val_keys = [], set()
    for r in _read_human(VAL_TASKS, VAL_LABELS):
        val.append(r)
        val_keys.add(r["key"])
    train_h = [r for r in _read_human(TRAIN_TASKS, TRAIN_LABELS)]
    train_keys = {r["key"] for r in train_h}
    print("人工训练 %d 条（正例 %d）· 人工验证 %d 条（正例 %d）"
          % (len(train_h), sum(r["y"] for r in train_h), len(val),
             sum(r["y"] for r in val)))

    train = list(train_h)
    if a.extra_neg:
        from src.abstract import _norm_key as _nk
        from src.mongo_store import plain_text as _pt
        p2 = Path(a.extra_neg)
        if not p2.is_absolute():
            p2 = ROOT / p2
        n_neg = 0
        for line in p2.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            t = _pt(r.get("text") or "")
            if len(t) < 6:
                continue
            k = _nk(t)
            if k in val_keys or k in train_keys:
                continue
            train.append({"text": t, "y": 0, "kind": "用户标错",
                          "topic": r.get("topic") or "?", "w": W_HUMAN, "key": k})
            n_neg += 1
        print("补入用户抽检负例 %d 条（权重 %.1f）" % (n_neg, W_HUMAN))
    if not a.no_pseudo:
        n_p = 0
        for line in LABELS.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except Exception:                        # noqa: BLE001
                continue
            t = plain_text(r.get("text") or "")
            if len(t) < 6:
                continue
            k = _norm_key(t)
            if k in val_keys or k in train_keys:      # 校验集/已人工标的都不重复
                continue
            llm = r.get("llm") or {}
            train.append({"text": t, "y": 1 if llm.get("abstract") else 0,
                          "kind": (llm.get("kinds") or ["正常表达"])[0],
                          "topic": r.get("topic") or "?", "w": W_PSEUDO, "key": k})
            n_p += 1
        print("补入 LLM 伪标签 %d 条（权重 %.1f）" % (n_p, W_PSEUDO))

    print("类型分布（训练）：", dict(Counter(r["kind"] for r in train).most_common(6)))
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
            loss = (torch.nn.functional.cross_entropy(logits, y, reduction="none")
                    * w).mean()
            loss.backward()
            opt.step()
            tot += float(loss)
        print("  epoch %d · loss %.4f" % (ep, tot / max(1, len(dl))))

    model.eval()
    vtexts = [r.get("text_in") or r["text"] for r in add_context(val)]
    probs = []
    with torch.no_grad():
        for i in range(0, len(val), 32):
            enc = tok(vtexts[i:i + 32], truncation=True, max_length=MAX_LEN,
                      padding=True, return_tensors="pt").to(DEVICE)
            probs.extend(torch.softmax(model(**enc).logits, -1)[:, 1].tolist())
    y = [r["y"] for r in val]
    print()
    print("人工验证集（235 条）阈值扫描")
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
    print("对照：v4（纯 LLM 标签、无泄漏）F1 52% · LLM 单次 69%")

    out = Path(a.save_to)
    out.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(out)
    tok.save_pretrained(out)
    (out / "meta.json").write_text(json.dumps({
        "f1": round(best[0], 4), "thr": best[1], "prec": round(best[2], 4),
        "rec": round(best[3], 4), "val_n": len(val), "train_n": len(train),
        "human_train": len(train_h), "val": "人工 235 条",
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print("模型 → %s" % out)
    return 0


DEVICE = "cuda" if torch.cuda.is_available() else "cpu"

if __name__ == "__main__":
    raise SystemExit(main())
