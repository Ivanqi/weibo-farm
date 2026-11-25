"""真实数据上量反讽模型的精度。

留出集 F1 47.9% 是「同一标注口径下的 BERT 分数」。真实场景没有标注，
所以用 LLM 复核 538 条事件转发 + 300 条随机日常，算三件事：

1. BERT 判反讽的那批，LLM 同意多少（精度）
2. BERT 漏掉的那批，LLM 认为是反讽多少（召回上限）
3. 「BERT 判 + LLM 确认」这条路能不能当判据用

用法：
    "$PY" -u scripts/eval_irony_real.py --limit 600 --workers 8
"""
import os
import sys
import json
import glob
import random
import argparse
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.envfile import load_dotenv, get
import scripts.llm_irony as LI

OUT = "data/irony/real_eval.jsonl"
THR = float(os.environ.get("IRONY_THR", "0.06"))


def event_texts():
    """六份卫生巾事件的转发正文（去掉「转发微博」空文）。"""
    out = []
    for p in sorted(glob.glob("data/events/*.json")):
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        for r in (d.get("reposts_list") or []):
            x = (r.get("x") or "").strip()
            if len(x) >= 10 and x not in ("转发微博", "转发", "Repost", "轉發微博"):
                out.append({"mid": str(d.get("mid") or p), "text": x, "src": "event"})
    return out


def daily_texts(limit=300, seed=20261115):
    """随机日常帖当负例对照，看假阳性率。"""
    out = []
    rng = random.Random(seed)
    path = "data/spammersd/texts.txt"
    if not os.path.exists(path):
        return out
    with open(path, encoding="utf-8", errors="ignore") as f:
        rows = f.readlines()
    rng.shuffle(rows)
    for line in rows:
        parts = line.rstrip().split(chr(9), 2)
        if len(parts) < 3:
            continue
        t = parts[2].strip()
        if 20 <= len(t) <= 300:
            out.append({"mid": parts[0], "text": t, "src": "daily"})
        if len(out) >= limit:
            break
    return out


def bert_scores(texts):
    """进程级加载一次模型，批量算分数。"""
    import torch
    from transformers import AutoTokenizer, AutoModelForSequenceClassification
    tok, mdl, cache = None, None, {}
    def load():
        nonlocal tok, mdl
        if mdl is None:
            P = os.environ.get("IRONY_MODEL", "models/irony_wsl")
            tok = AutoTokenizer.from_pretrained(P)
            mdl = AutoModelForSequenceClassification.from_pretrained(P)
            mdl.eval()
            if torch.cuda.is_available():
                mdl = mdl.to("cuda")
        return tok, mdl
    tok, mdl = load()
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    out = []
    for i in range(0, len(texts), 32):
        chunk = texts[i:i + 32]
        b = tok([t[:800] for t in chunk], truncation=True, max_length=256,
                padding="max_length", return_tensors="pt")
        b = {k: v.to(dev) for k, v in b.items()}
        with torch.no_grad():
            p = mdl(**b).logits.softmax(-1)[:, 1].tolist()
        out.extend(p)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=600)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--daily", type=int, default=300)
    ap.add_argument("--out", default=OUT)
    args = ap.parse_args()

    load_dotenv()
    key = get("DEEPSEEK_API_KEY")
    if not key:
        print("没有 DEEPSEEK_API_KEY")
        return 1

    rows = event_texts()
    print("事件转发 %d 条" % len(rows))
    rows += daily_texts(args.daily)
    print("加日常 %d 条 → 共 %d" % (args.daily, len(rows)))
    random.Random(20261115).shuffle(rows)
    rows = rows[:args.limit]

    print("算 BERT 分数…")
    ss = bert_scores([r["text"] for r in rows])
    for r, s in zip(rows, ss):
        r["bert"] = round(s, 4)
        r["bert_pos"] = s >= THR

    print("LLM 复核 %d 条（%d 并发）…" % (len(rows), args.workers))
    def one(r):
        try:
            d = LI.label_one({"mid": r["mid"], "text": r["text"]}, key)
            r["llm"] = "是" if d.get("irony") else ("否" if d.get("irony") is False else "")
            r["kind"] = d.get("kind") or ""
            r["why"] = (d.get("why") or "")[:80]
        except Exception as e:
            r["llm"] = ""
            r["err"] = str(e)[:60]
        return r
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        rows = list(ex.map(one, rows))

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    ok = [r for r in rows if r.get("llm")]
    bp = [r for r in ok if r["bert_pos"]]
    llm_pos = [r for r in ok if r["llm"] != "否"]
    print("")
    print("有效 %d 条" % len(ok))
    print("BERT 判正 %d (%.1f%%)" % (len(bp), 100.0 * len(bp) / max(1, len(ok))))
    print("LLM 判正 %d (%.1f%%)" % (len(llm_pos), 100.0 * len(llm_pos) / max(1, len(ok))))
    if bp:
        agree = sum(1 for r in bp if r["llm"] != "否")
        print("BERT 判正的里面 LLM 同意 %d = 精度 %.1f%%" % (agree, 100.0 * agree / len(bp)))
    if llm_pos:
        cover = sum(1 for r in llm_pos if r["bert_pos"])
        print("LLM 判正的里面 BERT 抓到 %d = 召回 %.1f%%" % (cover, 100.0 * cover / len(llm_pos)))
    # 按来源分
    for src in ("event", "daily"):
        sub = [r for r in ok if r.get("src") == src]
        if not sub:
            continue
        b = sum(1 for r in sub if r["bert_pos"])
        l = sum(1 for r in sub if r["llm"] != "否")
        print("  %-6s n=%-4d BERT %d (%.1f%%) · LLM %d (%.1f%%)"
              % (src, len(sub), b, 100.0 * b / len(sub), l, 100.0 * l / len(sub)))
    print("")
    print("BERT 判正但 LLM 说不是的（假阳性）：")
    for r in [x for x in bp if x["llm"] == "否"][:6]:
        print("  %.3f %s" % (r["bert"], r["text"][:60]))
    print("LLM 判正但 BERT 漏的（假阴性）：")
    for r in [x for x in llm_pos if not x["bert_pos"]][:6]:
        print("  %.4f %s" % (r["bert"], r["text"][:60]))
    print("")
    print("→", args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
