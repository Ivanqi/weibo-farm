"""共转对的「时间形状」：只在几天里一起出现，还是长期一起出现。

`shape_note` 现在看的是「共同帖来自几个作者」（作者 <= 10 = 同源搬运）。
这一层看时间：

  长期重合   两人的转发都散布在几十上百个日期，共同帖也散布
             （粉丝对：都在追同一个人，天天转）
  只在几天   两人的全部转发各自分散，但**共同帖集中在少数几天**
             （买量：只在活动期同时出手，平时互不相干）

判据不是「共同帖有多少」，是 **共同日期占各自活跃日期的比例**。
买量对的共同日期少、各自日期多 → 比例低；粉丝对两边都长期活跃 → 比例高。

用法：
    python -m scripts.probe_pair_time --min-shared 20 --top 24
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.config import load  # noqa: E402
from src.graphdb import GraphDB  # noqa: E402

Q_OUT = """
MATCH (a:Account)-[r:REPOSTED]->(p:Post)
WHERE a.uid = $u
RETURN p.mid AS mid, r.ts AS ts
"""

Q_PAIRS = """
MATCH (a:Account)-[:REPOSTED]->(p:Post)<-[:REPOSTED]-(b:Account)
WHERE a.uid < b.uid
WITH a.uid AS ua, b.uid AS ub, count(DISTINCT p.mid) AS shared
WHERE shared >= {n}
RETURN ua, ub, shared
ORDER BY shared DESC
LIMIT {k}
"""


def _day(ts) -> str:
    import datetime as _dt
    try:
        return _dt.datetime.fromtimestamp(int(ts)).strftime("%Y-%m-%d")
    except Exception:  # noqa: BLE001
        return ""


def outgoing(db: GraphDB, uid: str) -> dict[str, str]:
    """mid -> 日期。这是这个号「什么时候转过什么」。"""
    return {str(m): _day(t) for m, t in db.q(Q_OUT, {"u": str(uid)}) if t}


def time_shape(db: GraphDB, ua: str, ub: str) -> dict | None:
    a = outgoing(db, ua)
    b = outgoing(db, ub)
    if not a or not b:
        return None
    shared_mids = set(a) & set(b)
    if not shared_mids:
        return None
    a_days = {d for d in a.values() if d}
    b_days = {d for d in b.values() if d}
    sh_days = Counter(a[m] for m in shared_mids)
    sh_set = set(sh_days)
    base = min(len(a_days), len(b_days)) or 1
    top_day, top_n = sh_days.most_common(1)[0]
    return {
        "ua": ua,
        "ub": ub,
        "shared": len(shared_mids),
        "a_posts": len(a),
        "b_posts": len(b),
        "a_days": len(a_days),
        "b_days": len(b_days),
        "shared_days": len(sh_set),
        "day_ratio": round(len(sh_set) / base, 4),
        "top_day": top_day,
        "top_share": round(top_n / len(shared_mids), 3),
        "span_days": len(set(a_days) | set(b_days)),
    }


def report(items: list[dict]) -> None:
    if not items:
        print("没有满足条件的对")
        return
    print(f"{'A':>12} {'B':>12} {'共享':>6} {'A帖':>6} {'B帖':>6} {'A日':>5} {'B日':>5} "
          f"{'共日':>5} {'日比':>7} {'峰日占':>7} {'峰日'}")
    print("-" * 116)
    for d in items:
        print(f"{d['ua']:>12} {d['ub']:>12} {d['shared']:>6} {d['a_posts']:>6} "
              f"{d['b_posts']:>6} {d['a_days']:>5} {d['b_days']:>5} "
              f"{d['shared_days']:>5} {d['day_ratio']:>7.3f} {d['top_share']:>7.3f} "
              f"{d['top_day']}")

    def med(k):
        v = sorted(d[k] for d in items)
        return v[len(v) // 2]

    print()
    print(f"中位：共同日期 {med('shared_days')} · 日比 {med('day_ratio'):.3f} · "
          f"峰日占 {med('top_share'):.3f}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-shared", type=int, default=20)
    ap.add_argument("--top", type=int, default=24)
    ap.add_argument("--db", default="")
    ap.add_argument("--out", default="data/spammersd/pair_time.json")
    args = ap.parse_args()

    cfg = load()
    path = Path(args.db) if args.db else cfg.path("data/graph.kuzu")
    db = GraphDB(path)
    print(f"图库 {path}")
    try:
        st = db.stats()
        print(f"{st.accounts:,} 账号 / {st.posts:,} 帖 / {st.reposts:,} 边\n")
        pairs = db.q(Q_PAIRS.format(n=args.min_shared, k=args.top))
        items = []
        for ua, ub, _ in pairs:
            d = time_shape(db, str(ua), str(ub))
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
