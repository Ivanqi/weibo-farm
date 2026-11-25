"""级联拟合与早期预测评估：Hawkes vs 基线。

三种跑法：

    # ① 合成数据自检：参数能不能估回来（实现对不对的唯一证据）
    python -m scripts.cascade_fit --synthetic 120

    # ② 真实数据拟合（数据攒够之后）
    python -m scripts.cascade_fit --real --days 14

    # ③ 早期预测评估：只看前 h_obs 小时，预测到 h_target，和线性外推比
    python -m scripts.cascade_fit --eval --h-obs 3 --h-target 24

评估为什么必须按时间切分：同一条帖的转发会同时落进训练和验证，随机切分等于
把答案抄进考卷（arXiv 2510.25348 里 CasFlow MSLE 4.65 / MLP 2.95 就是这个坑）。
"""
from __future__ import annotations

import argparse
import json
import math
import statistics as st
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src import cascade as CASC                          # noqa: E402
from src import hawkes as HK                            # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri  # noqa: E402


def _spearman(xs, ys) -> float:
    n = len(xs)
    if n < 3:
        return 0.0

    def rk(v):
        order = sorted(range(n), key=lambda i: v[i])
        r = [0.0] * n
        i = 0
        while i < n:                     # 处理并列
            j = i
            while j + 1 < n and v[order[j + 1]] == v[order[i]]:
                j += 1
            avg = (i + j) / 2
            for k in range(i, j + 1):
                r[order[k]] = avg
            i = j + 1
        return r

    rx, ry = rk(xs), rk(ys)
    mx, my = st.fmean(rx), st.fmean(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = math.sqrt(sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry))
    return num / den if den else 0.0


def cmd_synthetic(n: int) -> int:
    print(f"合成自检：每组 {n} 条级联，T=48h，看 MLE 能否估回真值\n")
    print(f"{'真值 (μ, α, β)':<22} {'n':>5}  {'估计 (μ, α, β)':<22} {'n':>5}  {'耗时':>6}")
    print("-" * 70)
    ok = 0
    for mu, a, b in ((0.2, 1.5, 2.0), (0.5, 0.6, 3.0), (0.1, 0.3, 1.5),
                     (0.05, 0.8, 4.0)):
        casc = [HK.simulate(mu, a, b, 48.0, seed=i) for i in range(n)]
        t0 = time.time()
        r = HK.fit_pooled(casc, [48.0] * len(casc))
        err_mu = abs(r["mu"] - mu) / mu
        err_n = abs(r["n"] - a / b) / (a / b)
        flag = "✓" if err_mu < 0.35 and err_n < 0.25 else "✗"
        ok += flag == "✓"
        print(f"({mu:.2f}, {a:.2f}, {b:.2f})".ljust(22)
              + f"{a/b:>5.2f}  "
              + f"({r['mu']:.2f}, {r['alpha']:.2f}, {r['beta']:.2f})".ljust(22)
              + f"{r['n']:>5.2f}  {time.time()-t0:>5.1f}s  {flag}")
    print(f"\n{ok}/4 组在容差内（μ 误差 <35%、分支比误差 <25%）")
    return 0 if ok >= 3 else 1


def cmd_real(days: float, min_points: int) -> int:
    db = MongoStore(default_uri(), default_db())
    cass = CASC.build(db, days=days, min_points=min_points)
    print(f"可拟合级联 {len(cass)} 条（近 {days:.0f} 天，每条 ≥{min_points} 个采样点）")
    if not cass:
        print("没有数据：先把 cascade_watch 跑起来攒几天")
        return 2
    ts = [c["ts"] for c in cass]
    horizons = [c["horizon"] for c in cass]
    r = HK.fit_pooled(ts, horizons)
    print(f"  μ = {r['mu']:.3f} 条/小时（背景流：自己刷到就转的人）")
    print(f"  α = {r['alpha']:.3f}      β = {r['beta']:.3f} 条/小时")
    print(f"  分支比 n = α/β = {r['n']:.2f}  —— 每 1 次转发平均再引发 {r['n']:.2f} 次")
    top = sorted(cass, key=lambda c: -c["n"])[:5]
    print("\n转发最多的 5 条：")
    for c in top:
        print(f"  {c['mid']} {c['topic']:<8} {c['n']:>3} 点 · 跨 {c['horizon']:.1f}h"
              f" · {c['text'][:28]}")
    return 0


