"""态度抽取：BIO 序列标注，四个实体标签。

和靶子 BIO 的差别：
  靶子  B-TGT / I-TGT             ——「谁被骂」，二值
  态度  B-POS / I-POS / B-NEG / I-NEG ——「对谁什么态度」，带极性

中性实体（neu）不标 —— 占 5.8%（188/3222），且和「没实体」在标注上区分度低，
混进去会把模型往「见名词就标」带偏（靶子那轮的教训）。

跑在 WSL 上（Windows 侧 4 GB 卡训练超过 20 分钟必崩，见 AGENTS.md）。
"""
from __future__ import annotations

import json
import os
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.endpoints import E
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
os.environ.setdefault("HF_ENDPOINT", (E.base.hf_mirror))

import numpy as np                                          # noqa: E402
import torch                                                # noqa: E402
from torch.utils.data import DataLoader, Dataset            # noqa: E402
from transformers import (AutoModelForTokenClassification,  # noqa: E402
                          AutoTokenizer)

MODEL = "hfl/chinese-roberta-wwm-ext"
# 默认读去重版。
# labels.jsonl 是两轮跑的追加结果 —— 4,394 个 mid 各出现 2 次、文本和标签完全一样，
# 相当于隐式把每个样本训了 2 遍（也因此 ep1 就最好、后面全在过拟合）。
DATA = os.environ.get("ATT_DATA", "data/attitude/labels_clean.jsonl")
OUT_DIR = os.environ.get("ATT_OUT", "models/attitude_bio")
MAX_LEN = int(os.environ.get("MAX_LEN", "160"))
BATCH = int(os.environ.get("BATCH", "8"))
EPOCHS = int(os.environ.get("EPOCHS", "4"))
LR = float(os.environ.get("LR", "3e-5"))
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"

LABELS = ["O", "B-POS", "I-POS", "B-NEG", "I-NEG"]
L2I = {l: i for i, l in enumerate(LABELS)}


def align(text, items, tok):
    """实体必须落在 token 边界上；对不上的整条丢弃（不硬对齐）。"""
    enc = tok(text, truncation=True, max_length=MAX_LEN, return_offsets_mapping=True,
              padding="max_length", return_tensors=None)
    off = enc["offset_mapping"]
    tags = [L2I["O"]] * len(off)
    used = 0
    for it in items:
        if it["polarity"] == "neu":
            continue
        e = it["entity"]
        st = text.find(e)
        if st < 0:
            continue
        en = st + len(e)
        hit = [i for i, (a, b) in enumerate(off) if a < en and b > st and b > a]
        if not hit:
            continue
        pre = "B-" if it["polarity"] == "pos" else "B-"
        pol = "POS" if it["polarity"] == "pos" else "NEG"
        tags[hit[0]] = L2I[f"B-{pol}"]
        for i in hit[1:]:
            tags[i] = L2I[f"I-{pol}"]
        used += 1
    return {k: (v if k != "offset_mapping" else None) for k, v in enc.items()
            if k in ("input_ids", "attention_mask")}, tags, used


class DS(Dataset):
    def __init__(self, rows):
        self.rows = rows

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, i):
        r = self.rows[i]
        return {"input_ids": r["input_ids"], "attention_mask": r["attention_mask"],
                "labels": r["tags"]}


