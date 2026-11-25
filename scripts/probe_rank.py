"""真靶子在候选里排第几。

方案 C（只出 top1）掉的 9.8 个点召回，有多少是「真靶子排第二」？
如果是大头，说明需要的是「选对」而不是「少选」—— BIO 值得做。

## 判据

对每条有标注靶子的帖：
  1. 算所有候选的概率并排序
  2. 找第一个「是真靶子」的候选排在第几（rank，1-based）
  3. 分档：rank 1 / 2 / 3 / 4+ / 完全没抽到（候选层就丢了）

rank 1 的那部分就是 top1 配置能抓到的。
"""
import gc
import json
import os
import sys

import torch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from transformers import AutoModelForSequenceClassification, AutoTokenizer

from scripts.eval_target import match
from scripts.llm_target import load_jsonl
from src import cand

MODEL = "models/target_clf"
BATCH = 32
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"


def main():
    rows = [r for r in load_jsonl("data/target/llm.jsonl") if (r.get("text") or "").strip()]
    tok = AutoTokenizer.from_pretrained(MODEL)
    model = AutoModelForSequenceClassification.from_pretrained(MODEL).to(DEVICE).eval()

    dist = {1: 0, 2: 0, 3: 0, 4: 0}
    not_in = 0
    prob_at = {1: [], 2: [], 3: [], 4: []}
    total = 0
    examples = {2: [], 3: []}

    for i in range(0, len(rows), 16):
        chunk = rows[i:i + 16]
        pr = []
        for r in chunk:
            want = [t["entity"] for t in r["targets"]]
            cs = [c[0] for c in cand.candidates(r["text"])]
            if want and cs:
                pr.append((r, cs, want))
        if not pr:
            continue
        pairs = [(r["text"], c) for r, cs, _ in pr for c in cs]
        probs = []
        with torch.no_grad():
            for j in range(0, len(pairs), BATCH):
                b = pairs[j:j + BATCH]
                enc = tok([t for t, _ in b], [w for _, w in b], truncation=True,
                          max_length=192, padding=True, return_tensors="pt")
                enc = {k: v.to(DEVICE) for k, v in enc.items()}
                probs += torch.softmax(model(**enc).logits, -1)[:, 1].cpu().tolist()
                del enc
        k = 0
        for r, cs, want in pr:
            total += 1
            sc = sorted(zip(cs, probs[k:k + len(cs)]), key=lambda x: -x[1])
            k += len(cs)
            # sc 是 [(候选词, 概率)]，别把 c 当词用
            hit = [cw for cw, _p in sc if any(match(cw, x) for x in want)]
            if not hit:
                not_in += 1
                continue
            first = hit[0]
            pr_at = next(pp for cw, pp in sc if cw == first)
            rank = next(idx + 1 for idx, (cw, _p) in enumerate(sc) if cw == first)
            slot = min(rank, 4)
            dist[slot] += 1
            prob_at[slot].append(pr_at)
            if slot in (2, 3) and len(examples[slot]) < 5:
                examples[slot].append((r["text"][:40], want, first, round(pr_at, 3),
                                       [(c, round(p, 3)) for c, p in sc[:3]]))

    print(f"有靶子且有候选的帖 {total} 条")
    print(f"\n真靶子（按概率最高的那个）排第几：")
    for k in (1, 2, 3, 4):
        n = dist[k]
        avg = sum(prob_at[k]) / len(prob_at[k]) if prob_at[k] else 0
        lbl = "4+" if k == 4 else str(k)
        print(f"  rank {lbl:<3} {n:>4} ({n/total*100:>5.1f}%)   概率中位约 {avg:.2f}")
    print(f"  候选层就没抽到 {not_in:>4} ({not_in/total*100:>5.1f}%)")

    print("\nrank 2 的样例（top1 配置会漏掉这些）：")
    for t, want, first, p, top3 in examples[2]:
        print(f"  {t}")
        print(f"    标注={want}  真靶子={first} {p}  前三={top3}")
    print("\nrank 3 的样例：")
    for t, want, first, p, top3 in examples[3]:
        print(f"  {t}")
        print(f"    标注={want}  真靶子={first} {p}  前三={top3}")

    out = {"total": total, "dist": dist, "not_in": not_in}
    p = "data/target/rank.json"
    with open(p, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f"\n-> {p}")


if __name__ == "__main__":
    torch.cuda.empty_cache()
    gc.collect()
    main()
