"""指数核 Hawkes 过程：拟合「一条帖被转发的节奏」。

## 为什么是这个模型

热度曲线不是均匀的：一条帖冒出来之后，**每一次转发都会抬高下一个人转发的概率**
（自激）。指数核把这件事写成两条流之和：

    λ(t) = μ + Σ_{t_i < t} α · exp(−β (t − t_i))

    μ  背景流（每小时有多少人是自己刷到就转了）
    α  每一次转发额外带来多少「即时」转发
    β  这份额外影响的衰减速度（1/β 是影响的半衰期尺度）
    n = α/β  分支比 —— **每一次转发平均再引发多少次转发**

n 是关键量：n < 1 时级联会自然熄灭，n ≈ 1 时处于临界（能烧很久），
n > 1 时理论上指数增长。真实的微博转发大多 n 在 0.2~0.7。

## 数值细节

`loglik` 用递推算 A_i（Veen & Schoenberg 2008 的写法），避免 O(n²)：

    A_0 = 0
    A_i = exp(−β (t_i − t_{i−1})) · (1 + A_{i−1})
    λ(t_i) = μ + α · A_i

对数似然：

    LL = Σ log λ(t_i) − μT − (α/β) Σ (1 − exp(−β (T − t_i)))

`fit` 用自写的 Nelder-Mead（这台机器上没有 scipy），对 (log μ, log α, log β) 优化，
再做几次多起点以避开局部最优。

    python -c "from src.hawkes import *; print(fit(simulate(0.2,1.5,2.0,24)))"
"""
from __future__ import annotations

import math
import random
from typing import Iterable, Sequence

EPS = 1e-9


# ---------------------------------------------------------------- 基础
def _as_sorted(ts: Iterable[float]) -> list[float]:
    return sorted(float(t) for t in ts)


def loglik(ts: Sequence[float], T: float, mu: float, alpha: float,
           beta: float, pre_sorted: bool = False) -> float:
    """一条级联（观测到 T 为止）的对数似然。ts 为相对时间，单位小时。

    `pre_sorted=True` 时跳过排序 —— 批量拟合时每条级联只排序一次，
    否则每次似然评估都要重排（120 条 × 1600 次评估就是明显的浪费）。
    """
    if not ts or T <= 0 or mu <= 0 or alpha <= 0 or beta <= 0:
        return -1e18
    if not pre_sorted:
        ts = _as_sorted(ts)
    ll = 0.0
    A = 0.0
    prev = None
    for t in ts:
        if t < 0 or t > T:
            continue
        # A_0 必须是 0：第一个事件之前没有任何事件，λ(t_0) = μ。
        # 之前把 prev 初始成 0.0，等于凭空造了一个 t=0 的事件，
        # 第一条的强度被算成 μ + α·exp(−β t_0)（测试 test_loglik_matches_bruteforce 抓到）。
        if prev is not None:
            A = math.exp(-beta * (t - prev)) * (1.0 + A)
        prev = t
        lam = mu + alpha * A
        if lam <= 0:
            return -1e18
        ll += math.log(lam)
    # 补偿项：期望事件数
    comp = mu * T + (alpha / beta) * sum(
        1.0 - math.exp(-beta * (T - t)) for t in ts if 0 <= t <= T)
    return ll - comp


def intensity_at(ts: Sequence[float], t: float, mu: float, alpha: float,
                 beta: float) -> float:
    """t 时刻的瞬时强度。"""
    return mu + alpha * sum(math.exp(-beta * (t - x)) for x in ts if x < t)


def expected_between(ts: Sequence[float], t_from: float, t_to: float,
                     mu: float, alpha: float, beta: float) -> float:
    """[t_from, t_to] 区间内的**期望**新增条数。

    不能只对「已观测事件的后代」积分 —— 窗口里新发生的事件自己还会再生后代。
    把 m(t) = E[λ(t)] 写成更新方程，对指数核可以解出闭式：

        m'(t) = βμ + (α − β)·m(t),   m(t_from) = μ + Σ_{x ≤ t_from} α·exp(−β(t_from − x))

    于是（记 Δ = t_to − t_from，n = α/β）：

        α ≠ β:  ∫ m = μ/(1−n)·Δ + (m₀ − μ/(1−n))·(exp((α−β)Δ) − 1)/(α − β)
        α = β:  ∫ m = m₀·Δ + βμΔ²/2

    漏掉这一项会把预测系统性地压低（实测 μ=0.6/α=0.9/β=2.0 时给 3.7，
    而模拟均值是 6.8 —— `test_expected_matches_simulation_mean` 抓到的就是这个）。
    """
    if t_to <= t_from:
        return 0.0
    if beta <= 0 or mu <= 0:
        return 0.0
    n = alpha / beta
    if n >= 1.0:
        return float("inf")            # 超临界：期望无界，调用方必须自己拒绝
    dt = t_to - t_from
    m0 = mu + alpha * sum(math.exp(-beta * (t_from - x)) for x in ts if x <= t_from)
    base = mu / (1.0 - n)
    if abs(alpha - beta) < 1e-12:
        return m0 * dt + beta * mu * dt * dt / 2.0
    return base * dt + (m0 - base) * (math.exp((alpha - beta) * dt) - 1.0) / (alpha - beta)


def branching(alpha: float, beta: float) -> float:
    """分支比 α/β。<1 自然熄灭。"""
    return alpha / beta


