"""v6：换 large 模型（chinese-roberta-wwm-ext-large）重训。

## 4 GB 卡怎么跑得下 325M 参数

    batch=4 · max_len=96 · fp16 混合精度
    冻结 embeddings + 底部 12 层（可训练 152M / 总 325M）
    实测显存峰值 3,583 MiB（卡总共 4,094 MiB）

不冻结的话光优化器状态就要 2.6 GB，必 OOM。

## 数据与评估口径和 v5 完全一致

    训练：人工 843 条 ×2.0 + LLM 伪标签 ×0.5（同 v5）
    验证：**235 条人工校验集**（不变，跨版本可比）

所以 v5(53%) → v6(?) 的差值就是「换大模型」的净收益，没有别的变量。

    python -m scripts.train_abstract_v6
"""
from __future__ import annotations

import argparse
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

from scripts.train_abstract import add_context            # noqa: E402
from scripts.train_abstract_v5 import (LABELS, POS, TRAIN_LABELS,  # noqa: E402
                                       TRAIN_TASKS, VAL_LABELS, VAL_TASKS,
                                       W_HUMAN, W_PSEUDO, _read_human, prf)

OUT = ROOT / "models" / "abstract_clf_v6"
BASE = "hfl/chinese-roberta-wwm-ext-large"
MAX_LEN = 96
FREEZE_LAYERS = 12
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"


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


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--epochs", type=int, default=3)
    ap.add_argument("--lr", type=float, default=1e-5)
    ap.add_argument("--batch", type=int, default=4)
    ap.add_argument("--save-to", default=str(OUT))
    a = ap.parse_args(argv)

    val, val_keys = [], set()
    for r in _read_human(VAL_TASKS, VAL_LABELS):
        val.append(r)
        val_keys.add(r["key"])
    train = _read_human(TRAIN_TASKS, TRAIN_LABELS)
    train_keys = {r["key"] for r in train}
    n_h = len(train)
    for line in LABELS.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
        except Exception:                                # noqa: BLE001
            continue
        from src.mongo_store import plain_text
        from src.abstract import _norm_key
        t = plain_text(r.get("text") or "")
        if len(t) < 6:
            continue
        k = _norm_key(t)
        if k in val_keys or k in train_keys:
            continue
        llm = r.get("llm") or {}
        train.append({"text": t, "y": 1 if llm.get("abstract") else 0,
                      "kind": (llm.get("kinds") or ["正常表达"])[0],
                      "topic": r.get("topic") or "?", "w": W_PSEUDO, "key": k})
    print("训练 %d 条（人工 %d + 伪 %d）· 验证 %d 条（人工正例 %d）"
          % (len(train), n_h, len(train) - n_h, len(val), sum(r["y"] for r in val)))
    print("类型：", dict(Counter(r["kind"] for r in train).most_common(6)))

    train = add_context(train)

    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    tok = AutoTokenizer.from_pretrained(BASE, local_files_only=True)
    model = AutoModelForSequenceClassification.from_pretrained(
        BASE, num_labels=2, local_files_only=True)
    # 冻结底部：4 GB 卡跑 large 全量微调会 OOM（优化器状态就要 2.6 GB）
    for p in model.bert.embeddings.parameters():
        p.requires_grad = False
    for layer in model.bert.encoder.layer[:FREEZE_LAYERS]:
        for p in layer.parameters():
            p.requires_grad = False
    model = model.to(DEVICE)
    trainable = [p for p in model.parameters() if p.requires_grad]
    print("可训练 %.1fM / 总 %.1fM 参数"
          % (sum(p.numel() for p in trainable) / 1e6,
             sum(p.numel() for p in model.parameters()) / 1e6))

    opt = torch.optim.AdamW(trainable, lr=a.lr, weight_decay=0.01)
    scaler = torch.amp.GradScaler("cuda", enabled=(DEVICE == "cuda"))
    dl = DataLoader(DS(train, tok), batch_size=a.batch, shuffle=True)

    for ep in range(1, a.epochs + 1):
        model.train()
        tot, n = 0.0, 0
        for x, y, w in dl:
            x = {k: v.to(DEVICE) for k, v in x.items()}
            y, w = y.to(DEVICE), w.to(DEVICE)
            opt.zero_grad()
            with torch.autocast("cuda", dtype=torch.float16, enabled=(DEVICE == "cuda")):
                logits = model(**x).logits
                loss = (torch.nn.functional.cross_entropy(logits, y, reduction="none")
                        * w).mean()
            scaler.scale(loss).backward()
            scaler.step(opt)
            scaler.update()
            tot += float(loss)
            n += 1
            if n % 200 == 0:
                print("  epoch %d · %d/%d 步 · loss %.4f · 显存 %.0f MiB"
                      % (ep, n, len(dl), tot / n, torch.cuda.max_memory_allocated() / 2**20))
        print("  epoch %d 完成 · loss %.4f" % (ep, tot / max(1, n)))

    model.eval()
    vtexts = [r.get("text_in") or r["text"] for r in add_context(val)]
    probs = []
    with torch.no_grad():
        for i in range(0, len(val), 16):
            enc = tok(vtexts[i:i + 16], truncation=True, max_length=MAX_LEN,
                      padding=True, return_tensors="pt").to(DEVICE)
            with torch.autocast("cuda", dtype=torch.float16, enabled=(DEVICE == "cuda")):
                logits = model(**enc).logits
            probs.extend(torch.softmax(logits.float(), -1)[:, 1].tolist())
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
    print("对照：v5（roberta-base）F1 53% · v4（纯伪标签）52% · LLM 单次 69%")

    out = Path(a.save_to)
    out.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(out)
    tok.save_pretrained(out)
    (out / "meta.json").write_text(json.dumps({
        "f1": round(best[0], 4), "thr": best[1], "prec": round(best[2], 4),
        "rec": round(best[3], 4), "val_n": len(val), "train_n": len(train),
        "base": BASE, "freeze_layers": FREEZE_LAYERS, "max_len": MAX_LEN,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print("模型 → %s" % out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