def cmd_eval(days: float, min_points: int, h_obs: float, h_target: float,
             frac: float) -> int:
    db = MongoStore(default_uri(), default_db())
    cass = [c for c in CASC.build(db, days=days, min_points=min_points)
            if c["horizon"] >= h_obs + 1]
    print(f"可评估级联 {len(cass)} 条（观测窗口 ≥{h_obs+1:.0f}h，目标 {h_target:.0f}h）")
    if len(cass) < 30:
        print("样本太少（<30），连基线都评不稳；先攒数据")
        return 2

    train, test = CASC.time_split(cass, frac)
    print(f"按发布时间切分：训练 {len(train)} 条（更早）· 验证 {len(test)} 条（更晚）")

    # 训练：只用每条级联在 h_obs 之前的部分
    tr_ts = [[t for t in c["ts"] if t <= h_obs] for c in train]
    tr_keep = [i for i, v in enumerate(tr_ts) if len(v) >= 2]
    fit = HK.fit_pooled([tr_ts[i] for i in tr_keep], [h_obs] * len(tr_keep))
    print(f"拟合参数（只用前 {h_obs:.0f} 小时）：μ={fit['mu']:.3f} α={fit['alpha']:.3f} "
          f"β={fit['beta']:.3f} n={fit['n']:.2f}")

    rows = []
    for c in test:
        obs = [t for t in c["ts"] if t <= h_obs]
        if not obs:
            continue
        actual = sum(1 for t in c["ts"] if t <= h_target)
        if actual < 3:
            continue
        # ① Hawkes：已知条数 + 期望新增
        pred_h = len(obs) + HK.expected_between(obs, h_obs, h_target,
                                                fit["mu"], fit["alpha"], fit["beta"])
        # ② 线性外推：按平均速度推
        pred_l = len(obs) * (h_target / h_obs)
        # ③ 恒定速率：按最后一个小时的速率推
        last = [t for t in obs if t >= h_obs - 1]
        pred_c = len(obs) + len(last) * (h_target - h_obs)
        rows.append((actual, pred_h, pred_l, pred_c))

    if not rows:
        print("验证集里没有可用样本")
        return 2

    y = [r[0] for r in rows]
    print(f"\n验证 {len(rows)} 条 · 实际最终条数 中位 {st.median(y):.0f}")
    print(f"{'方法':<12} {'MAE(log1p)':>11} {'Spearman':>9} {'中位绝对误差':>12}")
    print("-" * 48)
    for name, idx in (("Hawkes", 1), ("线性外推", 2), ("末小时速率", 3)):
        p = [r[idx] for r in rows]
        mae = st.fmean([abs(math.log1p(a) - math.log1p(max(0.0, b)))
                        for a, b in zip(y, p)])
        med = st.median([abs(a - b) for a, b in zip(y, p)])
        print(f"{name:<12} {mae:>11.3f} {_spearman(y, p):>9.3f} {med:>12.1f}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Hawkes 级联拟合与早期预测评估")
    ap.add_argument("--synthetic", type=int, default=0, metavar="N",
                    help="合成数据自检，每组 N 条级联")
    ap.add_argument("--real", action="store_true", help="在真实数据上拟合")
    ap.add_argument("--eval", action="store_true", help="早期预测评估")
    ap.add_argument("--days", type=float, default=14)
    ap.add_argument("--min-points", type=int, default=5)
    ap.add_argument("--h-obs", type=float, default=3.0, help="只用前这么多小时观测")
    ap.add_argument("--h-target", type=float, default=24.0, help="预测到这么多小时")
    ap.add_argument("--frac", type=float, default=0.7, help="训练集占比（按时间）")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    if a.synthetic:
        return cmd_synthetic(a.synthetic)
    if a.real:
        return cmd_real(a.days, a.min_points)
    if a.eval:
        return cmd_eval(a.days, a.min_points, a.h_obs, a.h_target, a.frac)
    ap.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