# ---------------------------------------------------------------- 模拟
def simulate(mu: float, alpha: float, beta: float, T: float,
             seed: int | None = None) -> list[float]:
    """Ogata 稀释法模拟一条级联，返回事件时刻（升序，相对时间）。"""
    if alpha / beta >= 0.95:
        raise ValueError("分支比 α/β ≥ 0.95，超临界，模拟会发散")
    rng = random.Random(seed)
    out: list[float] = []
    t = 0.0
    max_events = 50000
    while len(out) < max_events:
        # 强度上界：μ + α·n_so_far（指数核下界够用，见 Ogata 1981）
        lam_bar = mu + alpha * len(out)
        if lam_bar <= 0:
            break
        t += rng.expovariate(lam_bar)
        if t > T:
            break
        lam = intensity_at(out, t, mu, alpha, beta)
        if rng.random() <= lam / lam_bar:
            out.append(t)
    return out


# ---------------------------------------------------------------- 优化
def _nelder_mead(f, x0: list[float], step: float = 0.6, iters: int = 400,
                 tol: float = 1e-7) -> tuple[list[float], float]:
    """无导数的 Nelder-Mead（这台机器没有 scipy）。"""
    n = len(x0)
    pts = [list(x0)]
    for i in range(n):
        p = list(x0)
        p[i] += step
        pts.append(p)
    vals = [f(p) for p in pts]
    for _ in range(iters):
        order = sorted(range(n + 1), key=lambda i: vals[i])
        pts = [pts[i] for i in order]
        vals = [vals[i] for i in order]
        if abs(vals[-1] - vals[0]) < tol:
            break
        cen = [sum(p[i] for p in pts[:-1]) / n for i in range(n)]
        worst = pts[-1]
        xr = [cen[i] + 1.0 * (cen[i] - worst[i]) for i in range(n)]
        fr = f(xr)
        if fr < vals[0]:
            xe = [cen[i] + 2.0 * (cen[i] - worst[i]) for i in range(n)]
            fe = f(xe)
            pts[-1], vals[-1] = (xe, fe) if fe < fr else (xr, fr)
        elif fr < vals[-2]:
            pts[-1], vals[-1] = xr, fr
        else:
            xc = [cen[i] + 0.5 * (worst[i] - cen[i]) for i in range(n)]
            fc = f(xc)
            if fc < vals[-1]:
                pts[-1], vals[-1] = xc, fc
            else:
                for i in range(1, n + 1):
                    pts[i] = [pts[0][j] + 0.5 * (pts[i][j] - pts[0][j])
                              for j in range(n)]
                    vals[i] = f(pts[i])
    best = min(range(n + 1), key=lambda i: vals[i])
    return pts[best], vals[best]


def fit(ts: Sequence[float], T: float, starts: int = 4,
        n_boot: int = 0) -> dict:
    """MLE 拟合 (μ, α, β)。返回 dict，含 branching 与 ll。"""
    ts = _as_sorted(ts)
    n = len(ts)
    if n < 3:
        return {"mu": 0.0, "alpha": 0.0, "beta": 1.0, "n": 0.0,
                "ll": -1e18, "ok": False, "reason": "样本太少"}

    # 初值按「平均事件率」给，多起点覆盖不同分支比
    rate = n / max(T, EPS)
    guesses = [(rate, a, b) for a, b in ((0.5, 2.0), (2.0, 2.0), (0.2, 1.0),
                                         (5.0, 5.0))][:max(1, starts)]
    best = None
    for g_mu, g_a, g_b in guesses:
        x0 = [math.log(g_mu), math.log(g_a), math.log(g_b)]
        f = lambda x: -loglik(ts, T, math.exp(x[0]), math.exp(x[1]),
                              math.exp(x[2]))           # noqa: E731
        x, val = _nelder_mead(f, x0)
        mu, a, b = (math.exp(x[0]), math.exp(x[1]), math.exp(x[2]))
        if b <= 0 or a / b >= 0.999:                     # 分支比必须 <1 才稳定
            continue
        if best is None or -val > best["ll"]:
            best = {"mu": mu, "alpha": a, "beta": b, "n": a / b,
                    "ll": -val, "ok": True, "reason": ""}
    if best is None:
        return {"mu": rate, "alpha": 0.0, "beta": 1.0, "n": 0.0,
                "ll": -1e18, "ok": False, "reason": "拟合退化（分支比 ≥1）"}
    return best


def fit_pooled(cascades: Sequence[Sequence[float]], horizons: Sequence[float],
               starts: int = 2, iters: int = 200) -> dict:
    """多条级联合起来拟合一组 μ/α/β（样本少时的唯一可行做法）。"""
    pairs = [(_as_sorted(c), float(h)) for c, h in zip(cascades, horizons)
             if h > 0 and len(c) >= 2]
    if not pairs:
        return {"mu": 0.0, "alpha": 0.0, "beta": 1.0, "n": 0.0,
                "ll": -1e18, "ok": False, "reason": "没有可用级联"}

    def neg(x: list[float]) -> float:
        mu, a, b = math.exp(x[0]), math.exp(x[1]), math.exp(x[2])
        if a / b >= 0.999:
            return 1e18
        return -sum(loglik(c, h, mu, a, b, pre_sorted=True) for c, h in pairs)

    rate = sum(len(c) for c, _ in pairs) / max(sum(h for _, h in pairs), EPS)
    best = None
    for g_a, g_b in ((0.5, 2.0), (2.0, 2.0), (0.2, 1.0), (5.0, 5.0))[:max(1, starts)]:
        x, val = _nelder_mead(neg, [math.log(rate), math.log(g_a), math.log(g_b)],
                              iters=iters)
        mu, a, b = math.exp(x[0]), math.exp(x[1]), math.exp(x[2])
        if best is None or -val > best["ll"]:
            best = {"mu": mu, "alpha": a, "beta": b, "n": a / b,
                    "ll": -val, "ok": True, "reason": "",
                    "n_cascades": len(pairs)}
    return best
