"""事件族图聚类探查（零请求）。

为什么不用「主实体」当族键：一个事件 = 参与者集合 × 时间窗 × 动作，是**关系对象**；
而「主实体」是一个属性字符串，等于假设「一条词条只属于一个主体」、
「一个主体只对应一件事」。同一件事的标题天然换主角
（何猷君妈妈 / 霍启山 / 霍启山娜然 / 何超琼），任何单字段键都会把它切碎。

这里量另一种键：**词条—标签二部图的投影**。
一条帖带的多个 hashtag 是「这些词条在说同一件事」的直接观测
（一条帖不可能同时属于两件无关的事），所以两个词条共享的**具体标签**
就是它们之间的连边证据 —— 这正是文献计量里的「文献耦合」，不需要文本相似度。

用法：
    "$PY" -m scripts.probe_event_graph --days 2
    "$PY" -m scripts.probe_event_graph --days 2 --word 霍启山亲吻娜然
"""
from __future__ import annotations

import argparse
import math
import time
from collections import Counter, defaultdict

from src.mongo_store import MongoStore, as_db, default_db, default_uri
from src.times import ts_of

# 平台/账号自带标签：出现在任何词条的帖里都不算「同一件事」的证据
PLATFORM_TAGS = {
    "微博视频号迎新计划", "微博之夜", "微博演出", "微博电影", "微博音乐",
    "超话", "热点聚焦", "海外新鲜事", "微博新鲜事", "冬日生活打卡季",
    "微博热点", "微博vc计划", "今天也要好好吃饭",
}
HUB_WORDS = 40          # 一个标签出现在超过这么多**不同词条**的帖里 → 当噪声
MIN_SHARED = 2          # 至少共享这么多个具体标签才连边（1 个太容易被单帖碰巧连上）


def _ts(r):
    for k in ("when_ts", "ts"):
        v = r.get(k)
        if v:
            try:
                f = float(v)
            except (TypeError, ValueError):
                f = 0.0
            if f > 1e11:
                f /= 1000.0
            if f > 0:
                return f
    try:
        return ts_of(r.get("when"))
    except Exception:
        return 0.0


def load(db, days=2.0):
    """→ {word: {"n", "uids", "tags": Counter, "first", "last"}}"""
    cut = time.time() - days * 86400
    nodes: dict[str, dict] = {}
    cur = db["hot_posts"].find({"ts": {"$gte": cut - 86400}},
                               {"word": 1, "tags": 1, "uid": 1, "when_ts": 1,
                                "ts": 1, "when": 1})
    for r in cur:
        w = r.get("word")
        if not w:
            continue
        t = _ts(r)
        if t and t < cut:
            continue
        nd = nodes.setdefault(w, {"n": 0, "uids": set(), "tags": Counter(),
                                  "first": 1e18, "last": 0.0})
        nd["n"] += 1
        for tg in (r.get("tags") or []):
            tg = (tg or "").strip()
            if tg and tg != w and tg not in PLATFORM_TAGS:
                nd["tags"][tg] += 1
        if r.get("uid"):
            nd["uids"].add(str(r["uid"]))
        if t:
            nd["first"] = min(nd["first"], t)
            nd["last"] = max(nd["last"], t)
    return nodes


def tag_df(nodes):
    df = Counter()
    for nd in nodes.values():
        for tg in nd["tags"]:
            df[tg] += 1
    return df


def link(nodes, df, hub=HUB_WORDS, min_shared=MIN_SHARED):
    """→ edges[(a,b)] = (n_shared, [共同标签…])，a<b 去重"""
    inv = defaultdict(list)          # 标签 → 词条
    for w, nd in nodes.items():
        for tg in nd["tags"]:
            if df[tg] <= hub:
                inv[tg].append(w)
    shared = defaultdict(list)
    for tg, ws in inv.items():
        if len(ws) < 2:
            continue
        for i in range(len(ws)):
            for j in range(i + 1, len(ws)):
                a, b = ws[i], ws[j]
                if a > b:
                    a, b = b, a
                shared[(a, b)].append(tg)
    return {k: v for k, v in shared.items() if len(v) >= min_shared}


def components(nodes, ed):
    parent = {w: w for w in nodes}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for a, b in ed:
        union(a, b)
    groups = defaultdict(list)
    for w in nodes:
        groups[find(w)].append(w)
    return sorted(groups.values(), key=len, reverse=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=2.0)
    ap.add_argument("--hub", type=int, default=HUB_WORDS)
    ap.add_argument("--min-shared", type=int, default=MIN_SHARED)
    ap.add_argument("--word", default="")
    ap.add_argument("--groups", type=int, default=12)
    ap.add_argument("--idf", action="store_true", help="按标签稀有度加权排序")
    args = ap.parse_args()

    db = as_db(MongoStore(default_uri(), default_db()))
    nodes = load(db, days=args.days)
    df = tag_df(nodes)
    ed = link(nodes, df, hub=args.hub, min_shared=args.min_shared)
    groups = components(nodes, ed)
    print(f"窗口 {args.days:g} 天 · 词条 {len(nodes)} · 边 {len(ed)} · "
          f"组 {len(groups)} · 单条成组 {sum(1 for g in groups if len(g) == 1)} · "
          f"最大组 {len(groups[0]) if groups else 0}")

    def _key(n):
        return (len(n), nodes[n]["n"])

    if args.word:
        for g in groups:
            if args.word in g:
                print(f"\n包含「{args.word}」的组（{len(g)} 条）：")
                for w in sorted(g, key=_key, reverse=True):
                    evs = []
                    for (a, b), tgs in ed.items():
                        if w in (a, b):
                            other = b if a == w else a
                            evs.append((len(tgs), other, tgs))
                    evs.sort(reverse=True)
                    tail = " ".join(f"{o}({n})" for n, o, _ in evs[:3])
                    print(f"  {nodes[w]['n']:4d} 帖  {w}   ← {tail}")
                print("\n第一条词的共同标签：")
                for (a, b), tgs in sorted(ed.items(), key=lambda kv: -len(kv[1]))[:3]:
                    if args.word in (a, b):
                        print(f"  {a} ↔ {b}: {' · '.join(tgs[:6])}")
                return
        print(f"\n「{args.word}」不在图里（窗口内没有它的帖）")
        return

    print()
    shown = 0
    for g in groups:
        if len(g) < 2:
            continue
        print(f"【{len(g)} 条】" + " · ".join(
            w if len(w) <= 16 else w[:16] + "…" for w in
            sorted(g, key=_key, reverse=True)[:9]))
        shown += 1
        if shown >= args.groups:
            break


if __name__ == "__main__":
    main()
