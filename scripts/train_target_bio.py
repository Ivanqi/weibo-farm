"""靶子抽取 v3：BIO 序列标注。

## 为什么换范式

v2 是「先撒候选再逐个打分」的二分类。三次改动证明这条路到顶了：

    max_n 8→24      覆盖率 +16.2    F1 +0.2
    noun+noun 合并   覆盖率 −0.9     回滚
    话题标签保留      覆盖率 +3.4    F1 −1.1

根因在 `probe_rank.py` 的数字里：

    rank 1     473 条 ( 61.5%)
    rank 2+     93 条 ( 12.1%)   ← 排序问题，BIO 能救
    候选层没抽到 203 条 ( 26.4%)   ← 加候选反而更差（已实验证明）

BIO 不做候选：直接给每个字/词打 B-TGT / I-TGT / O，
「这句话里哪个是靶子」「有几个靶子」由结构强制，不再依赖候选层。

## 标注从哪来

**不重新标**。`data/target/llm.jsonl` 已经有 3,393 条句级标注（DeepSeek 标的
`targets: [{entity, behavior, kind, hostile}]`），只要把 `entity` 对齐到
token 边界就能转 BIO。

实测对齐率：**81.8% 全部对齐 · 3.8% 部分 · 14.5% 对不上**
（对不上的多是标注做了概括 —— 原文「男子虐猫」标成「虐猫者」）

## 对齐规则

entity 的 start / end 都落在 jieba 的 token 边界上才算数。
跨多个 token 时：第一个 B-TGT，后面全 I-TGT。
对不上的**丢弃这条样本**，不硬对齐 —— 硬对齐会教模型给错位置。
"""
from __future__ import annotations

import json
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import cand

LABELS = ["O", "B-TGT", "I-TGT"]
L2I = {l: i for i, l in enumerate(LABELS)}
MODEL = "hfl/chinese-roberta-wwm-ext"
OUT_DIR = os.environ.get("TARGET_OUT", "models/target_bio")
MAX_LEN = 256

# 清洗开关：把「新闻主体」当靶子的样本剔掉。
# 背景 —— 训练集里 35.7% 的敌意靶子是「新闻里的坏人」（机构号转述事件），
# 不是「发帖人在骂谁」。这种样本教模型「事件主体 = 靶子」，
# 而这个判据要的是「发帖人表态攻击的对象」。
FILTER_NEWS = os.environ.get("FILTER_NEWS", "0") == "1"

# 「无靶子」的帖最多留正例帖的 NEG_POST_RATIO 倍。
#
# 原始分布里 82% 的帖是没有靶子的 —— 模型 82% 的梯度花在学「这不是靶子」，
# 只有 18% 在学「靶子长什么样」。把比例压到 1:1，同样标注量能多覆盖正例。
# 0 = 不限（原始分布），1.0 = 正负各半。
NEG_POST_RATIO = float(os.environ.get("NEG_POST_RATIO", "0") or 0)


def _is_news(text: str, ent: str) -> bool:
    """延迟导入，避免 train 时加载 scripts.probe_news_target2 的 argparse。"""
    from scripts.probe_news_target2 import judge
    return judge(text, ent)[0] == "news"


def align(body: str, toks, entities: list[str]) -> list[int] | None:
    """把 entity 映射成 token 级 BIO 标签。对不上返回 None。"""
    starts = {p: k for k, (_, _, p) in enumerate(toks)}
    tags = [L2I["O"]] * len(toks)
    for ent in entities:
        i = body.find(ent)
        if i < 0:
            return None
        j = i + len(ent)
        if i not in starts or j not in starts:
            return None
        a, b = starts[i], starts[j]
        tags[a] = L2I["B-TGT"]
        for k in range(a + 1, b):
            tags[k] = L2I["I-TGT"]
    return tags


def build(rows, max_len: int = MAX_LEN):
    out = []
    drop = 0
    for r in rows:
        text = (r.get("text") or "").strip()
        if not text:
            continue
        body = cand.clean(text)
        if not body:
            continue
        toks = cand.tokens(body)
        if not toks or len(toks) > max_len - 2:
            drop += 1
            continue
        ents = [t["entity"] for t in r.get("targets") or []
                if not (FILTER_NEWS and t.get("hostile")
                        and _is_news(r["text"], t["entity"]))]
        if ents:
            tags = align(body, toks, ents)
            if tags is None:
                drop += 1
                continue
        else:
            tags = [L2I["O"]] * len(toks)
        out.append(([w for w, _, _ in toks], tags))
    return out, drop


