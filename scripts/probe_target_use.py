"""靶子抽取到底有什么用 —— 拿真实事件跑一遍。

## 为什么不能只看 F1

F1 81.6% 说的是「抽出来的实体对不对」。但靶子抽取在整条流水线里的位置是
**给下游提供「这条帖在骂谁」**。下游（`stance` 判对立、`dogwhistle` 判投放）
要的不是准确率，是「能不能把不同帖的靶子聚成有意义的几堆」。

所以测三件事：
    ① 同一个事件里，不同来源的靶子分布是否不同（区分度）
    ② 事件帖 vs 随机日常帖，靶子集中度差多少（信噪比）
    ③ 靶子能不能替代 `stance.enemy_of` 的壳词（那层只返回「你们这些」这种词）

## 数据

`data/events/*.json`：六份卫生巾塌房事件（538 条转发正文 + 271 条评论），
来源不同（央广网 190 转 / 质疑方 257 转 / 法治周末 56 转 / 红星新闻 90 转 /
思想先行 59 转 / 长度偷工减料 42 转）。
"""
from __future__ import annotations

import glob
import json
import os
import random
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import target_infer as T

BARE = {"转发微博", "", "轉發微博", "Repost", "转发", "轉發"}


def texts_of(path: str) -> list[str]:
    d = json.load(open(path, encoding="utf-8"))
    out = []
    if (d.get("text") or "").strip():
        out.append(d["text"])
    for r in d.get("reposts_list") or []:
        x = (r.get("x") or r.get("text") or "").strip()
        if x and x not in BARE:
            out.append(x)
    for c in d.get("comments_list") or []:
        x = (c.get("text") or "").strip()
        if x:
            out.append(x)
    return out


def main():
    files = sorted(glob.glob("data/events/*.json"))
    print(f"事件 {len(files)} 份\n")
    grand: Counter = Counter()
    for p in files:
        d = json.load(open(p, encoding="utf-8"))
        label = d.get("label", os.path.basename(p))
        ts = texts_of(p)
        ents: Counter = Counter()
        n_hit = 0
        for t in ts:
            got = [x["entity"] for x in T.predict(t, "bio")]
            if got:
                n_hit += 1
            for e in got:
                ents[e] += 1
        grand.update(ents)
        n = len(ts)
        print(f"[{label}]  {n} 条 · 有靶子 {n_hit} ({n_hit/max(n,1):.0%})")
        if ents:
            print(f"    {ents.most_common(6)}")
        else:
            print("    （无）")
        print()

    print("六份合计 top15：", grand.most_common(15))

    # 对照：随机日常帖
    rnd = random.Random(20261111)
    daily: list[str] = []
    with open("data/spammersd/texts.txt", encoding="utf-8") as f:
        for line in f:
            parts = line.rstrip("\n").split("\t", 2)
            if len(parts) == 3 and len(parts[2]) > 20:
                daily.append(parts[2])
            if len(daily) > 40000:
                break
    sample = rnd.sample(daily, 300)
    dents: Counter = Counter()
    dhit = 0
    for t in sample:
        got = [x["entity"] for x in T.predict(t, "bio")]
        if got:
            dhit += 1
        for e in got:
            dents[e] += 1
    print(f"\n随机日常 300 条 · 有靶子 {dhit} ({dhit/300:.0%}) · 唯一靶子 {len(dents)} 个")
    print(f"    top8：{dents.most_common(8)}")
    print(f"\n事件侧靶子集中度（top3 占全部命中）：")
    for p in files:
        d = json.load(open(p, encoding="utf-8"))
        ts = texts_of(p)
        c: Counter = Counter()
        for t in ts:
            for e in [x["entity"] for x in T.predict(t, "bio")]:
                c[e] += 1
        tot = sum(c.values())
        if tot:
            top3 = sum(v for _, v in c.most_common(3))
            print(f"    {d.get('label','')[:22]:<24} top3 {top3}/{tot} = {top3/tot:.0%}")
    tot_d = sum(dents.values())
    if tot_d:
        top3 = sum(v for _, v in dents.most_common(3))
        print(f"    {'（随机日常对照）':<24} top3 {top3}/{tot_d} = {top3/tot_d:.0%}")


if __name__ == "__main__":
    main()