# 负向样本上采样。
#
# 实测训练集 pos 7,792 / neg 3,262 = 2.39 : 1，直接后果是 neg 的 F1 比 pos 低 9.5 点
# （46.0% vs 54.4%）。模型见到的负向标签只有正向的 42%。
#
# 上采样的是「帖子」不是「标签」：只重复 neg_only / mixed 那 1,986 条，
# 按 NEG_REPEAT 倍塞回训练集。上限 2 倍 —— 超过就是背诵了。
NEG_REPEAT = int(os.environ.get("NEG_REPEAT", "0"))
# 实体替换增强：把一条样本里的实体换成「同长度、同极性」的另一个实体。
#
# 为什么需要：训练集 20,628 个实体里 15,182 个是唯一的 —— 平均每个实体只出现
# 1.36 次。模型记不住「哪些词算实体」，只能从上下文位置去猜。把实体换掉、
# 标签跟着换，一条样本能拆成十几条，模型被迫学「这个位置该不该标 B-TGT」
# 而不是「安踏篮球这个词我见过」。
#
# 为什么必须同长度：BIO 标签按字符对齐，长度变了对齐会错位。
ENTITY_REPLACE = int(os.environ.get("ENTITY_REPLACE", "0"))

NEG_MAX_REPEAT = 2


def _neg_share(r) -> int:
    return sum(1 for it in r["items"] if it.get("polarity") == "neg")



def _replacement_pool(rows):
    """{ (长度, 极性): [实体...] }，只收 2~6 字的，太长的替换会读起来很怪。"""
    pool = {}
    for r in rows:
        for it in (r.get("items") or []):
            e = (it.get("entity") or "").strip()
            pol = it.get("polarity")
            if pol not in ("pos", "neg") or not (2 <= len(e) <= 6):
                continue
            pool.setdefault((len(e), pol), []).append(e)
    return {k: sorted(set(v)) for k, v in pool.items() if len(v) >= 20}


def _augment(rows, pool, times, seed=20261119):
    """每条样本再做 times-1 个变体。只换第一个实体，避免一条样本里多处替换互相干扰。"""
    out = list(rows)
    for _ in range(max(0, times - 1)):
        for r in rows:
            items = r.get("items") or []
            if not items:
                continue
            it = items[0]
            e = (it.get("entity") or "").strip()
            pol = it.get("polarity")
            cands = pool.get((len(e), pol)) or []
            # 排除自己，否则等于原样复制
            cands = [c for c in cands if c != e]
            if not cands:
                continue
            new = cands[int(random.random() * len(cands)) % len(cands)]
            txt = r.get("text") or ""
            if txt.count(e) != 1:
                continue          # 出现多次就不动，替换哪一处都可能改错意思
            nr = dict(r)
            nr["text"] = txt.replace(e, new, 1)
            nr["items"] = [dict(it, entity=new)] + [dict(x) for x in items[1:]]
            out.append(nr)
    random.Random(seed).shuffle(out)
    return out


def build(src, tok, frac=0.9, seed=20261116):
    rows = [json.loads(l) for l in open(src, encoding="utf-8") if l.strip()]
    rng = random.Random(seed)
    rng.shuffle(rows)
    split = int(len(rows) * frac)
    tr_rows = rows[:split]
    if ENTITY_REPLACE > 1:
        pool = _replacement_pool(rows)
        tr_rows = _augment(tr_rows, pool, ENTITY_REPLACE)
        print(f"实体替换 ×{ENTITY_REPLACE} → 训练集 {len(tr_rows)} 条 · 池 {len(pool)} 组")

    if NEG_REPEAT > 0:
        rep = min(NEG_REPEAT, NEG_MAX_REPEAT)
        dense = [r for r in tr_rows if _neg_share(r) >= 2]
        extra = dense * (rep - 1)
        if extra:
            print(f"负向密集帖 {len(dense)} 条 × {rep} → 训练集 {len(tr_rows)} → {len(tr_rows)+len(extra)}")
            tr_rows = tr_rows + extra
            random.Random(seed + 1).shuffle(tr_rows)
    def prep(rs):
        out = []
        for r in rs:
            enc, tags, used = align(r["text"], r["items"], tok)
            out.append({**enc, "tags": tags, "used": used, "text": r["text"]})
        return out
    return prep(tr_rows), prep(rows[split:])


