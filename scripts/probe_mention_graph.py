"""`@` 网络：向心（粉丝/围攻）还是双向（对撕）。

共转图判「一起转发过什么」，是**同向**的；`@` 图判「谁在对谁说」，能看出方向：

    向心     一坨号全指向同一个人 —— 粉丝打投、集体围攻
    双向     A @ B 且 B @ A —— 两个人对撕，**不是同伙**
    星形     一个人 @ 一堆互不相干的人 —— 转发抽奖、@ 好友
    网状     N 个人互相 @ —— 真正的对撕场

用户给的那条链就属于「网状 + 向心混合」：`@时二迷` 一口气 @ 了 14 个号问「怎么看」
（星形），被 @ 的这 14 个号又彼此拉黑（双向关系在平台数据里是看不到的，
只能从「我拉黑了他」这种自述抽）。

用法：
    python -m scripts.probe_mention_graph --top 20
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.config import load  # noqa: E402
from src.graphdb import GraphDB  # noqa: E402

Q_OUT = """
MATCH (a:Account)-[r:MENTIONED]->(b:Account)
RETURN a.uid AS ua, b.uid AS ub, count(*) AS n
"""

Q_IN = """
MATCH (a:Account)-[r:MENTIONED]->(b:Account)
WHERE b.uid = $u
RETURN a.uid AS ua
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=20)
    ap.add_argument("--db", default="")
    ap.add_argument("--out", default="data/spammersd/mention_graph.json")
    args = ap.parse_args()

    cfg = load()
    db = GraphDB(cfg.path(args.db) if args.db else cfg.path("data/graph.kuzu"))
    try:
        print(f"MENTIONED 边 {db.q('MATCH ()-[r:MENTIONED]->() RETURN count(*)')[0][0]:,}")
        rows = db.q(Q_OUT)
        out_deg: Counter = Counter()
        in_deg: Counter = Counter()
        pair: Counter = Counter()
        for ua, ub, n in rows:
            ua, ub, n = str(ua), str(ub), int(n)
            out_deg[ua] += n
            in_deg[ub] += n
            pair[(ua, ub)] += n

        mutual = [(a, b, n) for (a, b), n in pair.items() if (b, a) in pair and a < b]
        mutual.sort(key=lambda x: -(x[2] + pair[(x[1], x[0])]))
        directed = len(pair)
        print(f"有向对 {directed:,} · 双向对 {len(mutual):,} "
              f"（{len(mutual)/max(directed,1)*100:.1f}%）")

        names = {}
        try:
            for u, nm in db.q("MATCH (a:Account) RETURN a.uid, a.name"):
                if nm:
                    names[str(u)] = nm
        except Exception:  # noqa: BLE001
            pass

        print(f"\n被 @ 最多（入度）{args.top} 个：")
        for u, n in in_deg.most_common(args.top):
            n_out = out_deg.get(u, 0)
            ratio = n_out / max(n, 1)
            kind = "向心" if ratio < 0.1 else ("双向" if ratio > 0.5 else "混合")
            print(f"  {u:>14} 入 {n:>6}  出 {n_out:>5}  [{kind:>4}]  {names.get(u,'?')}")

        print(f"\n@ 人最多（出度）{args.top} 个：")
        for u, n in out_deg.most_common(args.top):
            n_in = in_deg.get(u, 0)
            print(f"  {u:>14} 出 {n:>6}  入 {n_in:>5}  被@过他的号 {len(db.q(Q_IN, {'u': u})):>4}  "
                  f"{names.get(u,'?')}")

        print(f"\n互相 @ 最多的 {min(args.top, 12)} 对：")
        for a, b, n in mutual[:12]:
            m = pair[(b, a)]
            print(f"  {a:>14} ↔ {b:>14}  {n:>4} / {m:>4}  "
                  f"{names.get(a,'?')} ↔ {names.get(b,'?')}")

        # 每个号「@ 了多少不同的人」的分布
        shot = sorted((out_deg.get(u, 0) for u in set(out_deg) | set(in_deg)))
        if shot:
            import statistics as st
            print(f"\n每号出度：中位 {st.median(shot):.0f} · "
                  f"p90 {shot[int(len(shot)*0.9)]} · max {shot[-1]}")

        out = cfg.path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({
            "edges": sum(pair.values()),
            "pairs": directed,
            "mutual": len(mutual),
            "top_in": in_deg.most_common(50),
            "top_out": out_deg.most_common(50),
            "top_mutual": [{"a": a, "b": b, "n": n, "m": pair[(b, a)]} for a, b, n in mutual[:50]],
        }, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\n→ {out}")
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
