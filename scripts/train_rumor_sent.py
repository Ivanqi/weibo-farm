"""训练「句级断言五分类」模型（谣言判据的第二道）。

输入：`data/labels/rumor_sent/llm.jsonl`（DeepSeek 扩标）+ `labels.jsonl`（人工 300 条）
输出：`models/rumor_sent`，给 `src/det_rumor.py` 用：`claim_sentence()` 抽出来的句子
     再过一层分类，只有 fact（可核查的事实主张）才进谣言线。

为什么需要它：规则只能挡「长文/情绪/自述」，挡不住「偏方/带货/新闻」——2026-11-24
实测句级抽取后的候选仍有电商文案与痛经偏方被判成断言。这一步把它压成二分类决策
（fact vs 其余四类），阈值默认 0.50，可用 RUMOR_SENT_THR 覆盖。

五类是「互斥的多分类」而不是多标签：一句话通常只会是其中一种（广告里有数字、
观点里也可能有数字，但判断的是这句话想干什么）。训练时人工 300 条与 LLM 扩标
同权 —— LLM 只是把样本量放大，不是把标准放宽。

用法：
    "$PY" -u -m scripts.train_rumor_sent --epochs 3
    "$PY" -u -m scripts.train_rumor_sent --eval-only --ckpt models/rumor_sent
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

LABELS = ("fact", "opinion", "fiction", "ad", "unsure")
IDX = {k: i for i, k in enumerate(LABELS)}
SRC = ROOT / "data" / "labels" / "rumor_sent"
BASE = "hfl/chinese-roberta-wwm-ext"
MAX_LEN = 96


def load_rows(use_llm: bool = True) -> list[dict]:
    rows: list[dict] = []
    for name, tag in (("labels.jsonl", "human"), ("llm.jsonl", "llm")):
        if name == "llm.jsonl" and not use_llm:
            continue
        p = SRC / name
        if not p.exists():
            continue
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("label") in IDX and (r.get("text") or "").strip():
                # topic 必须带上：验证集按议题切分，丢了 topic 就只剩一个分组，
                # 切出来训练集为空（ValueError: num_samples ... got 0）。
                rows.append({"text": r["text"].strip(), "label": r["label"],
                             "topic": r.get("topic") or "", "src": r.get("src") or tag})
    return rows


def split_by_topic(rows: list[dict], frac: float = 0.2, seed: int = 0):
    """按议题切分，不随机切 —— 同一议题的句子配方高度相似，随机切会泄漏。"""
    by: dict[str, list[dict]] = {}
    for r in rows:
        by.setdefault(r.get("topic") or "_", []).append(r)
    keys = sorted(by)
    random.Random(seed).shuffle(keys)
    n_val = max(1, int(len(keys) * frac))
    val_keys = set(keys[:n_val])
    tr = [r for k in keys if k not in val_keys for r in by[k]]
    va = [r for k in val_keys for r in by[k]]
    return tr, va


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--epochs", type=int, default=3)
    ap.add_argument("--lr", type=float, default=2e-5)
    ap.add_argument("--batch", type=int, default=16)
    ap.add_argument("--freeze", type=int, default=6, help="冻结底部几层")
    ap.add_argument("--no-llm", action="store_true", help="只用人工 300 条（做对照）")
    ap.add_argument("--out", default="models/rumor_sent")
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()

    import torch
    from torch.utils.data import DataLoader, Dataset
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    rows = load_rows(use_llm=not a.no_llm)
    if len(rows) < 200:
        print(f"样本太少（{len(rows)}），先跑 scripts/label_rumor_llm")
        return 2
    cnt = {}
    for r in rows:
        cnt[r["label"]] = cnt.get(r["label"], 0) + 1
    print("样本 %d · 分布 %s" % (len(rows), cnt))

    tr, va = split_by_topic(rows)
    print("训练 %d · 验证 %d（按议题切分）" % (len(tr), len(va)))

    tok = AutoTokenizer.from_pretrained(BASE, local_files_only=True)
    model = AutoModelForSequenceClassification.from_pretrained(
        BASE, num_labels=len(LABELS), local_files_only=True)

    # 冻结底部若干层：4 GB 卡上 base 模型全量微调容易 OOM；冻结底部 6 层
    # 在抽象线里只掉 1~2 个点，换来 batch 能开到 16。
    if a.freeze > 0:
        enc = getattr(model, "roberta", None) or getattr(model, "bert", None)
        if enc is not None:
            for p in enc.embeddings.parameters():
                p.requires_grad = False
            for layer in enc.encoder.layer[:a.freeze]:
                for p in layer.parameters():
                    p.requires_grad = False

    dev = "cuda" if torch.cuda.is_available() else "cpu"
    model.to(dev)

    class DS(Dataset):
        def __init__(self, data):
            self.data = data

        def __len__(self):
            return len(self.data)

        def __getitem__(self, i):
            r = self.data[i]
            enc = tok(r["text"], truncation=True, max_length=MAX_LEN,
                      padding="max_length", return_tensors="pt")
            return {"input_ids": enc["input_ids"][0],
                    "attention_mask": enc["attention_mask"][0],
                    "labels": torch.tensor(IDX[r["label"]])}

    dl = DataLoader(DS(tr), batch_size=a.batch, shuffle=True)
    opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad],
                            lr=a.lr, weight_decay=0.01)
    t0 = time.time()
    for ep in range(1, a.epochs + 1):
        model.train()
        tot = 0.0
        for batch in dl:
            batch = {k: v.to(dev) for k, v in batch.items()}
            out = model(**batch)
            out.loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            opt.zero_grad()
            tot += float(out.loss)
        print("  epoch %d · loss %.4f · %.0fs" % (ep, tot / max(1, len(dl)), time.time() - t0))

    # 评估：五分类准确率 + fact 的二分类 P/R/F1（这才是判据关心的）
    model.eval()
    ok = n = 0
    tp = fp = fn = 0
    with torch.no_grad():
        for r in va:
            enc = tok(r["text"], truncation=True, max_length=MAX_LEN,
                      return_tensors="pt").to(dev)
            logit = model(**enc).logits[0]
            pred = LABELS[int(logit.argmax())]
            ok += int(pred == r["label"])
            n += 1
            if pred == "fact" and r["label"] == "fact":
                tp += 1
            elif pred == "fact":
                fp += 1
            elif r["label"] == "fact":
                fn += 1
    prec = tp / max(1, tp + fp)
    rec = tp / max(1, tp + fn)
    f1 = 2 * prec * rec / max(1e-9, prec + rec)
    print("验证 %d 条 · 五分类准确率 %.3f · fact 精确率 %.3f 召回 %.3f F1 %.3f"
          % (n, ok / max(1, n), prec, rec, f1))

    out = ROOT / a.out
    out.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(out)
    tok.save_pretrained(out)
    (out / "labels.json").write_text(json.dumps(LABELS, ensure_ascii=False), encoding="utf-8")
    print("已保存 →", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
