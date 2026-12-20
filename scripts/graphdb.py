"""图数据库 CLI：把 jsonl 版图灌进 Kùzu，然后按需查询。

    bash scripts/env.sh
    "$PY" -u scripts/graphdb.py build                # data/graph/*.jsonl → data/graph.kuzu
    "$PY" -u scripts/graphdb.py stats                # 图有多大
    "$PY" -u scripts/graphdb.py coact 1894260514     # 和这个号反复一起出现的账号
    "$PY" -u scripts/graphdb.py burst MID --since 1762300000
    "$PY" -u scripts/graphdb.py hot --hours 6        # 时间窗内转发最多的号
    "$PY" -u scripts/graphdb.py query "MATCH (a:Account) RETURN count(a)"
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from src.endpoints import E

from src.graphdb import GraphDB  # noqa: E402


def cmd_build(a) -> int:
    db = GraphDB(a.db)
    st = db.ingest_jsonl(a.src)
    print(db)
    db.close()
    return 0


def cmd_stats(a) -> int:
    db = GraphDB(a.db)
    st = db.stats()
    print(f"账号 {st.accounts:,}｜帖子 {st.posts:,}｜转发边 {st.reposts:,}"
          f"｜提及边 {st.mentions:,}｜库 {st.db_bytes/1e6:.0f} MB")
    if st.reposts:
        print("\n最近 20 个有转发记录的帖子：")
        r = db.conn.execute(
            "MATCH ()-[r:REPOSTED]->(p:Post) RETURN p.mid, count(r) AS n "
            "ORDER BY n DESC LIMIT 20")
        while r.has_next():
            v = r.get_next()
            print(f'  {v[0]}  {v[1]:>6} 次  {E.base.m}/detail/{v[0]}')
    db.close()
    return 0


def cmd_coact(a) -> int:
    db = GraphDB(a.db)
    rows = db.co_actors(a.uid, min_shared=a.min_shared, limit=a.limit)
    if not rows:
        print(f"{a.uid} 没有和任何账号共同转发过 >= {a.min_shared} 条帖子。")
        print("（样本太小时这是正常结果 —— 相关话题下的转发者往往是不重叠的人群）")
    else:
        print(f"和 {a.uid} 反复一起出现的账号（共享 >= {a.min_shared} 条帖子）：\n")
        print(f"{'uid':<12}{'昵称':<18}{'共享':>5}{'urank':>7}{'粉丝':>10}{'认证':>6}")
        print("-" * 62)
        for x in rows:
            tier = {-1: "普通", 0: "个人", 1: "政府", 2: "企业", 3: "媒体"}.get(
                x.verified_type, "?")
            print(f"{x.uid:<12}{x.name[:16]:<18}{x.shared:>5}{x.urank:>7}"
                  f"{x.followers:>10}{tier:>6}")
    db.close()
    return 0


def cmd_burst(a) -> int:
    db = GraphDB(a.db)
    since = int(a.since) if a.since else int(time.time()) - a.hours * 3600
    rows = db.burst(a.mid, since=since, bucket=a.bucket)
    if not rows:
        print(f"{a.mid} 在 {since} 之后没有转发记录。")
    else:
        total = sum(n for _, n in rows)
        peak = max(rows, key=lambda x: x[1])
        print(f"{a.mid}：{total} 次转发 / {len(rows)} 个 {a.bucket}s 桶")
        print(f"峰值 {peak[1]} 条 @ {time.strftime('%m-%d %H:%M:%S', time.localtime(peak[0]))}")
        print("\n曲线（每行一个桶，* 号按数量）：")
        for ts, n in rows:
            bar = "*" * min(n, 60)
            print(f"  {time.strftime('%H:%M:%S', time.localtime(ts))} {n:>4} {bar}")
    db.close()
    return 0


def cmd_hot(a) -> int:
    db = GraphDB(a.db)
    since = int(time.time()) - a.hours * 3600
    rows = db.hot_accounts(since=since, limit=a.limit)
    print(f"最近 {a.hours} 小时转发最多的 {len(rows)} 个账号：")
    for uid, n in rows:
        print(f"  {uid:<12} {n:>6} 次")
    db.close()
    return 0


def cmd_query(a) -> int:
    db = GraphDB(a.db)
    r = db.conn.execute(a.cypher)
    cols = r.get_column_names()
    print(" | ".join(cols))
    print("-" * 60)
    n = 0
    while r.has_next():
        print(" | ".join(str(x) for x in r.get_next()))
        n += 1
        if a.limit and n >= a.limit:
            break
    print(f"\n{n} 行")
    db.close()
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="图数据库（Kùzu）")
    ap.add_argument("--db", default="data/graph.kuzu")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("build", help="jsonl → kuzu")
    p.add_argument("--src", default="data/graph")
    p.set_defaults(fn=cmd_build)

    p = sub.add_parser("stats", help="图有多大")
    p.set_defaults(fn=cmd_stats)

    p = sub.add_parser("coact", help="和某账号反复一起出现的账号")
    p.add_argument("uid")
    p.add_argument("--min-shared", type=int, default=2)
    p.add_argument("--limit", type=int, default=30)
    p.set_defaults(fn=cmd_coact)

    p = sub.add_parser("burst", help="一条帖子的转发爆发曲线")
    p.add_argument("mid")
    p.add_argument("--since", type=int, default=0)
    p.add_argument("--hours", type=float, default=24)
    p.add_argument("--bucket", type=int, default=300)
    p.set_defaults(fn=cmd_burst)

    p = sub.add_parser("hot", help="时间窗内转发最多的账号")
    p.add_argument("--hours", type=float, default=6)
    p.add_argument("--limit", type=int, default=20)
    p.set_defaults(fn=cmd_hot)

    p = sub.add_parser("query", help="跑任意 Cypher")
    p.add_argument("cypher")
    p.add_argument("--limit", type=int, default=50)
    p.set_defaults(fn=cmd_query)

    a = ap.parse_args()
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
