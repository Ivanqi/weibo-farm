"""列出「战役」：打谁 × 说什么 × 什么时候说。

账号是消耗品，战役才是资产 —— 这个命令按叙事把帖子重新组织，回答的不是
「这个号是不是水军」，而是「这轮打的是谁、讲的是哪个版本、换了几批号」。

    "$PY" -u -m scripts.campaigns                      # 全库近 14 天
    "$PY" -u -m scripts.campaigns --days 7 --top 12
    "$PY" -u -m scripts.campaigns --topic 彩礼 --min-posts 3
    "$PY" -u -m scripts.campaigns --campaign 12        # 看第 12 个战役的逐帖明细

读法：
  帖 / 号      —— 规模
  天           —— 出现在几天里（≥3 天 = 这叙事有生命力，不是一次偶发）
  重合         —— 相邻两次出现之间账号集合的 Jaccard。≈0 = 每次全新号（轮换制），
                  ≈1 = 同一批人在说（老号阵营）
  低粉 / 搬运  —— 低粉占比 / 已知搬运号占比
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import campaign as C  # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri  # noqa: E402
from src import vetting as V  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=14.0)
    ap.add_argument("--topic", default="", help="只看某个议题（默认全库）")
    ap.add_argument("--min-posts", type=int, default=4)
    ap.add_argument("--top", type=int, default=10, help="只显示前 N 个战役")
    ap.add_argument("--campaign", type=int, default=0, help="看第 N 个战役的明细（1 起）")
    ap.add_argument("--terms", default="", help="限定靶子词（逗号分隔），默认不限定")
    args = ap.parse_args()

    store = MongoStore(default_uri(), default_db())
    db = store.db
    since = time.time() - args.days * 86400
    q = {"fetched_at": {"$gte": since}}
    if args.topic:
        q["topic"] = args.topic
    rows = list(db.posts.find(q, {"_id": 0, "mid": 1, "uid": 1, "name": 1, "text": 1,
                                  "topic": 1, "followers": 1, "followers_src": 1,
                                  "fetched_at": 1, "when": 1}))
    print(f"近 {args.days:g} 天 {len(rows)} 帖"
          + (f"（议题 {args.topic}）" if args.topic else "")
          + f" · 已知搬运号名单 {len(V.known_bots())} 个")

    terms = [t.strip() for t in args.terms.split(",") if t.strip()]
    if not terms:
        try:
            from src.target_infer import targets_for
            topics = {r.get("topic") for r in rows if r.get("topic")}
            for t in topics:
                terms.extend(targets_for(t))
            terms = sorted(set(terms))
        except Exception as e:                             # noqa: BLE001
            print(f"（靶子词表加载失败 {type(e).__name__}，只按叙事聚）")

    t0 = time.time()
    camps = C.build(rows, terms=terms, min_posts=args.min_posts)
    print(f"聚成 {len(camps)} 个战役（{time.time() - t0:.1f}s）\n")

    if args.campaign:
        i = args.campaign - 1
        if not 0 <= i < len(camps):
            print("序号超出范围")
            return 2
        c = camps[i]
        print(f"#{args.campaign} 靶子 {c.target or '（无）'} · 帖 {c.n_posts} · 号 {c.n_uids}"
              f" · 天 {c.span_days}（{c.days[0]} ~ {c.days[-1]}）"
              f" · 账号重合 {c.uid_jaccard:.2f}")
        print(f"代表句：{c.sample[:120]}")
        print()
        for d in c.days:
            ps = [p for p in c.posts if C._day(float(p.get('fetched_at') or 0)) == d]
            names = sorted({str(p.get("name") or p.get("uid")) for p in ps})[:6]
            print(f"  {d}  {len(ps):3d} 帖  " + "、".join(names))
        return 0

    print("  靶子     叙事（最长那条前 30 字）                   规模         天数 重合 同文 低粉 搬运 官媒")
    for k, c in enumerate(camps[:args.top], 1):
        print(f"{k:2d} {c.line()}")
    if len(camps) > args.top:
        print(f"\n（还有 {len(camps) - args.top} 个，用 --top 或 --campaign N 看）")
    print("\n读法（按「战役特征」从强到弱）：")
    print("  同文高 + 低粉高 + 官媒≈0 + 重合≈0  → 换号重复同一套说法，投放形态")
    print("  同文高 + 官媒>0                    → 新闻扩散（同一篇通稿），不是投放")
    print("  同文低 + 天数多 + 重合≈0            → 同一件事被反复复述（自然传播或长尾搬运）")
    print("  重合高                             → 同一批老号在说，不是轮换制")
    print("  天数=1                             → 一次性爆发，看不出「轮换」，要接着盯")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
