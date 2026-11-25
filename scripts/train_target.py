"""训一个本地小模型做「候选靶子打分」。

## 为什么是「打分」不是「抽取」

`src/cand.py` 实测：候选召回上限 **80.9%**（89/110），但规则打分最好 F1 只有 10.2%。

```
门槛 1.0  P 6.0%  R 31.8%  F1 10.1%
门槛 1.5  P 7.2%  R 17.3%  F1 10.2%
门槛 2.5  P 1.3%  R  1.8%  F1  1.5%
```

**候选够用，打分不行。** 所以任务降级成一个二分类：

    输入  [CLS] 整句 [SEP] 候选词
    输出  这个候选是不是真靶子

这是标准的句子对分类，BERT-base 就能做，而且**本机 CPU 跑得动**
（22 核，一条 ~30ms）。

## 数据

`data/target/llm.jsonl`：DeepSeek 抽的靶子，扩到 3,000 条。
正例 = 候选与标注靶子能对上（宽松匹配：相等 / 子串）。
负例 = 候选与所有标注靶子都对不上。

正负比严重不均（估计 1:10），所以用 `pos_weight` 而不是重采样 ——
重采样会让模型把「像靶子的词」全判成正，精确率塌掉。

## 为什么不训「生成式」

1.5B 以下的小模型做 JSON 结构化输出很不稳（我家这台的 RTX 500 只有 4 GB 显存），
而分类任务只需要 1 亿参数的编码器。**任务降级比换大模型划算。**
"""
from __future__ import annotations

import json
import os
import random
import sys

import torch
from torch.utils.data import Dataset

from src import cand
from scripts.llm_target import load_jsonl

DEVICE = "cuda" if torch.cuda.is_available() else "cpu"

MODEL = "hfl/chinese-roberta-wwm-ext"
MAX_LEN = 192
OUT_DIR = "models/target_clf"    # 权重进 models/，不放 data/（data 是可重生成的）


def _match(a: str, b: str) -> bool:
    return a == b or (len(a) >= 2 and len(b) >= 2 and (a in b or b in a))


def build_pairs(rows: list[dict], neg_ratio: float = 6.0,
                seed: int = 20261111) -> list[tuple[str, str, int]]:
    """-> [(句子, 候选, 0/1)]。

    负例按 `neg_ratio` 倍采样 —— 全收会有 1:10 以上，训练慢且没意义。
    """
    random.seed(seed)
    pos, neg = [], []
    for r in rows:
        text = r.get("text") or ""
        want = [t["entity"] for t in r.get("targets") or []]
        if not text.strip():
            continue
        for w, _, _ in cand.candidates(text):
            if any(_match(w, x) for x in want):
                pos.append((text, w, 1))
            else:
                neg.append((text, w, 0))
    random.shuffle(neg)
    keep = min(len(neg), int(len(pos) * neg_ratio))
    out = pos + neg[:keep]
    random.shuffle(out)
    return out


class PairDS(Dataset):
    def __init__(self, pairs, tok, max_len=MAX_LEN):
        self.pairs = pairs
        self.tok = tok
        self.max_len = max_len

    def __len__(self):
        return len(self.pairs)

    def __getitem__(self, i):
        text, w, y = self.pairs[i]
        enc = self.tok(text, w, truncation=True, max_length=self.max_len,
                       padding="max_length", return_tensors="pt")
        item = {k: v.squeeze(0) for k, v in enc.items()}
        item["labels"] = torch.tensor(y, dtype=torch.long)
        return item


