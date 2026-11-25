"""两个反讽模型在同一批数据上并列 —— 唯一变量是标注来源。

    models/irony_wsl    16,000 条 DeepSeek 标的        dev F1 47.9%
    models/irony_ciron  6,963 条真人标的（Ciron）      dev F1 51.0% / test 55.8%

## 为什么必须并列比

ACL 2026 那篇的结论是「合成数据训的模型到真实数据上塌」。
我上一轮量出 47.9% → 31.8%，但那是在**单模型**上量的，
没有排除「换数据也救不了」这个解释。

## 评估口径

gold = LLM 复核（`data/irony/real_eval.jsonl` 里已有的 `llm` 字段，不重跑）。
每个模型各扫一遍阈值，看**各自最优阈值下**的 F1。

用法：
    "$PY" -u scripts/eval_irony_compare.py
"""
import os
import sys
import json

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import torch
from transformers import AutoTokenizer, AutoModelForSequenceClassification

CACHE = "data/irony/real_eval.jsonl"
MODELS = [("wsl", "models/irony_wsl"), ("ciron", "models/irony_ciron")]
BATCH = 32
MAX_LEN = 256


def score_all(rows, path):
    tok = AutoTokenizer.from_pretrained(path)
    m = AutoModelForSequenceClassification.from_pretrained(path)
    m.eval()
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    m = m.to(dev)
    out = []
    for i in range(0, len(rows), BATCH):
        chunk = [r["text"][:800] for r in rows[i:i + BATCH]]
        b = tok(chunk, truncation=True, max_length=MAX_LEN,
                padding="max_length", return_tensors="pt")
        b = {k: v.to(dev) for k, v in b.items()}
        with torch.no_grad():
            out.extend(m(**b).logits.softmax(-1)[:, 1].tolist())
    return out


def sweep(rows, key):
    best = (0.0, 0.5, 0.0, 0.0, 0)
    for i in range(1, 96):
        thr = i / 100.0
        tp = fp = fn = 0
        for r in rows:
            p = r[key] >= thr
            g = r["llm"] == "是"
            if p and g:
                tp += 1
            elif p and not g:
                fp += 1
            elif g and not p:
                fn += 1
        prec = tp / (tp + fp) if tp + fp else 0.0
        rec = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
        if f1 > best[0]:
            best = (f1, thr, prec, rec, tp + fp)
    return best


def main():
    if not os.path.exists(CACHE):
        print("缺 %s —— 先跑 scripts/eval_irony_real.py" % CACHE)
        return 1
    rows = []
    with open(CACHE, encoding="utf-8") as f:
        for line in f:
            d = json.loads(line)
            if d.get("llm") in ("是", "否"):
                rows.append(d)
    print("有效 %d 条 · gold 正例 %d" % (len(rows), sum(1 for r in rows if r["llm"] == "是")))
    print("来源 ", {s: sum(1 for r in rows if r.get("src") == s) for s in ("event", "daily")})
    print("")

    for name, path in MODELS:
        if not os.path.isdir(path):
            print("%-6s 目录不存在 %s" % (name, path))
            continue
        ss = score_all(rows, path)
        for r, s in zip(rows, ss):
            r[name] = s
        f1, thr, prec, rec, npos = sweep(rows, name)
        print("%-6s 最优阈值 %.2f · P %.1f%% R %.1f%% F1 %.1f%% · 判正 %d"
              % (name, thr, 100 * prec, 100 * rec, 100 * f1, npos))
        # 按来源拆
        for src in ("event", "daily"):
            sub = [r for r in rows if r.get("src") == src]
            if not sub:
                continue
            p = sum(1 for r in sub if r[name] >= thr)
            g = sum(1 for r in sub if r["llm"] == "是")
            print("        %-5s n=%-4d 判正 %-4d(%.1f%%)  gold 正 %d"
                  % (src, len(sub), p, 100.0 * p / len(sub), g))

    # 两个模型的一致性
    a = [r["wsl"] >= 0.35 for r in rows]
    b = [r["ciron"] >= sweep(rows, "ciron")[1] for r in rows]
    same = sum(1 for x, y in zip(a, b) if x == y)
    print("\n两模型判定一致 %d/%d = %.1f%%" % (same, len(rows), 100.0 * same / len(rows)))
    print("都判正 %d · 只有 wsl %d · 只有 ciron %d"
          % (sum(1 for x, y in zip(a, b) if x and y),
             sum(1 for x, y in zip(a, b) if x and not y),
             sum(1 for x, y in zip(a, b) if y and not x)))

    json.dump([{k: r.get(k) for k in ("text", "src", "llm", "wsl", "ciron")}
               for r in rows], open("data/irony/compare.json", "w"),
              ensure_ascii=False, indent=1)
    print("\n→ data/irony/compare.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
