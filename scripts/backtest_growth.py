"""「还会不会烧」三档判定的回溯验证（方案 A）。

只用**前 3 小时**的数据判档，再看**第 4~6 小时**的实际走向，输出混淆矩阵。
这是唯一能证明「三档判定有没有用」的方式：判错代价要能被数出来，而不是靠肉眼。

用法：
    python -m scripts.backtest_growth --days 3 --min-posts 8
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt

from src import times as T
from src.mongo_store import MongoStore, default_db, default_uri

TIERS = ("在涨", "见顶", "已衰减")


def _hour_of(ts: float, t0: float) -> int:
    return int((ts - t0) // 3600)


def predict(h: list[int]) -> str:
    """前 3 小时每小时帖数 → 判档（只用这三个数，不偷看未来）。"""
    h1, h2, h3 = h[0], h[1], h[2]
    if h3 >= h2 and h3 >= h1 * 0.8 and h1 > 0:
        return "在涨"
    if h3 < max(1.0, h1 * 0.5):
        return "已衰减"
    return "见顶"


def actual(h: list[int]) -> str:
    """第 4~6 小时帖数 / 前 3 小时帖数 → 真实档位。"""
    first = sum(h[:3]) or 1
    after = sum(h[3:6])
    r = after / first
    if r >= 0.5:
        return "在涨"
    if r >= 0.2:
        return "见顶"
    return "已衰减"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=3)
    ap.add_argument("--min-posts", type=int, default=8)
    a = ap.parse_args()

    st = MongoStore(default_uri(), default_db())
    hp = st.client["monitor"]["hot_posts"]
    cut = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=a.days)).timestamp()

    # 每个词按「当天第一次出现」切成一场，避免跨天混算
    buckets: dict[tuple[str, str], list[float]] = collections.defaultdict(list)
    n_rows = 0
    for r in hp.find({"ts": {"$gte": cut}}, {"word": 1, "when": 1, "when_ts": 1, "ts": 1}):
        w = (r.get("word") or "").strip()
        ts = T.pub_ts(r)
        if not w or not ts:
            continue
        n_rows += 1
        day = dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%m%d")
        buckets[(w, day)].append(ts)

    cm: dict[str, collections.Counter] = {p: collections.Counter() for p in TIERS}
    n = 0
    rows = []
    for (w, day), tss in buckets.items():
        if len(tss) < a.min_posts:
            continue
        tss.sort()
        t0 = tss[0]
        if tss[-1] < t0 + 6 * 3600:      # 观察窗不满 6 小时，不算
            continue
        h = [0] * 6
        for ts in tss:
            k = _hour_of(ts, t0)
            if 0 <= k < 6:
                h[k] += 1
        p, t = predict(h), actual(h)
        cm.setdefault(p, collections.Counter())[t] += 1
        n += 1
        rows.append((w, day, h, p, t))

    print("回溯：%d 个「词条×天」（≥%d 帖、观察满 6 小时）· 逐条数据 %d 行\n"
          % (n, a.min_posts, n_rows))
    if not n:
        return 0
    print("%-8s %6s %6s %6s | %s" % ("判档\实际", *TIERS, "命中"))
    for p in TIERS:
        c = cm.get(p) or collections.Counter()
        tot = sum(c.values())
        acc = (c.get(p, 0) / tot) if tot else 0
        print("%-8s %6d %6d %6d | %5.1f%%（n=%d）"
              % (p, c.get("在涨", 0), c.get("见顶", 0), c.get("已衰减", 0), acc * 100, tot))
    hit = sum((cm.get(p) or {}).get(p, 0) for p in TIERS)
    base = max(sum((cm.get(p) or {}).get(t, 0) for p in TIERS) for t in TIERS) / n
    print("\n总体准确率 %.1f%% · 基线（永远猜多数档）%.1f%%" % (hit / n * 100, base * 100))
    print("\n判错的例子（前 6 条）：")
    for w, day, h, p, t in rows:
        if p != t:
            print("  %-20s %s  前3h=%s  判 %s → 实际 %s（4~6h=%d）"
                  % (w[:20], day, h[:3], p, t, sum(h[3:6])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