def main():
    # 4 GB 显存 + 变长序列会在 ep2/ep3 触发
    # `RuntimeError: CUDA error: an illegal memory access was encountered`。
    # expandable_segments 让分配器复用碎片段，实测能跑完三轮。
    os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
    import torch
    from torch.utils.data import DataLoader, Dataset
    from transformers import (AutoModelForTokenClassification, AutoTokenizer,
                              DataCollatorForTokenClassification)

    from scripts.llm_target import load_jsonl

    DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"设备 {DEVICE}")
    src_path = os.environ.get("TARGET_DATA", "data/target/llm.jsonl")
    rows = [r for r in load_jsonl(src_path)]
    print(f"数据 {src_path}")
    tok = AutoTokenizer.from_pretrained(MODEL)

    class DS(Dataset):
        def __init__(self, items):
            self.items = items

        def __len__(self):
            return len(self.items)

        def __getitem__(self, i):
            words, tags = self.items[i]
            enc = tok(words, is_split_into_words=True, truncation=True,
                      max_length=MAX_LEN, return_tensors=None)
            wid = enc.word_ids()
            lab = []
            for w in wid:
                lab.append(-100 if w is None else tags[w])
            enc["labels"] = lab
            return enc

    # **按话题切分**，不随机切 —— 同一话题的句子句式和用词高度相似，
    # 随机切会让验证集里全是训练集的近邻，F1 虚高 5~10 个点。
    #
    # `__v1__` 是 `merge_target_data.py` 给 v1 那批（无 topic 字段）打的标记，
    # 必须排除在抽样外 —— 否则它如果落进验证集，3,383 条全成了训练集的近邻。
    topics = sorted({r.get("topic") or "（无话题）" for r in rows} - {"__v1__"})
    rng = np.random.default_rng(20261112)
    holdout = set(rng.choice(topics, size=max(1, len(topics) // 10), replace=False).tolist())
    tr_items, va_items = [], []
    seen_t = {}
    for r in rows:
        body = cand.clean((r.get("text") or "").strip())
        if not body:
            continue
        toks = cand.tokens(body)
        if not toks or len(toks) > MAX_LEN - 2:
            continue
        ents = [t["entity"] for t in r.get("targets") or []
                if not (FILTER_NEWS and t.get("hostile")
                        and _is_news(r["text"], t["entity"]))]
        if ents:
            tags = align(body, toks, ents)
            if tags is None:
                continue
        else:
            tags = [L2I["O"]] * len(toks)
        item = ([w for w, _, _ in toks], tags)
        if (r.get("topic") or "（无话题）") in holdout:
            va_items.append(item)
        else:
            tr_items.append(item)
    if NEG_POST_RATIO > 0:
        pos = [x for x in tr_items if any(t != L2I["O"] for t in x[1])]
        neg = [x for x in tr_items if all(t == L2I["O"] for t in x[1])]
        keep = int(len(pos) * NEG_POST_RATIO)
        if len(neg) > keep:
            rng2 = np.random.default_rng(20261112)
            idx = rng2.permutation(len(neg))[:keep]
            neg = [neg[i] for i in sorted(idx.tolist())]
            print(f"负例帖 {len(tr_items)-len(pos)} → {len(neg)}（比例 1:{NEG_POST_RATIO}）")
        tr_items = pos + neg
        rng2 = np.random.default_rng(20261113)
        idx = rng2.permutation(len(tr_items))
        tr_items = [tr_items[i] for i in idx.tolist()]

    print(f"话题 {len(topics)} 个 · 留出 {len(holdout)} 个")
    tr, va = DS(tr_items), DS(va_items)
    n_tgt = sum(1 for _, t in tr_items + va_items if any(x != 0 for x in t))
    n_all = len(tr_items) + len(va_items)
    print(f"可用 {n_all} 条 · 有靶子 {n_tgt} ({n_tgt/max(n_all,1)*100:.1f}%) · "
          f"平均长度 {np.mean([len(t) for _, t in tr_items + va_items]):.1f} token")
    print(f"训练 {len(tr)} · 验证 {len(va)}")

    coll = DataCollatorForTokenClassification(tok)
    model = AutoModelForTokenClassification.from_pretrained(
        MODEL, num_labels=len(LABELS)).to(DEVICE)
    opt = torch.optim.AdamW(model.parameters(), lr=3e-5)
    dl = DataLoader(tr, batch_size=int(os.environ.get('BATCH', '4')), shuffle=True, collate_fn=coll)
    dv = DataLoader(va, batch_size=16, collate_fn=coll)

    def evaluate():
        model.eval()
        tp = fp = fn = 0
        sent_tp = sent_tot = 0
        with torch.no_grad():
            for b in dv:
                b = {k: v.to(DEVICE) for k, v in b.items()}
                pred = model(**b).logits.argmax(-1)
                for p, g in zip(pred.tolist(), b["labels"].tolist()):
                    ps = {i for i, x in enumerate(p) if x == L2I["B-TGT"]}
                    gs = {i for i, x in enumerate(g) if x == L2I["B-TGT"]}
                    tp += len(ps & gs); fp += len(ps - gs); fn += len(gs - ps)
                    if gs:
                        sent_tot += 1
                        sent_tp += 1 if (ps & gs) else 0
        P = tp / (tp + fp) if tp + fp else 0
        R = tp / (tp + fn) if tp + fn else 0
        F = 2 * P * R / (P + R) if P + R else 0
        return P, R, F, sent_tp / max(sent_tot, 1)

    best = 0.0
    for ep in range(3):
        model.train()
        t0, tot = time.time(), 0.0
        for b in dl:
            b = {k: v.to(DEVICE) for k, v in b.items()}
            out = model(**b)
            out.loss.backward()
            opt.step()
            opt.zero_grad()
            tot += out.loss.item()
        P, R, F, sr = evaluate()
        print(f"ep{ep+1} loss {tot/max(len(dl),1):.3f}  P {P:.1%} R {R:.1%} F1 {F:.1%}"
              f"  帖召回 {sr:.1%}  {time.time()-t0:.0f}s")
        if F > best:
            best = F
            os.makedirs(OUT_DIR, exist_ok=True)
            model.save_pretrained(OUT_DIR)
            tok.save_pretrained(OUT_DIR)
            print(f"     ↑ 保存（F1 {F:.1%}）")
    print(f"\n最好 F1 {best:.1%} · 权重 {OUT_DIR}")


if __name__ == "__main__":
    main()
