"""按帖版注意力可预测性回溯（干净测量，`post_stats` 每 5 分钟一个点）。

问题：**给一条帖前 N 分钟的三计数曲线，能不能预测它之后 1h / 6h 的量？**
测量为什么用按帖而不是按词条：词条序列有「我们没搜的那个小时」的空洞（实测 86%
的样本至少缺一小时），算出来的增长率量的是轮播表，不是事件。

做法：对每条帖取观测起点 t0，用 [t0, t0+W] 的点拟合，预测 t0+T 时刻的转发数；
与真实值比。三档（在涨/见顶/已衰减）与连续值（MAE）两种口径都给。
"""
from __future__ import annotations

import argparse
import collections
import math

from src.mongo_store import MongoStore, default_db, default_uri

TIERS = ("在涨", "见顶", "已衰减")


def _at(pts: list[tuple[float, dict]], t0: float) -> int:
    """t0 时刻的转发数（取 ≤t0 的最后一个点，没有就 0）。"""
    last = 0
    for at, s in pts:
        if at <= t0:
            last = int(s.get("reposts") or 0)
        else:
            break
    return last


def _fit_linear(pts, t0, w, field="reposts"):
    """在观测窗内做最小二乘，返回 (斜率, 截距)，单位：次/秒。"""
    xs, ys = [], []
    for at, s in pts:
        if t0 <= at <= t0 + w:
            xs.append(at - t0)
            ys.append(float(s.get(field) or 0))
    if len(xs) < 2:
        return 0.0, (ys[0] if ys else 0.0)
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    den = sum((x - mx) ** 2 for x in xs)
    if den <= 0:
        return 0.0, my
    k = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den
    return k, my - k * mx


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-points", type=int, default=6, help="观测窗内最少点数")
    ap.add_argument("--window-h", type=float, default=1.0, help="观测窗长度（小时）")
    ap.add_argument("--target-h", type=float, default=6.0, help="预测目标时刻（距 t0 小时）")
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()

    st = MongoStore(default_uri(), default_db())
    ps = st.client["monitor"]["post_stats"]

    by: dict[str, list] = collections.defaultdict(list)
    for d in ps.find({}, {"meta": 1, "at": 1, "reposts": 1, "likes": 1, "comments": 1}).batch_size(2000):
        mid = (d.get("meta") or {}).get("mid") or d.get("mid")
        at = d.get("at")
        if not mid or not at:
            continue
        ts = at.timestamp() if hasattr(at, "timestamp") else float(at)
        by[mid].append((ts, d))

    W, T = a.window_h * 3600, a.target_h * 3600
    rows = []
    for mid, pts in by.items():
        pts.sort(key=lambda x: x[0])
        if len(pts) < a.min_points:
            continue
        t0 = pts[0][0]
        in_w = [p for p in pts if t0 <= p[0] <= t0 + W]
        if len(in_w) < a.min_points:
            continue
        if pts[-1][0] < t0 + T:            # 目标时刻还没观测到
            continue
        k, b = _fit_linear(pts, t0, W)
        pred = max(0.0, b + k * T)
        real = _at(pts, t0 + T)
        base_v = _at(pts, t0 + W)
        rows.append((mid, k, pred, real, len(pts), base_v))

    if not rows:
        print("没有满足条件的帖（观测窗内 < %d 点或目标时刻未观测）" % a.min_points)
        return 0
    if a.limit:
        rows = rows[: a.limit]

    def tier(x, base):
        """相对「观测窗末的存量」的倍数 → 档位。基准是同一个数，预测与真实可比。"""
        if base <= 0:
            return "在涨" if x > 0 else "已衰减"
        r = x / base
        return "在涨" if r >= 1.5 else ("已衰减" if r <= 1.1 else "见顶")

    cm = {p: collections.Counter() for p in TIERS}
    err_pred, err_naive = [], []
    for mid, k, pred, real, n, base_v in rows:
        p, t = tier(pred, base_v), tier(real, base_v)
        cm[p][t] += 1
        err_pred.append(abs(pred - real))
        # 基线：按「观测窗内最后一小时的平均增速」外推（比线性外推更朴素）
        err_naive.append(abs(base_v - real))

    n = len(rows)
    naive = sum(err_naive) / n
    print("按帖回溯：%d 条帖（观测窗 %.0fh / 目标 %.0fh / 窗内 ≥%d 点）\n"
          % (n, a.window_h, a.target_h, a.min_points))
    print("%-8s %6s %6s %6s" % ("判档\实际", *TIERS))
    for p in TIERS:
        c = cm[p]
        print("%-8s %6d %6d %6d  (n=%d)" % (p, c["在涨"], c["见顶"], c["已衰减"], sum(c.values())))
    mae = sum(err_pred) / n
    mre = sum(abs(p - r) / max(1.0, r) for _, _, p, r, _, _ in rows) / n
    print("\n连续值：MAE = %.1f 转 · 相对误差中位 = %.0f%%"
          % (mae, 100 * sorted(abs(p - r) / max(1.0, r) for _, _, p, r, _, _ in rows)[n // 2]))
    print("基线（直接用窗末存量当预测）：MAE = %.1f 转" % naive)
    print("Spearman（预测 vs 真实，秩相关）：%.3f" % _spearman([r[2] for r in rows], [r[3] for r in rows]))
    print("\n样本（前 8 条）：")
    for mid, k, pred, real, npts, base_v in rows[:8]:
        print("  %-18s 点%3d 窗末%6.0f 斜率%6.2f/分  预测%6.0f → 实际%6.0f"
              % (mid, npts, base_v, k * 60, pred, real))
    return 0


def _spearman(x: list[float], y: list[float]) -> float:
    def rank(v):
        order = sorted(range(len(v)), key=lambda i: v[i])
        r = [0.0] * len(v)
        for pos, i in enumerate(order):
            r[i] = float(pos)
        return r
    rx, ry = rank(x), rank(y)
    n = len(rx)
    mx, my = sum(rx) / n, sum(ry) / n
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = math.sqrt(sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry))
    return num / den if den else 0.0


if __name__ == "__main__":
    raise SystemExit(main())
