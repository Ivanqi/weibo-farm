"""训「情绪极性」三分类（neg / pos / unknown），纯 torch 循环（本机无 accelerate）。

数据：data/polarity/teacher.jsonl（教师 2265 条；规则版同集一致率仅 48.6%）。
为什么训模型：规则把「被引述/被反对的话」当作者的话（use–mention 混同）。
验收门槛：教师集 macro-F1 ≥ 0.65 且相对规则 +15 点，否则不接卡。
切分：文本哈希 80/20（数据里没有 topic，无法 leave-topic-out —— 已知局限）。

    python -m scripts.train_polarity --epochs 4
"""
from __future__ import annotations

import argparse, hashlib, json, os, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

SRC = ROOT / "data" / "polarity" / "teacher.jsonl"
OUT = ROOT / "models" / "polarity_clf"
BASE = "hfl/chinese-roberta-wwm-ext"
MAX_LEN = 96
LABELS = ["neg", "pos", "unknown"]


def load_rows():
    rows = []
    for line in SRC.open(encoding="utf-8"):
        r = json.loads(line)
        lab, t = str(r.get("teacher") or ""), str(r.get("text") or "").strip()
        if lab in LABELS and len(t) >= 6:
            rows.append({"text": t, "label": LABELS.index(lab)})
    return rows


def is_dev(t):
    return int(hashlib.sha1(t.encode("utf-8")).hexdigest()[:8], 16) % 5 == 0


def f1s(y, yh):
    per = []
    for c in range(3):
        tp = sum(1 for a, b in zip(y, yh) if a == c and b == c)
        fp = sum(1 for a, b in zip(y, yh) if a != c and b == c)
        fn = sum(1 for a, b in zip(y, yh) if a == c and b != c)
        pr = tp / (tp + fp) if tp + fp else 0.0
        rc = tp / (tp + fn) if tp + fn else 0.0
        per.append((pr, rc, 2 * pr * rc / (pr + rc) if pr + rc else 0.0))
    return sum(x[2] for x in per) / 3.0, per


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--epochs", type=int, default=4)
    ap.add_argument("--bs", type=int, default=16)
    ap.add_argument("--lr", type=float, default=2e-5)
    ap.add_argument("--cpu", action="store_true")
    a = ap.parse_args()
    import torch
    from torch.utils.data import DataLoader, Dataset
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    rows = load_rows()
    tr = [r for r in rows if not is_dev(r["text"])]
    dv = [r for r in rows if is_dev(r["text"])]
    dev = "cpu" if a.cpu or not torch.cuda.is_available() else "cuda"
    print("样本 %d（train %d / dev %d）· 设备 %s" % (len(rows), len(tr), len(dv), dev))
    tok = AutoTokenizer.from_pretrained(BASE)

    class DS(Dataset):
        def __init__(self, rs): self.rs = rs
        def __len__(self): return len(self.rs)
        def __getitem__(self, i):
            e = tok(self.rs[i]["text"][:MAX_LEN], truncation=True, max_length=MAX_LEN,
                    padding="max_length", return_tensors="pt")
            return {k: v[0] for k, v in e.items()}, torch.tensor(self.rs[i]["label"])

    dl_tr = DataLoader(DS(tr), batch_size=a.bs, shuffle=True)
    dl_dv = DataLoader(DS(dv), batch_size=32)
    m = AutoModelForSequenceClassification.from_pretrained(BASE, num_labels=3).to(dev)
    opt = torch.optim.AdamW(m.parameters(), lr=a.lr)
    t0 = time.time()
    for ep in range(1, a.epochs + 1):
        m.train()
        tot = 0.0
        for x, y in dl_tr:
            x = {k: v.to(dev) for k, v in x.items()}
            y = y.to(dev)
            out = m(**x, labels=y)
            out.loss.backward()
            opt.step(); opt.zero_grad()
            tot += float(out.loss)
        m.eval()
        ys, yh = [], []
        with torch.no_grad():
            for x, y in dl_dv:
                p = m(**{k: v.to(dev) for k, v in x.items()}).logits.argmax(-1).cpu()
                ys += y.tolist(); yh += p.tolist()
        f1, _ = f1s(ys, yh)
        print("epoch %d · loss %.4f · dev macro-F1 %.3f（%.0f 秒）" % (ep, tot / max(1, len(dl_tr)), f1, time.time() - t0))
    OUT.mkdir(parents=True, exist_ok=True)
    tok.save_pretrained(str(OUT)); m.save_pretrained(str(OUT))
    f1, per = f1s(ys, yh)
    print("\n最终 macro-F1 %.3f" % f1)
    print("%-8s %6s %6s %6s" % ("类别", "P", "R", "F1"))
    for name, (pr, rc, f) in zip(LABELS, per):
        print("%-8s %6.3f %6.3f %6.3f" % (name, pr, rc, f))
    print("模型写入", OUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