def train(epochs: int = 3, bs: int = 16, lr: float = 2e-5,
          neg_ratio: float = 6.0, limit: int = 0, log=print) -> None:
    from transformers import (AutoModelForSequenceClassification,
                              AutoTokenizer, get_linear_schedule_with_warmup)

    import os as _os
    src = _os.environ.get("TARGET_DATA", "data/target/llm.jsonl")
    rows = load_jsonl(src)
    if limit:
        rows = rows[:limit]
    log(f"数据 {src} · {len(rows)} 条")

    # **按话题切分**，不按行序切。同一话题的句子句式和用词高度相似，
    # 顺序切会让验证集紧挨着训练集，F1 虚高 5~10 个点。
    # 用 v1 数据（没有 topic 字段）时全部落进同一个桶，退回顺序切分。
    import random as _rnd
    topics = sorted({r.get("topic") or "" for r in rows})
    if len(topics) > 10:
        hold = set(_rnd.Random(20261112).sample(topics, max(1, len(topics) // 10)))
        tr_rows = [r for r in rows if (r.get("topic") or "") not in hold]
        va_rows = [r for r in rows if (r.get("topic") or "") in hold]
        log(f"话题 {len(topics)} 个 · 留出 {len(hold)} 个 → 训练 {len(tr_rows)} / 验证 {len(va_rows)} 条帖子")
    else:
        cut = int(len(rows) * 0.9)
        tr_rows, va_rows = rows[:cut], rows[cut:]
    pairs = build_pairs(tr_rows, neg_ratio)
    va_pairs = build_pairs(va_rows, neg_ratio, seed=99)
    n_pos = sum(y for _, _, y in pairs)
    log(f"训练对 {len(pairs)} 条（正 {n_pos} / 负 {len(pairs)-n_pos}）· 验证对 {len(va_pairs)}")
    if n_pos < 50:
        log("正例太少，先多跑点标注")
        return
    tr, va = pairs, va_pairs
    log(f"训练 {len(tr)} · 验证 {len(va)}")

    tok = AutoTokenizer.from_pretrained(MODEL)
    model = AutoModelForSequenceClassification.from_pretrained(MODEL, num_labels=2)
    model.to(DEVICE)
    log(f"设备 {DEVICE}" + (f" · {torch.cuda.get_device_name(0)}" if DEVICE == "cuda" else ""))
    ds_tr = PairDS(tr, tok)
    ds_va = PairDS(va, tok)
    dl_tr = torch.utils.data.DataLoader(ds_tr, batch_size=bs, shuffle=True)
    dl_va = torch.utils.data.DataLoader(ds_va, batch_size=bs)

    # 正例少，给正类加权 —— 比上采样稳（上采样会让模型把所有像靶子的词都判正）
    # 权重张量必须和目标同设备 —— CrossEntropyLoss 的 weight 在 CPU 上、
    # logits 在 cuda 上会抛
    # `Expected all tensors to be on the same device, but found at least two devices`
    pw = torch.tensor([1.0, max(1.0, (len(pairs) - n_pos) / max(n_pos, 1))]).to(DEVICE)
    lossf = torch.nn.CrossEntropyLoss(weight=pw)
    opt = torch.optim.AdamW(model.parameters(), lr=lr)
    total = len(dl_tr) * epochs
    sch = get_linear_schedule_with_warmup(opt, int(total * 0.1), total)

    best = 0.0
    for ep in range(epochs):
        model.train()
        run = 0.0
        for i, b in enumerate(dl_tr):
            b = {k: v.to(DEVICE) for k, v in b.items()}
            y = b.pop("labels")
            out = model(**b)
            loss = lossf(out.logits, y)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            sch.step()
            opt.zero_grad()
            run += loss.item()
            if (i + 1) % 20 == 0:
                log(f"  ep{ep+1} {i+1}/{len(dl_tr)} loss {run/(i+1):.4f}")

        p, r, f = evaluate(model, dl_va)
        log(f"  ep{ep+1} 验证 P {p:.1%} R {r:.1%} F1 {f:.1%}")
        if f > best:
            best = f
            os.makedirs(OUT_DIR, exist_ok=True)
            model.save_pretrained(OUT_DIR)
            tok.save_pretrained(OUT_DIR)
            log(f"  → 保存（F1 {f:.1%}）")
    log(f"最好 F1 {best:.1%}")


@torch.no_grad()
def evaluate(model, dl) -> tuple[float, float, float]:
    model.eval()
    tp = fp = fn = 0
    for b in dl:
        b = {k: v.to(DEVICE) for k, v in b.items()}
        y = b.pop("labels")
        pred = model(**b).logits.argmax(-1).cpu()
        for t, q in zip(y.tolist(), pred.tolist()):
            if q == 1 and t == 1:
                tp += 1
            elif q == 1 and t == 0:
                fp += 1
            elif q == 0 and t == 1:
                fn += 1
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return p, r, f


def predict(text: str, threshold: float = 0.9, max_n: int = 1) -> list[dict]:
    """用训好的模型给候选打分。默认只出 1 个靶子。

    ## 为什么默认值是 0.9 / 1 而不是 0.5 / 2

    实测同一批 3,426 条帖，七档配置：

        配置                    P       R      F1    帖召回   留空
        thr0.5 不限          24.2%   64.0%  35.1%   69.3%   88.6%
        thr0.5 top2          36.6%   58.1%  44.9%   66.4%   88.6%
        thr0.5 top1          49.4%   49.0%  49.2%   59.6%   88.6%
        thr0.9 top2          44.4%   56.4%  49.7%   64.5%   93.6%
        thr0.9 top1          59.5%   48.3%  53.3%   58.6%   93.6%   ← 默认
        thr0.95 top1         64.0%   47.4%  54.5%   57.6%   95.4%
        thr0.98 top1         74.4%   42.3%  53.9%   51.4%   98.0%

    `max_n` 从 2 收到 1 涨 14 个点精确率（36.6% → 49.4%），
    `threshold` 从 0.5 提到 0.9 再涨 10 个点（49.4% → 59.5%）。

    代价是召回掉 9.8 个点（58.1% → 48.3%）。**这个判据是给人看的候选**，
    精确率比召回重要 —— 报错了人要一条条排除，漏了人本来也不知道有。
    """
    from transformers import AutoModelForSequenceClassification, AutoTokenizer
    tok = AutoTokenizer.from_pretrained(OUT_DIR)
    model = AutoModelForSequenceClassification.from_pretrained(OUT_DIR)
    model.to(DEVICE).eval()
    cs = cand.candidates(text)
    if not cs:
        return []
    enc = tok([text] * len(cs), [w for w, _, _ in cs], truncation=True,
              max_length=MAX_LEN, padding=True, return_tensors="pt")
    enc = {k: v.to(DEVICE) for k, v in enc.items()}
    with torch.no_grad():
        prob = torch.softmax(model(**enc).logits, -1)[:, 1].cpu().tolist()
    out = [{"entity": w, "prob": round(p, 3), "src": s}
           for (w, _, s), p in zip(cs, prob) if p >= threshold]
    out.sort(key=lambda d: -d["prob"])
    return out[:max_n]


if __name__ == "__main__":
    if "--predict" in sys.argv:
        i = sys.argv.index("--predict")
        print(predict(sys.argv[i + 1] if len(sys.argv) > i + 1 else "测试"))
    else:
        train()
