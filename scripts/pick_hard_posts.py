"""挑「模型抽不到实体、但句子里明显有态度」的帖去补标。

和 pick_neg_posts.py 的区别：那个按「有没有负向词」筛（类别配比），
这个按「模型抽出了几个实体」筛（能力缺口）。

为什么需要：误差分解显示 65% 的生产 F1 里，36.4% 的损失是「gold 有实体、
模型没抽到」，而阈值扫描证明这不是门槛问题（0.02 和 0.30 的结果完全一样），
是模型压根没在那个位置输出 B-TGT。要修只能喂「它漏掉的那类样本」。

用法：
    python -m scripts.pick_hard_posts --scan 20000 --want 5000
产物 data/attitude/tasks_hard.jsonl
"""
import os
import sys
import json
import random
import argparse
import re

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import attitude as A

OUT = os.environ.get("HARD_OUT", "data/attitude/tasks_hard.jsonl")
DONE = ("data/attitude/labels_clean.jsonl",
        "data/attitude/labels_v2.jsonl",
        "data/attitude/labels_v3.jsonl",
        "data/attitude/labels_hard.jsonl",
        "data/attitude/labels.jsonl")

# 有态度但未必有实体的词。命中说明「这句在评价什么」，模型却给不出实体 = 漏抽。
ATT_WORDS = re.compile(
    r"(垃圾|恶心|离谱|无语|黑心|坑人|骗人|忽悠|失望|翻车|牛逼|厉害|优秀|"
    r"靠谱|良心|推荐|好用|喜欢|讨厌|难受|生气|愤怒|搞笑|离谱|过分|过分了|"
    r"支持|反对|佩服|鄙视|羞耻|丢人|优秀|漂亮|难看|贵|便宜|值|不值得|"
    r"差劲|优秀|糟糕|完美|一般|还行|拉胯|拉跨|不行|可以|真香|够呛|好笑)")
MIN_CHARS = 12
MAX_CHARS = 140


def done_ids():
    s = set()
    for p in DONE:
        if not os.path.exists(p):
            continue
        with open(p, encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                m = r.get("mid")
                if m:
                    s.add(str(m))
    return s


def iter_posts(scan, seed=20261120):
    """从 texts.txt 抽 scan 条（先按长度过滤再打乱，避免只看到短帖）。"""
    path = "data/spammersd/texts.txt"
    rows = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            parts = line.rstrip("\n").split("\t", 2)
            if len(parts) < 3:
                continue
            mid, ts, text = parts[0], parts[1], parts[2]
            if not (MIN_CHARS <= len(text) <= MAX_CHARS):
                continue
            rows.append({"mid": mid, "ts": ts, "text": text})
            if len(rows) >= scan * 6:
                break
    random.Random(seed).shuffle(rows)
    return rows[:scan]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scan", type=int, default=20000)
    ap.add_argument("--want", type=int, default=5000)
    ap.add_argument("--seed", type=int, default=20261120)
    args = ap.parse_args()

    seen = done_ids()
    print(f"已标过 {len(seen)} 个 mid")

    rows = iter_posts(args.scan, args.seed)
    print(f"候选池 {len(rows)} 条")

    picked = []
    stat = {"有态度词": 0, "模型0实体": 0, "模型1实体": 0}
    for r in rows:
        if len(picked) >= args.want:
            break
        if r["mid"] in seen:
            continue
        t = r["text"]
        if not ATT_WORDS.search(t):
            continue
        stat["有态度词"] += 1
        ents = A.extract(t)
        n = len(ents)
        # 只留「模型抽不到 / 只抽到一个」的 —— 抽到两三个的说明它能处理
        if n >= 2:
            continue
        stat["模型0实体" if n == 0 else "模型1实体"] += 1
        picked.append({"mid": r["mid"], "text": t, "src": "hard",
                       "n_pred": n,
                       "pred": [(a.entity, a.polarity) for a in ents]})

    print("筛选统计", stat)
    print(f"挑出 {len(picked)} 条 (模型0实体 {sum(1 for x in picked if x['n_pred']==0)})")

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        for r in picked:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("→", OUT)


if __name__ == "__main__":
    main()
