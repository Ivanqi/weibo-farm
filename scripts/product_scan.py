"""商品维度扫描：同一款商品是不是被同一批号在同一分钟群发。

用法：
    bash mongo.sh product              # 近 3 天，前 15 个商品
    bash mongo.sh product --days 7 --top 30 --show 3

为什么要有这个：券帖的**话题标签分布极散**（一个词搜回来几十个话题），
按话题聚合永远是「样本不足」；投放的真实单元是商品 —— 同一款商品的券
在同一分钟被一批号群发。这里就是按商品重排一次，看齐发与同模板。
"""

from __future__ import annotations

import argparse
import collections
import os
import time

from src import generator as GEN
from src import products as PD
from src.mongo_store import MongoStore, as_db, default_db, default_uri

os.environ.setdefault("WF_LANE", "other")

COLL = "hot_posts"
DOM = "电商带货"
MIN_LIKES_FOR_LINK = 0        # 券帖的赞普遍是 0，别用互动筛


def _load(db, days: float, layer: str = "投放") -> list:
    cut = time.time() - days * 86400
    q = {"dom": DOM, "ts": {"$gte": cut}}
    if layer:
        q["dom_layer"] = layer
    rows = list(db[COLL].find(q, {"_id": 0, "mid": 1, "uid": 1, "name": 1, "text": 1,
                                  "likes": 1, "comments": 1, "reposts": 1, "when": 1,
                                  "ts": 1, "word": 1, "dom_layer": 1}))
    # 同 mid 只留一条（同一帖可能被多个关键词搜到）
    seen, out = set(), []
    for r in rows:
        m = str(r.get("mid") or "")
        if not m or m in seen:
            continue
        seen.add(m)
        out.append(r)
    return out


def _media_share(rows: list) -> float:
    from src import account_kind as AK
    names = [r.get("name") or "" for r in rows]
    sh = AK.shares(names)
    return float(sh.get("media", 0.0) or 0.0)


def _skel_share(rows: list) -> float:
    """同骨架占比：最大骨架簇的帖数 / 全部帖数。"""
    if len(rows) < 2:
        return 0.0
    cl = GEN.cluster(rows, key_text="text")
    if not cl:
        return 0.0
    top = max(cl, key=lambda c: c["n"])
    return float(top["n"]) / float(len(rows))


def scan(db, days: float = 3.0, top: int = 15, min_posts: int = 2) -> list:
    posts = _load(db, days)
    groups = PD.group(posts, min_posts=min_posts)
    out = []
    for g in groups[:top]:
        ss = _skel_share(g["posts"])
        ms = _media_share(g["posts"])
        g.update({"skel_share": ss, "media_share": ms,
                  "verdict": PD.verdict_of(g, ss, ms)})
        out.append(g)
    return out


def _t(ts: float) -> str:
    return time.strftime("%m-%d %H:%M", time.localtime(ts)) if ts else "—"


def report(groups: list, show: int = 0) -> None:
    print(f"{'商品':<14}{'帖':>4}{'号':>4}{'齐发':>5}{'同骨架':>8}{'媒体':>6}  判定")
    for g in groups:
        print(f"{g['product']:<14}{g['n']:>4}{g['n_uids']:>4}{g['burst']:>5}"
              f"{g['skel_share'] * 100:>7.0f}%{g['media_share'] * 100:>5.0f}%  {g['verdict']}")
        if g["burst"] >= 3:
            print(f"    ↳ 齐发时刻 {_t(g['burst_ts'])} · {g['burst']} 个号同一分钟")
    if show:
        for g in groups[:show]:
            print(f"\n=== {g['product']} · {g['n']} 帖 / {g['n_uids']} 号 · {g['verdict']}")
            for r in sorted(g["posts"], key=lambda x: PD._ts(x))[:6]:
                print(f"  {_t(PD._ts(r))} {(r.get('name') or '')[:12]:<12} "
                      f"{(r.get('text') or '')[:56]}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=3.0)
    ap.add_argument("--top", type=int, default=15)
    ap.add_argument("--min-posts", type=int, default=2)
    ap.add_argument("--show", type=int, default=0, help="展开前 N 个商品的明细")
    ap.add_argument("--layer", default="投放", help="投放 / 互助 / ''（全部）")
    a = ap.parse_args(argv)
    db = as_db(MongoStore(default_uri(), default_db()))
    gs = scan(db, a.days, a.top, a.min_posts)
    print(f"电商带货券帖 · 近 {a.days:g} 天 · 按商品重排（{len(gs)} 组）\n")
    report(gs, a.show)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