def evaluate(model, rows, dev):
    model.eval()
    tp = fp = fn = 0
    post_hit = post_ok = 0
    for i in range(0, len(rows), 16):
        b = rows[i:i + 16]
        ids = torch.tensor([x["input_ids"] for x in b]).to(dev)
        am = torch.tensor([x["attention_mask"] for x in b]).to(dev)
        with torch.no_grad():
            logits = model(input_ids=ids, attention_mask=am).logits
        pred = logits.argmax(-1).tolist()
        for x, p in zip(b, pred):
            gold = set(); got = set()
            cur = None
            for t, lab in zip(x["tags"], p):
                if lab in (L2I["B-POS"], L2I["B-NEG"]):
                    cur = (t, lab)
                elif lab in (L2I["I-POS"], L2I["I-NEG"]) and cur:
                    cur = (cur[0], cur[1])
                else:
                    if cur:
                        got.add(cur); cur = None
            if cur:
                got.add(cur)
            cur = None
            for t, lab in zip(x["tags"], x["tags"]):
                if lab in (L2I["B-POS"], L2I["B-NEG"]):
                    cur = (t, lab)
                elif lab in (L2I["I-POS"], L2I["I-NEG"]) and cur:
                    cur = (cur[0], cur[1])
                else:
                    if cur:
                        gold.add(cur); cur = None
            if cur:
                gold.add(cur)
            tp += len(gold & got)
            fp += len(got - gold)
            fn += len(gold - got)
            if gold:
                post_hit += 1
                if gold & got:
                    post_ok += 1
    p = tp / (tp + fp) if tp + fp else 0
    r = tp / (tp + fn) if tp + fn else 0
    f = 2 * p * r / (p + r) if p + r else 0
    return p, r, f, (post_ok / post_hit if post_hit else 0), post_hit


def train():
    print(f"设备 {DEVICE} · 数据 {DATA}", flush=True)
    tok = AutoTokenizer.from_pretrained(MODEL)
    tr, va = build(DATA, tok)
    tr = [x for x in tr if x["input_ids"]]
    va = [x for x in va if x["input_ids"]]
    n_pos = sum(1 for x in tr for t in x["tags"] if t in (L2I["B-POS"], L2I["I-POS"]))
    n_neg = sum(1 for x in tr for t in x["tags"] if t in (L2I["B-NEG"], L2I["I-NEG"]))
    print(f"训练 {len(tr)} · 验证 {len(va)} · 正标签 {n_pos} · 负标签 {n_neg}", flush=True)

    model = AutoModelForTokenClassification.from_pretrained(
        MODEL, num_labels=len(LABELS)).to(DEVICE)
    opt = torch.optim.AdamW(model.parameters(), lr=LR)
    dl = DataLoader(DS(tr), batch_size=BATCH, shuffle=True,
                    collate_fn=lambda xs: {k: torch.tensor([x[k] for x in xs]) for k in xs[0]})

    best = 0.0
    Path(OUT_DIR).mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    for ep in range(1, EPOCHS + 1):
        model.train()
        tot = 0.0
        for step, b in enumerate(dl):
            b = {k: v.to(DEVICE) for k, v in b.items()}
            out = model(**b)
            out.loss.backward()
            opt.step(); opt.zero_grad()
            tot += out.loss.item()
            if (step + 1) % 100 == 0:
                print(f"  ep{ep} {step+1}/{len(dl)} loss {tot/(step+1):.4f}", flush=True)
        p, r, f, ph, n = evaluate(model, va, DEVICE)
        print(f"ep{ep} loss {tot/len(dl):.4f}  P {p:.1%} R {r:.1%} F1 {f:.1%}  帖召回 {ph:.1%} ({n})  {time.time()-t0:.0f}s", flush=True)
        if f > best:
            best = f
            model.save_pretrained(OUT_DIR); tok.save_pretrained(OUT_DIR)
            print(f"    ↑ 保存（F1 {f:.1%}）", flush=True)
    print(f"最好 F1 {best:.1%} → {OUT_DIR}", flush=True)


if __name__ == "__main__":
    train()
