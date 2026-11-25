"""主动学习：挑「模型最不确定」的样本去标。

## 为什么比随机采样省

随机抽 2 万条里，只有 14.8% 有靶子 —— 85% 的标注预算花在确认「这条没有靶子」。
而模型对哪些样本犹豫，恰恰是边界样本（`某些人` 是不是靶子 / 「新闻主体」算不算）。

判据用**熵**：模型对每个 token 的 B-TGT / O 分布越接近各半，熵越高。
一条帖的平均熵排序，取最高的一批。

## 一个约束

熵高的帖很多是「模型压根不知道在说谁」（长句、无关话题）。
所以同时要求**至少有一个候选 token 的 B-TGT 概率落在 0.2~0.7**——
模型认为「这里可能是靶子但拿不准」，才是真边界。

## 成本

扫描按 8 条/秒（GPU），挑 1 万条要扫 10 万条候选约 3.5 小时。
先用 `--scan 30000` 试，够挑就够了。
"""
from __future__ import annotations

import os
import random
import re
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts.llm_target import load_jsonl
from src import cand

MARK = re.compile(
    r"(这些|那些|某些|这类|那类|这种|那种|这帮|那帮|这群|那群)[\u4e00-\u9fa5]{2,8}"
    r"|[\u4e00-\u9fa5]{2,6}们"
    r"|(有些|有的|部分)[\u4e00-\u9fa5]{2,8}"
    r"|[\u4e00-\u9fa5]{2,10}的(?:人|网友|粉丝|博主|家伙)"
    r"|(你们|他们|她们)[\u4e00-\u9fa5]{2,8}")
RE_SENT = re.compile(r"[^。！？!?；;\n]{6,200}")

BAND = (0.20, 0.70)      # 「像靶子但拿不准」的概率带
MIN_CHARS = 12


def no_mark_rows() -> list[dict]:
    """从 texts.txt 抽「含群体标记但还没标过」的句子。"""
    done = {(r.get("text") or "")[:60] for p in
            ("data/target/llm.jsonl", "data/target/llm2.jsonl") for r in load_jsonl(p)}
    out, seen = [], set(done)
    with open("data/spammersd/texts.txt", encoding="utf-8") as f:
        for line in f:
            parts = line.rstrip("\n").split("\t", 2)
            if len(parts) < 3:
                continue
            mid, _ts, text = parts
            for s in RE_SENT.findall(text or ""):
                if len(s) < MIN_CHARS or not MARK.search(s):
                    continue
                k = s.strip()[:60]
                if k in seen:
                    continue
                seen.add(k)
                out.append({"mid": mid, "text": s.strip(), "topic": ""})
                break
    return out


def uncertainty(rows: list[dict], batch: int = 32) -> list[dict]:
    """给每条帖算「最大 token 熵」和「处于 BAND 的 token 数」。"""
    import torch
    from src import target_infer as T

    tok, model, _ = T._load("bio")
    scored = []
    for i in range(0, len(rows), batch):
        ch = rows[i:i + batch]
        toks_l, words_l = [], []
        for r in ch:
            body = cand.clean(r["text"])
            ts = cand.tokens(body)
            if not ts or len(ts) > T.MAX_LEN - 2:
                toks_l.append(None)
                words_l.append([])
                continue
            toks_l.append(ts)
            words_l.append([w for w, _, _ in ts])
        idx = [j for j, t in enumerate(toks_l) if t]
        if not idx:
            continue
        enc = tok([words_l[j] for j in idx], is_split_into_words=True,
                  truncation=True, max_length=T.MAX_LEN,
                  padding=True, return_tensors="pt")
        enc = {k: v.to(T.DEVICE) for k, v in enc.items()}
        with torch.no_grad():
            probs = torch.softmax(model(**enc).logits, -1).cpu()
        for n, j in enumerate(idx):
            p1 = probs[n, :, 1]
            ent = float(-(p1 * p1.clamp(min=1e-9).log()
                          + (1 - p1) * (1 - p1).clamp(min=1e-9).log()).mean())
            inband = int(((p1 >= BAND[0]) & (p1 <= BAND[1])).sum())
            scored.append({**ch[j], "ent": round(ent, 4), "inband": inband})
        print(f"  {min(i+batch, len(rows))}/{len(rows)}", end="\r", flush=True)
    print()
    return scored


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--scan", type=int, default=30000, help="扫多少条候选")
    ap.add_argument("--pick", type=int, default=10000, help="挑多少条去标")
    ap.add_argument("--out", default="data/target/tasks3.jsonl")
    a = ap.parse_args()

    rows = no_mark_rows()
    print(f"未标过的候选 {len(rows)} 条")
    rnd = random.Random(20261111)
    if len(rows) > a.scan:
        rows = rnd.sample(rows, a.scan)
        print(f"随机取 {len(rows)} 条算熵")
    scored = uncertainty(rows)
    # 先按「处于 BAND 的 token 数」降序（有边界样本优先），再按熵
    scored.sort(key=lambda r: (-r["inband"], -r["ent"]))
    pick = scored[:a.pick]
    import json
    with open(a.out, "w", encoding="utf-8") as f:
        for r in pick:
            f.write(json.dumps({k: r[k] for k in ("mid", "text", "topic")},
                               ensure_ascii=False) + "\n")
    print(f"挑出 {len(pick)} 条 → {a.out}")
    print(f"  inband 中位 {sorted(x['inband'] for x in pick)[len(pick)//2]}")
    print(f"  熵 中位 {sorted(x['ent'] for x in pick)[len(pick)//2]:.4f}")


if __name__ == "__main__":
    main()
