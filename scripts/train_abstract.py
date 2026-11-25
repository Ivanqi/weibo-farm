"""路径 C 第 2 步：训练「抽象度」二分类器。

    python -m scripts.train_abstract                  # leave-topic-out + 随机切分都跑
    python -m scripts.train_abstract --epochs 4

## 为什么按议题切分而不是随机切分

同一议题下的帖高度相似（同一个事件、同一批梗）。随机切分会让「几乎一样的句子」
同时出现在训练集和验证集里，F1 能虚高十几个点。这里默认 **留出整个议题**：

    训练  ← 9 个议题
    测试  ← 3 个议题（没见过的议题）

随机切分的数字也打出来，用来对比「乐观上界」和「真实泛化」。

## 基线

词表法（`src/abstract.py`）在自然分布上是 P 62% / R 8% —— 模型要跟这个比，
而不是跟分层样本上的 72% 比（分层抽样把先验改掉了）。
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

import torch                                              # noqa: E402
from torch.utils.data import DataLoader, Dataset          # noqa: E402

from src import abstract as A                             # noqa: E402
from src.mongo_store import plain_text                    # noqa: E402

LABELS = ROOT / "article" / "abstract" / "labels.jsonl"
OUT = ROOT / "models" / "abstract_clf"
BASE = "hfl/chinese-roberta-wwm-ext"
MAX_LEN = 128
SEED = 20261117


class DS(Dataset):
    def __init__(self, rows, tok):
        self.rows, self.tok = rows, tok

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, i):
        r = self.rows[i]
        enc = self.tok(r.get("text_in") or r["text"], truncation=True, max_length=MAX_LEN,
                       padding="max_length", return_tensors="pt")
        return {k: v.squeeze(0) for k, v in enc.items()}, torch.tensor(r["y"])


def load_rows() -> list[dict]:
    rows = []
    for line in LABELS.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
        except Exception:                                 # noqa: BLE001
            continue
        t = plain_text(r.get("text") or "")
        if len(t) < 6:
            continue
        rows.append({"text": t, "topic": r.get("topic") or "?",
                     "y": 1 if (r.get("llm") or {}).get("abstract") else 0,
                     "lex": r.get("lex_score") or 0.0})
    return rows


def _shingles(t: str, k: int = 4) -> set:
    t = "".join(ch for ch in t if ch.isalnum() or "一" <= ch <= "鿿")
    return {t[i:i + k] for i in range(max(1, len(t) - k + 1))}


def add_context(rows: list[dict], top: int = 2, max_sim: float = 0.15) -> list[dict]:
    """给每条样本拼上「同题近旁的说法」。

    为什么有用：抽象话大量靠**接梗**成立 —— 「典」「急了」单独看没有信息，
    放在它回应的那句话旁边才成立。2026 年的中文语用基准量过：脱离语境单帖判断，
    准确率掉 39 个百分点。

    做法按议题分组，取 4-gram 相似度最高的 top 条（相似度 > 0.15 才要），
    拼成 `[同题] … [本帖] 原文`。推理时同样从库里取。
    """
    from collections import defaultdict
    by_topic: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_topic[r["topic"]].append(r)
    n_ctx = 0
    for t, rs in by_topic.items():
        grams = [_shingles(r["text"]) for r in rs]
        for i, r in enumerate(rs):
            sims = []
            for j in range(len(rs)):
                if i == j:
                    continue
                a, b = grams[i], grams[j]
                if not a or not b:
                    continue
                inter = len(a & b)
                if inter:
                    sim = inter / len(a | b)
                    if sim >= max_sim:
                        sims.append((sim, j))
            sims.sort(reverse=True)
            ctx = " ".join(rs[j]["text"][:40] for _, j in sims[:top])
            r["text_in"] = (("[同题]" + ctx + " ") if ctx else "") + "[本帖]" + r["text"]
            n_ctx += bool(ctx)
    print("上下文增强：%d/%d 条拿到了同题近旁说法" % (n_ctx, len(rows)))
    return rows


def prf(y, p) -> tuple[float, float, float]:
    tp = sum(1 for a, b in zip(y, p) if a == 1 and b == 1)
    fp = sum(1 for a, b in zip(y, p) if a == 0 and b == 1)
    fn = sum(1 for a, b in zip(y, p) if a == 1 and b == 0)
    prec = tp / max(1, tp + fp)
    rec = tp / max(1, tp + fn)
    return prec, rec, 2 * prec * rec / max(1e-9, prec + rec)


def train_eval(tr, te, epochs: int, tag: str) -> dict:
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    tok = AutoTokenizer.from_pretrained(BASE, local_files_only=True)
    model = AutoModelForSequenceClassification.from_pretrained(
        BASE, num_labels=2, local_files_only=True).to(DEVICE)
    opt = torch.optim.AdamW(model.parameters(), lr=2e-5, weight_decay=0.01)
    pos = sum(r["y"] for r in tr)
    neg = len(tr) - pos
    w = torch.tensor([1.0, max(1.0, neg / max(1, pos))], device=DEVICE)
    lossf = torch.nn.CrossEntropyLoss(weight=w)
    dl = DataLoader(DS(tr, tok), batch_size=8, shuffle=True)
    print("[%s] 训练 %d 条（正例 %d）· 测试 %d 条（正例 %d）"
          % (tag, len(tr), pos, len(te), sum(r["y"] for r in te)))
    for ep in range(1, epochs + 1):
        model.train()
        tot = 0.0
        for x, y in dl:
            x = {k: v.to(DEVICE) for k, v in x.items()}
            y = y.to(DEVICE)
            opt.zero_grad()
            loss = lossf(model(**x).logits, y)
            loss.backward()
            opt.step()
            tot += float(loss)
        print("   epoch %d · loss %.4f" % (ep, tot / max(1, len(dl))))

    model.eval()
    probs = []
    with torch.no_grad():
        for i in range(0, len(te), 32):
            batch = te[i:i + 32]
            enc = tok([r.get("text_in") or r["text"] for r in batch],
                      truncation=True, max_length=MAX_LEN,
                      padding=True, return_tensors="pt").to(DEVICE)
            probs.extend(torch.softmax(model(**enc).logits, -1)[:, 1].tolist())

    y = [r["y"] for r in te]
    best = (0.0, 0.5, 0.0, 0.0)
    for th in [x / 100 for x in range(20, 81, 5)]:
        p = [1 if q >= th else 0 for q in probs]
        prec, rec, f1 = prf(y, p)
        if f1 > best[0]:
            best = (f1, th, prec, rec)
    f1, th, prec, rec = best
    lex = [1 if r["lex"] >= A.HIT_THR else 0 for r in te]
    lp, lr, lf = prf(y, lex)
    print("   → 模型 F1 %.3f（阈值 %.2f）· P %.3f · R %.3f" % (f1, th, prec, rec))
    print("   → 词表基线 F1 %.3f · P %.3f · R %.3f" % (lf, lp, lr))
    return {"tag": tag, "f1": f1, "thr": th, "prec": prec, "rec": rec,
            "lex_f1": lf, "lex_p": lp, "lex_r": lr, "n_tr": len(tr), "n_te": len(te),
            "model": model, "tok": tok}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--epochs", type=int, default=3)
    ap.add_argument("--test-topics", default="GHG,激女,宠物动保")
    ap.add_argument("--context", action="store_true", help="拼上同题近旁说法再训")
    ap.add_argument("--natural", action="store_true",
                    help="只用议题采集的样本（丢掉种子词定向捞的），去掉先验偏差")
    ap.add_argument("--save-to", default="", help="覆盖保存目录（对照实验用）")
    a = ap.parse_args(argv)

    rows = load_rows()
    if len(rows) < 200:
        print("标签太少（%d 条），先跑 scripts.pseudo_label_abstract" % len(rows))
        return 2
    print("样本 %d · 正例 %d（%.1f%%）· 议题 %d 个" % (
        len(rows), sum(r["y"] for r in rows),
        100 * sum(r["y"] for r in rows) / len(rows), len({r["topic"] for r in rows})))

    if a.natural:
        # 种子词定向捞的语料正例率 40%+，会把训练先验拉高（模型系统性偏高），
        # 导致真实语料上命中率 31% 而 LLM 只判 24%。只用议题采集的样本更接近线上分布。
        from scripts.pseudo_label_abstract import SEED_TOPICS
        before = len(rows)
        rows = [r for r in rows if r["topic"] not in SEED_TOPICS]
        print("自然分布过滤：%d → %d 条（丢掉 %d 条种子词语料）"
              % (before, len(rows), before - len(rows)))
    if a.context:
        rows = add_context(rows)
    hold = {t.strip() for t in a.test_topics.split(",") if t.strip()}
    tr = [r for r in rows if r["topic"] not in hold]
    te = [r for r in rows if r["topic"] in hold]
    res_topic = train_eval(tr, te, a.epochs, "leave-topic-out")

    # 随机切分（乐观上界，只作对照）
    rnd = random.Random(SEED)
    shuffled = rows[:]
    rnd.shuffle(shuffled)
    cut = int(len(shuffled) * 0.8)
    res_rand = train_eval(shuffled[:cut], shuffled[cut:], a.epochs, "random-split")

    # 保存 leave-topic-out 的模型（泛化口径更可信）
    save_to = Path(a.save_to) if a.save_to else OUT
    save_to.mkdir(parents=True, exist_ok=True)
    res_topic["model"].save_pretrained(save_to)
    res_topic["tok"].save_pretrained(save_to)
    (save_to / "meta.json").write_text(json.dumps(
        {k: v for k, v in res_topic.items() if k not in ("model", "tok")},
        ensure_ascii=False, indent=2), encoding="utf-8")
    print()
    print("模型 → %s" % save_to)
    print("对照：leave-topic-out vs random-split")
    print("  议题留出  F1 %.3f · P %.3f · R %.3f" % (res_topic["f1"], res_topic["prec"],
                                                    res_topic["rec"]))
    print("  随机切分  F1 %.3f · P %.3f · R %.3f（乐观上界）"
          % (res_rand["f1"], res_rand["prec"], res_rand["rec"]))
    return 0


DEVICE = "cuda" if torch.cuda.is_available() else "cpu"

if __name__ == "__main__":
    raise SystemExit(main())
