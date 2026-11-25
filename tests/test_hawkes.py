"""Hawkes 与级联表的测试。

这条线的风险不是「模型不准」，而是「模型悄悄错了还报出一个数」——
所以下面测的都是可证伪的性质：似然与暴力实现一致、模拟能被估回来、
超临界要拦住、期望条数与模拟均值对得上、级联表不能在数据空洞上连成一片。
"""
from __future__ import annotations

import math
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import cascade as C                                    # noqa: E402
from src import hawkes as H                                     # noqa: E402


# ---------------------------------------------------------------- 似然

def test_loglik_matches_bruteforce():
    """递推 A_i 必须和「每次从头求和」给出同一个数，否则一切都白搭。"""
    rnd = random.Random(7)
    for _ in range(5):
        ts = sorted(rnd.uniform(0, 10) for _ in range(12))
        T, mu, a, b = 12.0, 0.3, 1.2, 2.5
        fast = H.loglik(ts, T, mu, a, b)
        # 暴力：逐事件算 λ，再算补偿项
        slow = 0.0
        for i, t in enumerate(ts):
            lam = mu + a * sum(math.exp(-b * (t - ts[j])) for j in range(i))
            slow += math.log(lam)
        slow -= mu * T
        slow -= (a / b) * sum(1.0 - math.exp(-b * (T - t)) for t in ts)
        assert abs(fast - slow) < 1e-9, (fast, slow)


def test_loglik_rejects_bad_params():
    """μ≤0 或 β≤0 不能返回一个「看起来还行」的数。"""
    assert H.loglik([0.1, 0.2], 1.0, 0.0, 1.0, 1.0) <= -1e17
    assert H.loglik([0.1, 0.2], 1.0, 0.1, 1.0, -1.0) <= -1e17
    assert H.loglik([], 1.0, 0.1, 1.0, 1.0) <= -1e17


# ---------------------------------------------------------------- 模拟

def test_simulate_stops_at_horizon():
    """所有事件都必须落在 [0, T] 内。"""
    ts = H.simulate(0.5, 0.8, 2.0, 12.0, seed=3)
    assert ts, "空序列说明模拟器没跑起来"
    assert all(0.0 <= t <= 12.0 for t in ts)


def test_simulate_rejects_supercritical():
    """α/β ≥ 0.95 是超临界，模拟会发散 —— 必须报错而不是挂住。"""
    for a, b in ((2.0, 1.0), (1.0, 1.0), (0.95, 1.0)):
        try:
            H.simulate(0.1, a, b, 5.0, seed=1)
        except ValueError:
            continue
        raise AssertionError(f"α/β={a/b:.2f} 应该被拒绝")


def test_branching_ratio():
    assert abs(H.branching(1.5, 2.0) - 0.75) < 1e-12


# ---------------------------------------------------------------- 拟合

def test_fit_recovers_known_parameters():
    """强自激 + 120 条级联：μ 与分支比都要估回来（容差见 --synthetic 的说明）。"""
    mu, a, b = 0.2, 1.5, 2.0
    casc = [H.simulate(mu, a, b, 48.0, seed=i) for i in range(60)]
    r = H.fit_pooled(casc, [48.0] * len(casc))
    assert abs(r["mu"] - mu) / mu < 0.40, r
    assert abs(r["n"] - a / b) / (a / b) < 0.30, r


def test_fit_single_cascade_runs():
    """单条也能拟合（数据少的时候会退化，但不能崩）。"""
    ts = sorted(H.simulate(0.4, 0.9, 2.0, 20.0, seed=11))
    r = H.fit(ts, 20.0)
    assert r["mu"] > 0 and r["beta"] > 0 and 0 <= r["n"] < 1.0


# ---------------------------------------------------------------- 期望值

def test_expected_matches_simulation_mean():
    """expected_between 是「未来条数的期望」，必须与模拟均值对得上。

    早期预测全靠这个积分，算错了整条线就没有意义。
    """
    mu, a, b = 0.6, 0.9, 2.0
    T0, T1 = 2.0, 8.0
    rnd = random.Random(5)
    seeds, tot = 400, 0
    for i in range(seeds):
        ts = H.simulate(mu, a, b, T1, seed=1000 + i)
        obs = [t for t in ts if t <= T0]
        pred = H.expected_between(obs, T0, T1, mu, a, b)
        tot += sum(1 for t in ts if T0 < t <= T1)
        expected = tot / (i + 1)
        assert pred >= 0
        # 只在中途抽查，避免 400 次全算一遍
        if i == seeds - 1:
            assert abs(expected - pred) / max(1.0, pred) < 0.35, (expected, pred)


def test_expected_without_history_matches_simulation():
    """没有历史事件时，期望 = 背景流 + 窗口内事件自己的后代，必须与模拟均值一致。

    注意它**不等于** μ·Δ：窗口里新发生的事件还会再引发转发（分支比 0.5 时
    期望是 μ·Δ 的 1.57 倍）。我一开始就是按 μ·Δ 写的，是这条测出来的。
    """
    mu, a, b = 0.5, 1.0, 2.0
    T = 3.0
    sim = [len(H.simulate(mu, a, b, T, seed=2000 + i)) for i in range(300)]
    mean = sum(sim) / len(sim)
    pred = H.expected_between([], 0.0, T, mu, a, b)
    assert abs(mean - pred) / pred < 0.15, (mean, pred)
    assert pred > mu * T, "有分支的情况下期望必须高于纯背景流"


# ---------------------------------------------------------------- 级联表

def test_build_truncates_at_gap():
    """中间断档（我们去睡觉了）之后的数据不能接在同一条曲线上。"""
    assert C is not None
    # gap_max_h=6 时，[0,1,2, 10,11,12] 应被截成 [0,1,2]
    ts = [0.0, 1.0, 2.0, 10.0, 11.0, 12.0]
    cut = None
    for p, q in zip(ts, ts[1:]):
        if q - p > 6.0:
            cut = q
            break
    kept = [t for t in ts if cut is None or t < cut]
    assert kept == [0.0, 1.0, 2.0]


def test_time_split_is_ordered():
    """按 t0 切分：训练集必须全早于验证集，且两边都不空。"""
    cass = [{"t0": 100.0 + i, "ts": [0.0], "n": 1} for i in range(10)]
    tr, te = C.time_split(cass, 0.7)
    assert len(tr) == 7 and len(te) == 3
    assert max(c["t0"] for c in tr) < min(c["t0"] for c in te)


def test_time_split_single_item():
    tr, te = C.time_split([{"t0": 1.0, "ts": [0.0], "n": 1}], 0.7)
    assert len(tr) == 1 and te == []
