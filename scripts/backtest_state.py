"""状态判定的回溯复核（S2，2026-12-03）。

问题：`src/shapes.py::state()` 在**当时**判出的「加速/持平/停滞」，事后看对不对？

做法：把每条帖的序列切成「当时」和「之后」两段——
    · 只用 cut 时刻之前的点判状态（模拟当时的视角）；
    · 再看 cut 之后 1 小时 / 6 小时的转发增量（真实结果）。
判对的定义：状态=加速 而 6h 后转发 +≥20%；状态=停滞 而 6h 后 +<20%。

这是唯一能证明状态机值不值得上卡的方式：误判代价要能被数出来。

用法：
    python -m scripts.backtest_state --hours 6         # cut 放在 6 小时前
    python -m scripts.backtest_state --hours 6 --show 8
"""

from __future__ import annotations

import argparse
import collections
import datetime as dt

from src import shapes as SH
from src.mongo_store import MongoStore, default_db, default_uri

GROW = 0.20          # 「还在涨」的门槛：6 小时后再涨 20%
STATES = ("加速", "持平", "停滞")


def _at(pts: list[tuple[float, int]], t: float) -> int:
    v = 0
    for a, x in pts:
        if a <= t:
            v = x
        else:
            break
    return v


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=float, default=6.0, help="cut 放在多少小时前")
    ap.add_argument("--show", type=int, default=6, help="打印几条明细")
    a = ap.parse_args()

    st = MongoStore(default_uri(), default_db())
    ps = st.client["monitor"]["post_stats"]
    by: dict[str, list] = collections.defaultdict(list)
    for d in ps.find({}, {"meta": 1, "at": 1, "reposts": 1}).batch_size(2000):
        mid = str((d.get("meta") or {}).get("mid") or "")
        at = d.get("at")
        if not mid or not at:
            continue
        # `at` 是 **naive UTC**（实测 2026-12-03 14:30:38.8 无 tzinfo）。直接
        # .timestamp() 会按本地 +08:00 解释，整条序列前移 8 小时 → 未来段永远
        # 为空、回溯样本恒 0（R6：观测时间与发生时间分列、显式时区）。
        if hasattr(at, "timestamp"):
            ts = (at.replace(tzinfo=dt.timezone.utc) if at.tzinfo is None else at).timestamp()
        else:
            ts = float(at)
        by[mid].append((ts, int(d.get("reposts") or 0)))

    cut = dt.datetime.now(dt.timezone.utc).timestamp() - a.hours * 3600
    cm: dict[str, collections.Counter] = {s: collections.Counter() for s in STATES}
    rows, skipped = [], 0
    for mid, pts in by.items():
        pts.sort()
        hist = [(t, v) for t, v in pts if t <= cut]
        fut = [t for t, _ in pts if t > cut]
        if len(hist) < 3 or not fut or pts[-1][0] < cut + 3600:
            skipped += 1
            continue
        s = SH.state(hist, now=cut)
        if s["state"] == "样本不足":
            skipped += 1
            continue
        v0 = _at(pts, cut)
        v1 = _at(pts, cut + 3600)
        v6 = _at(pts, cut + 6 * 3600)
        grew = v0 > 0 and (v6 - v0) / v0 >= GROW
        truth = "还在涨" if grew else "已停"
        cm[s["state"]][truth] += 1
        rows.append((mid, s, v0, v1, v6, truth, pts[-1][0] >= cut + 6 * 3600))

    n = sum(sum(c.values()) for c in cm.values())
    print("状态回溯：cut=%s（%.0f 小时前）· 可判 %d 条 · 跳过 %d 条（点不够/未来观测不足）\n"
          % (dt.datetime.fromtimestamp(cut, dt.timezone.utc).strftime("%m-%d %H:%M"),
             a.hours, n, skipped))
    if not n:
        print("没有可判样本 —— 说明这批帖在 cut 之后基本没再被采到（观测窗断裂）")
        return 0
    print("%-6s %8s %8s | %s" % ("判状态", "还在涨", "已停", "说对的"))
    hit = 0
    for s in STATES:
        c = cm[s]
        tot = sum(c.values())
        good = c["还在涨"] if s == "加速" else (c["已停"] if s == "停滞" else 0)
        hit += good
        print("%-6s %8d %8d | %s（n=%d）"
              % (s, c["还在涨"], c["已停"],
                 ("%5.0f%%" % (100 * good / tot)) if (s != "持平" and tot) else "   —", tot))
    print("\n二分类视角（加速 vs 其余，判「还会涨」）：")
    tp = cm["加速"]["还在涨"]
    fp = cm["加速"]["已停"]
    fn = cm["停滞"]["还在涨"] + cm["持平"]["还在涨"]
    print("  P = %.0f%% · R = %.0f%% · 抓出的「还会涨」%d 条，其中 %d 条真的涨了"
          % (100 * tp / max(1, tp + fp), 100 * tp / max(1, tp + fn), tp + fp, tp))
    print("\n明细（前 %d 条）：" % a.show)
    for mid, s, v0, v1, v6, truth, full in rows[: a.show]:
        print("  %-16s 判%-4s 当时 %5d 转 · 1h %5d · 6h %5d → %s%s"
              % (mid, s["state"], v0, v1, v6, truth, "" if full else "（6h 未观测满）"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
