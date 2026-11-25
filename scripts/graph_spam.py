"""水军图谱分析：社区 / 异常边 / 中心度。

## 为什么现在的 spam 判据抓不到东西

`src/det_spam.py` 只看两件事：**阵型**（多个号共推同一组话题）和**刷屏号**
（一个号反复发同一句）。实测 226 条议题级判定里 **阵型 0 次命中**、刷屏最多 3 条，
全部结论都是「无阵型 / 痕迹很弱」——它没有用账号之间的**连接关系**。

## 这个脚本做什么

把「谁转了同一个原帖」当成边，建账号图：

    节点 = 账号（uid）
    边   = 两个账号转发过同一个 seed（原帖 mid），权重 = 共同转发的原帖数
    重心 = 一个号转发过很多有大量转发的原帖（枢纽）

三个指标（对应你说的三种方法）：

    社区检测    label propagation 找高度互联的子图 → 一群人互相跟同一批帖
    中心度      加权度数 top N → 「母账号」候选
    异常边      账号的转发量偏离中位数太多 / 粉丝极少但转发极多

    python -m scripts.graph_spam                 # 全库
    python -m scripts.graph_spam --topic 全女      # 单议题
    python -m scripts.graph_spam --min-seed-uids 5  # 只算「至少 5 个号转过」的原帖
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.mongo_store import MongoStore, default_db, default_uri   # noqa: E402


def _load(topic: str = "") -> list[dict]:
    db = MongoStore(default_uri(), default_db())
    q = {"src": "repost", "seed": {"$nin": [None, ""]}}
    if topic:
        q["topic"] = topic
    return list(db.posts.find(q, {"_id": 0, "uid": 1, "name": 1, "seed": 1, "topic": 1,
                                  "when": 1, "text": 1, "followers": 1, "likes": 1}))


def _communities(graph: dict[str, dict[str, int]], rounds: int = 20) -> dict[str, str]:
    """标签传播：每个节点取邻居里出现最多的标签。简单、无依赖、结果可复现。"""
    label = {u: u for u in graph}
    for _ in range(rounds):
        changed = 0
        for u in sorted(graph):
            cnt: Counter = Counter()
            for v, w in graph[u].items():
                cnt[label[v]] += w
            if not cnt:
                continue
            best = cnt.most_common(1)[0][0]
            if best != label[u]:
                label[u] = best
                changed += 1
        if not changed:
            break
    # 归一化：用社区内最小 uid 当标签
    norm: dict[str, str] = {}
    for u, l in label.items():
        norm.setdefault(l, l)
    groups: dict[str, list[str]] = defaultdict(list)
    for u, l in label.items():
        groups[norm[l]].append(u)
    out = {}
    for root, members in groups.items():
        for u in members:
            out[u] = root
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--topic", default="")
    ap.add_argument("--source", choices=("repost", "hot"), default="repost",
                    help="repost=议题转发链的 seed 边 · hot=热搜词下的帖子（跨话题同号）")
    ap.add_argument("--min-seed-uids", type=int, default=5,
                    help="只算「至少 N 个账号转过」的原帖（转发少的是自然扩散，不是协同）")
    ap.add_argument("--top", type=int, default=8)
    a = ap.parse_args()

    if a.source == "hot":
        db = MongoStore(default_uri(), default_db())
        rows = list(db.db["hot_posts"].find({}, {"_id": 0, "uid": 1, "name": 1, "word": 1,
                                                 "followers": 1, "likes": 1}))
        if not rows:
            print("hot_posts 还没有数据（先跑 hot_watch --collect N）")
            return 1
        # 用「同一个号出现在多少个不同热搜词下」当协同信号：
        # 出现在 1 个词下 = 正常吃瓜；出现在 3+ 个不相关的词下 = 像脚本号
        by_uid = defaultdict(set)
        for r in rows:
            if r.get("uid"):
                by_uid[str(r["uid"])].add(r.get("word") or "")
        multi = sorted(((u, len(ws)) for u, ws in by_uid.items()), key=lambda x: -x[1])
        print("hot_posts 记录 %d 条 · 账号 %d 个" % (len(rows), len(by_uid)))
        print()
        print("跨热搜词出现最多的账号（≥2 个词才算可疑）")
        names = {str(r["uid"]): r.get("name") for r in rows}
        fans = {str(r["uid"]): r.get("followers") for r in rows}
        for u, n in multi[:a.top]:
            if n < 2:
                break
            print("   %-12s %-16s 出现 %d 个热搜词 · 粉丝 %s" % (
                u, (names.get(u) or "?")[:16], n, fans.get(u)))
        dup = sum(1 for _, n in multi if n >= 2)
        print()
        print("小结：%d/%d 个账号出现在 ≥2 个热搜词下（%0.f%%）"
              % (dup, len(by_uid), 100 * dup / max(1, len(by_uid))))
        return 0

    rows = _load(a.topic)
    if not rows:
        print("没有 repost 数据")
        return 1
    by_seed: dict[str, set[str]] = defaultdict(set)
    name_of: dict[str, str] = {}
    fans_of: dict[str, int] = {}
    topics_of: dict[str, set] = defaultdict(set)
    for r in rows:
        uid = str(r.get("uid") or "")
        if not uid:
            continue
        by_seed[str(r["seed"])].add(uid)
        if r.get("name"):
            name_of[uid] = r["name"]
        if r.get("followers") is not None:
            fans_of[uid] = int(r["followers"] or 0)
        if r.get("topic"):
            topics_of[uid].add(r["topic"])

    # 多号共同转发的原帖才算「协同信号」
    seeds = {s: us for s, us in by_seed.items() if len(us) >= a.min_seed_uids}
    print("repost 记录 %d 条 · 原帖 %d 个 · 其中 ≥%d 个号转过的 %d 个"
          % (len(rows), len(by_seed), a.min_seed_uids, len(seeds)))
    if not seeds:
        print("没有足够的协同信号（样本太小或被 min-seed-uids 过滤掉了）")
        return 0

    graph: dict[str, dict[str, int]] = defaultdict(dict)
    for s, us in seeds.items():
        us = sorted(us)
        for i, u in enumerate(us):
            for v in us[i + 1:]:
                graph[u][v] = graph[u].get(v, 0) + 1
                graph[v][u] = graph[v].get(u, 0) + 1
    nodes = set(graph) | {u for us in seeds.values() for u in us}
    print("账号（节点）%d 个 · 共转关系（边）%d 条"
          % (len(nodes), sum(len(v) for v in graph.values()) // 2))

    # ---- 中心度：加权度数
    deg = sorted(((u, sum(graph.get(u, {}).values())) for u in nodes),
                 key=lambda x: -x[1])[:a.top]
    print()
    print("① 中心度 top %d（共同转发最多 = 「母账号」候选）" % a.top)
    for u, d in deg:
        print("   %-12s %-16s 加权度%-4d 粉丝%-8s 议题%s" % (
            u, (name_of.get(u) or "?")[:16], d,
            fans_of.get(u, "-"), ",".join(sorted(topics_of.get(u, []))[:3]) or "-"))

    # ---- 社区
    label = _communities(graph)
    groups: dict[str, list[str]] = defaultdict(list)
    for u, l in label.items():
        groups[l].append(u)
    big = sorted(groups.items(), key=lambda kv: -len(kv[1]))[:a.top]
    print()
    print("② 社区（label propagation）前 %d 个" % len(big))
    for root, members in big:
        if len(members) < 3:
            continue
        ts = Counter()
        for s, us in seeds.items():
            if len(set(members) & us) >= max(2, len(us) // 2):
                ts[s] += 1
        fans = [fans_of.get(u) for u in members if fans_of.get(u) is not None]
        print("   社区 %-12s %3d 个号 · 覆盖原帖 %-3d 个 · 粉丝中位 %s" % (
            root[:12], len(members), len(ts),
            sorted(fans)[len(fans) // 2] if fans else "-"))
        for u in members[:4]:
            print("      %-12s %-14s 粉丝%s" % (u, (name_of.get(u) or "?")[:14],
                                              fans_of.get(u, "-")))

    # ---- 异常边：转发量/粉丝比离谱的号
    per_uid = Counter()
    for s, us in seeds.items():
        for u in us:
            per_uid[u] += 1
    vals = sorted(per_uid.values())
    med = vals[len(vals) // 2] if vals else 1
    print()
    print("③ 异常账号（转发协同帖数 ≥ 中位数 %d 的 3 倍，或粉丝 <100 却转发 ≥3 个）" % med)
    flagged = 0
    for u, n in per_uid.most_common(50):
        f = fans_of.get(u)
        if n >= max(3, med * 3) or (f is not None and f < 100 and n >= 3):
            flagged += 1
            print("   %-12s %-16s 协同转发%-3d 粉丝%-6s 议题%s" % (
                u, (name_of.get(u) or "?")[:16], n, f if f is not None else "-",
                ",".join(sorted(topics_of.get(u, []))[:3]) or "-"))
            if flagged >= a.top:
                break
    if not flagged:
        print("   （没有明显异常号）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
