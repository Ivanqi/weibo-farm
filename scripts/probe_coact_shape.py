"""共同转发对的「形状」：作者数 / 话题数 / 时间簇数。

上一章量出 21,422 对共同转发的账号，但那只是「一起转发过」这个事实。
真水军和粉丝在网上长得一样，差别在**共同帖的内容分布**：

  粉丝对   共同帖集中在少数几个作者（明星 + 工作室 + 站子），
           话题单一，时间上跟着活动走（一次活动一批帖）。
  矩阵对   共同帖作者杂、话题杂，时间上散在多个互不相关的事件里。

这个脚本量三样东西，看能不能把两者分开：
  n_author   共同帖的不同作者数
  n_author_rate  = n_author / shared      （作者多样性）
  n_bucket   共同帖的主题桶数（粗聚类）
  n_cluster  时间簇数（相邻共同帖间隔 > CLUSTER_GAP 就算新簇）

用法：
    python -m scripts.probe_coact_shape --min-shared 20 --top 30
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.config import load  # noqa: E402
from src.graphdb import GraphDB  # noqa: E402

CLUSTER_GAP = 6 * 3600.0        # 相邻共同帖超过 6 小时算另一次事件

# 主题桶：粗到「娱乐 / 新闻 / 商业 / 灾害 / 科技 / 其它」，只用来数多样性
BUCKETS = {
    "娱乐": ("明星", "综艺", "剧", "电影", "演唱会", "舞台", "偶像", "粉丝", "超话",
             "出道", "新歌", "专辑", "番位", "路透", "海报", "预告", "开播", "追剧"),
    "新闻": ("通报", "警方", "法院", "事故", "遇难", "调查", "回应", "官方",
             "记者", "报道", "新闻", "发布", "通报", "纪委", "处分"),
    "商业": ("首店", "门店", "开业", "上新", "新品", "联名", "限量", "预售",
             "发售", "发布会", "官宣", "代言", "快闪", "旗舰店", "专柜", "种草"),
    "灾害": ("地震", "洪水", "台风", "暴雨", "起火", "坍塌", "坠", "救援",
             "失联", "伤亡", "预警", "应急"),
    "科技": ("手机", "芯片", "模型", "AI", "算力", "发布", "系统", "汽车",
             "电池", "卫星", "机器人"),
}

Q_PAIRS = """
MATCH (a:Account)-[:REPOSTED]->(p:Post)<-[:REPOSTED]-(b:Account)
WHERE a.uid < b.uid
WITH a.uid AS ua, b.uid AS ub, count(DISTINCT p.mid) AS shared
WHERE shared >= {n}
RETURN ua, ub, shared
ORDER BY shared DESC
LIMIT {k}
"""

Q_POSTS = """
MATCH (a:Account)-[:REPOSTED]->(p:Post)<-[:REPOSTED]-(b:Account)
WHERE a.uid = "{ua}" AND b.uid = "{ub}"
RETURN p.mid, p.author_uid, p.ts, p.text
"""

RE_TAG = re.compile(r"#([^#\n]{2,40})#")


def buckets_of(text: str) -> set[str]:
    t = text or ""
    out = set()
    for name, words in BUCKETS.items():
        if any(w in t for w in words):
            out.add(name)
    return out


def clusters_of(ts: list[float], gap: float = CLUSTER_GAP) -> int:
    """按时间间隔切簇：一条共同帖都没有返回 0。"""
    ss = sorted(x for x in ts if x)
    if not ss:
        return 0
    n = 1
    for a, b in zip(ss, ss[1:]):
        if b - a > gap:
            n += 1
    return n


def shape(db: GraphDB, ua: int, ub: int) -> dict | None:
    rows = db.q(Q_POSTS.format(ua=ua, ub=ub))
    if not rows:
        return None
    authors, tags, ts = set(), set(), []
    for r in rows:
        authors.add(r[1])
        for t in RE_TAG.findall(r[3] or ""):
            tags.add(t)
        if r[2]:
            ts.append(float(r[2]))
    shared = len(rows)
    bs = set()
    for r in rows:
        bs |= buckets_of(r[3] or "")
    return {
        "ua": ua,
        "ub": ub,
        "shared": shared,
        "n_author": len(authors),
        "n_author_rate": round(len(authors) / shared, 3),
        "n_tag": len(tags),
        "n_bucket": len(bs),
        "bucket": "".join(sorted(bs)) or "-",
        "n_cluster": clusters_of(ts),
        "cluster_rate": round(clusters_of(ts) / shared, 3),
        "top_author": Counter(r[1] for r in rows).most_common(3),
    }


def report(items: list[dict]) -> None:
    if not items:
        print("没有满足条件的对")
        return
    print(f"{'A':>12} {'B':>12} {'共享':>5} {'作者':>5} {'作者率':>7} "
          f"{'话题':>4} {'桶':>3} {'簇':>4} {'主作者'}")
    print("-" * 108)
    for d in items:
        ta = " ".join(f"{u}:{c}" for u, c in d["top_author"][:2])
        print(f"{d['ua']:>12} {d['ub']:>12} {d['shared']:>5} {d['n_author']:>5} "
              f"{d['n_author_rate']:>7.3f} {d['n_tag']:>4} {d['n_bucket']:>3} "
              f"{d['n_cluster']:>4} {ta[:34]}")

    def med(k):
        v = sorted(d[k] for d in items)
        return v[len(v) // 2]

    print()
    print(f"中位：作者 {med('n_author')} · 作者率 {med('n_author_rate'):.3f} · "
          f"话题 {med('n_tag')} · 桶 {med('n_bucket')} · 簇 {med('n_cluster')} · "
          f"簇率 {med('cluster_rate'):.3f}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-shared", type=int, default=20)
    ap.add_argument("--top", type=int, default=30)
    ap.add_argument("--db", default="")
    ap.add_argument("--out", default="data/spammersd/coact_shape.json")
    args = ap.parse_args()

    cfg = load()
    path = Path(args.db) if args.db else cfg.path("data/graph.kuzu")
    db = GraphDB(path)
    print(f"图库 {path}")
    try:
        st = db.stats()
        print(f"{st.accounts:,} 账号 / {st.posts:,} 帖 / {st.reposts:,} 边")
        pairs = db.q(Q_PAIRS.format(n=args.min_shared, k=args.top))
        print(f"共同转发 >= {args.min_shared} 的对，取前 {len(pairs)} 对\n")
        items = []
        for ua, ub, shared in pairs:
            d = shape(db, int(ua), int(ub))
            if d:
                items.append(d)
        report(items)
        out = cfg.path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\n→ {out}")
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
