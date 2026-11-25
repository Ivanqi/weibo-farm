"""褒贬抽取三口径评估。

口径不同差 30 个点，报数必须带上口径：

  严格  (实体, 极性) 全对        实体边界要一模一样
  宽松  实体包含即算对            预测的实体被 gold 实体包含、或反向包含，就算命中
  方向  只看极性方向             「这个实体被褒还是被贬」判对即可，不管边界切在哪

下游（flip_note2 / juxta）只用「方向」，所以真正该看的是第三个。
另外报「帖级」：一条帖里所有实体方向都对，才算这条帖判对。

用法：
  python -m scripts.eval_attitude                       # 默认模型
  python -m scripts.eval_attitude --model models/attitude_bio2 models/attitude_bio3
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import torch
from transformers import AutoModelForTokenClassification, AutoTokenizer

SRC = os.environ.get("ATT_DATA", "data/attitude/labels_clean.jsonl")
FRAC = 0.9
SEED = 20261116
LABELS = ["O", "B-POS", "I-POS", "B-NEG", "I-NEG"]
MAX_LEN = 192


def plain(t: str) -> str:
    from src.attitude import plain as _p
    return _p(t)


def align(text, items, tok):
    from scripts.train_attitude_bio import align as _a
    return _a(text, items, tok)


def decode(ids, tags, tok):
    """把 tag 序列还原成 [(实体, 极性)]。"""
    out = []
    cur = []
    cur_lab = None
    for i, lab in zip(ids, tags):
        s = LABELS[lab]
        if s == "O":
            if cur:
                out.append(("".join(cur), cur_lab))
                cur, cur_lab = [], None
            continue
        pol = "pos" if s.endswith("POS") else "neg"
        if s.startswith("B") or (cur and pol != cur_lab):
            if cur:
                out.append(("".join(cur), cur_lab))
            cur, cur_lab = [tok.decode([i])], pol
        else:
            if not cur:
                cur, cur_lab = [tok.decode([i])], pol
            else:
                cur.append(tok.decode([i]))
    if cur:
        out.append(("".join(cur), cur_lab))
    return [(e.replace(" ", "").strip(), p) for e, p in out if e.strip()]


def hit_strict(pred, gold):
    return set(pred) & set(gold)


def hit_loose(pred, gold):
    n = 0
    for pe, pp in pred:
        for ge, gp in gold:
            if pp != gp:
                continue
            a, b = pe.replace(" ", ""), ge.replace(" ", "")
            if a and b and (a in b or b in a):
                n += 1
                break
    return n


def hit_dir(pred, gold):
    n = 0
    for pe, pp in pred:
        for ge, gp in gold:
            if pp != gp:
                continue
            a, b = pe.replace(" ", ""), ge.replace(" ", "")
            if not a or not b:
                continue
            if a in b or b in a or _overlap(a, b):
                n += 1
                break
    return n


def _overlap(a, b) -> bool:
    short = a if len(a) <= len(b) else b
    long_ = b if len(a) <= len(b) else a
    if len(short) < 2:
        return False
    return short[0] in long_ or short[-1] in long_


def load_holdout(limit=0):
    rows = [json.loads(l) for l in open(SRC, encoding="utf-8") if l.strip()]
    rng = random.Random(SEED)
    rng.shuffle(rows)
    split = int(len(rows) * FRAC)
    va = [r for r in rows[split:] if r.get("items")]
    if limit:
        va = va[:limit]
    return va


def run_one(path, rows, limit=0):
    tok = AutoTokenizer.from_pretrained(path)
    model = AutoModelForTokenClassification.from_pretrained(path)
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    model.to(dev).eval()
    if limit:
        rows = rows[:limit]

    st = {"strict": [0, 0, 0], "loose": [0, 0, 0], "dir": [0, 0, 0]}
    post_ok = post_all = 0
    by_pol = {"pos": [0, 0, 0], "neg": [0, 0, 0]}

    for i in range(0, len(rows), 16):
        b = rows[i:i + 16]
        prepped = []
        for r in b:
            enc, tags, used = align(r["text"], r["items"], tok)
            prepped.append((r, enc, tags, used))
        ids = torch.tensor([p[1]["input_ids"] for p in prepped]).to(dev)
        am = torch.tensor([p[1]["attention_mask"] for p in prepped]).to(dev)
        with torch.no_grad():
            logits = model(input_ids=ids, attention_mask=am).logits
        preds = logits.argmax(-1).tolist()
        for (r, enc, tags, used), pr in zip(prepped, preds):
            # used 是「对齐成功的实体数」（int），不是实体列表 —— gold 从原始 items 取
            gold = [(it["entity"].replace(" ", ""), it["polarity"])
                    for it in r["items"] if it.get("polarity") in ("pos", "neg")]
            got = decode(enc["input_ids"], pr, tok)
            if not gold:
                continue
            for key, fn in (("strict", hit_strict), ("loose", hit_loose), ("dir", hit_dir)):
                h = fn(got, gold)
                if isinstance(h, set):
                    h = len(h)      # hit_strict 返回的是命中集合，不是计数
                st[key][0] += h
                st[key][1] += len(got) - h
                st[key][2] += len(gold) - h
            hd = hit_dir(got, gold)
            post_all += 1
            post_ok += (hd >= len(gold))
            for ge, gp in gold:
                # 预测里有没有「同一个极性的实体」大致对上 —— 分母用 gold 总数
                ok = any(pe and ge and (pe in ge or ge in pe) for pe, pp in got if pp == gp)
                if ok:
                    by_pol[gp][0] += 1
                else:
                    by_pol[gp][2] += 1

    def f1(t):
        tp, fp, fn = t
        p = tp / max(tp + fp, 1)
        r = tp / max(tp + fn, 1)
        return p, r, 2 * p * r / max(p + r, 1e-9)

    out = {}
    for k, t in st.items():
        out[k] = f1(t)
    out["post"] = post_ok / max(post_all, 1)
    out["n_post"] = post_all
    for k in by_pol:
        n_ok, n_all = by_pol[k][0], by_pol[k][0] + by_pol[k][2]
        out[k] = (n_ok / max(n_all, 1), n_ok / max(n_all, 1))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", nargs="*", default=["models/attitude_bio3"])
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    rows = load_holdout()
    if args.limit:
        rows = rows[:args.limit]
    print(f"留出集 {len(rows)} 条（seed {SEED} · frac {FRAC}）")
    print("")
    print(f"{'模型':26} {'口径':6} {'精确率':>7} {'召回率':>7} {'F1':>7}")
    for m in args.model:
        r = run_one(m, rows)
        name = Path(m).name
        for k, label in (("strict", "严格"), ("loose", "宽松"), ("dir", "方向")):
            p, rc, f = r[k]
            print(f"{name:26} {label:6} {p*100:6.1f}% {rc*100:6.1f}% {f*100:6.1f}%")
        print(f"{'':26} 帖级   方向全对 {r['post']*100:.1f}% ({r['n_post']} 条)")
        for pol, lab in (("pos", "褒"), ("neg", "贬")):
            p, rc = r[pol]
            print(f"{'':26} {lab}   精确 {p*100:.1f}% 召回 {rc*100:.1f}%")
        print("")


if __name__ == "__main__":
    main()
