"""小样本统计：Wilson 区间、设计效应、两比例检验。**不依赖 scipy。**

## 为什么要有这个文件

卡片里的「低粉号 82%」这种数字，不写分母和不确定性就没法用来决策：

- 11 条边的 82% 与 800 条边的 82%，可信程度差一个量级；
- 而且转发链是**按页抽样**的，同一页里的边彼此相关（同一分钟、同一次刷屏），
  有效样本量比条数小 —— 这就是设计效应（design effect），不折它就等于虚报精度。

三个函数各管一件事：`wilson`（比例区间）、`deff`（按页算设计效应）、
`two_prop`（我们 vs 基线，回答「82% 到底算不算高」）。
"""
from __future__ import annotations

import math

Z95 = 1.959963984540054


def wilson(k: int, n: int, z: float = Z95) -> dict:
    """Wilson score 区间。小样本比「p ± 1.96√(p(1-p)/n)」稳，不会给出负下界。"""
    k = int(k or 0)
    n = int(n or 0)
    if n <= 0:
        return {"k": 0, "n": 0, "p": None, "lo": None, "hi": None}
    p = k / n
    d = 1.0 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(max(0.0, p * (1 - p) / n + z * z / (4.0 * n * n))) / d
    lo, hi = max(0.0, c - h), min(1.0, c + h)
    # 端点不要留 0.9999999999999999 这种数：卡上印出来像浮点误差（2026-11-26 测试抓到）
    if k <= 0:
        lo = 0.0
    if k >= n:
        hi = 1.0
    return {"k": k, "n": n, "p": p, "lo": lo, "hi": hi}


def _erfc(x: float) -> float:
    return math.erfc(x)


def deff(groups: list[tuple[int, int]]) -> float:
    """设计效应 = 1 + (m̄-1)·ICC。`groups` 是每簇（这里是「每页」）的 (命中数, 样本数)。

    簇少于 3 个时无从估计簇内相关，直接返回 1.0（保守地当独立样本，并在卡上写清）。
    ICC 用一阶矩近似（ANOVA 形式），夹到 [0, 1]，避免负相关导致 deff<1 的假精度。
    """
    gs = [(int(k), int(n)) for k, n in groups if int(n or 0) > 0]
    if len(gs) < 3:
        return 1.0
    N = sum(n for _, n in gs)
    G = len(gs)
    m = N / G
    p = sum(k for k, _ in gs) / N
    if m <= 1.01 or p <= 0.0 or p >= 1.0:
        return 1.0
    msb = sum(n * ((k / n) - p) ** 2 for k, n in gs) / (G - 1)
    # 簇内平方和是 Σ n_i·p_i·(1-p_i)，**不是** Σ(k_i - n_i·p)²：
    # 后者把「簇与总体均值的差」算成了簇内方差，全同簇会被判成无相关
    # （2026-11-26 测试抓到：全 0/全 10 的 4 页算出 deff=1.18，应为 10）。
    msw = sum(n * (k / n) * (1 - k / n) for k, n in gs) / max(1, N - G)
    den = msb + (m - 1) * msw
    if den <= 0:
        return 1.0
    rho = (msb - msw) / den
    rho = max(0.0, min(1.0, rho))
    return 1.0 + (m - 1) * rho


def ci(k: int, n: int, deff_val: float = 1.0, z: float = Z95) -> dict:
    """按设计效应折掉有效样本量后的区间。"""
    k = int(k or 0)
    n = int(n or 0)
    if n <= 0:
        return {"k": 0, "n": 0, "p": None, "lo": None, "hi": None,
                "neff": 0.0, "deff": float(deff_val or 1.0)}
    dv = max(1.0, float(deff_val or 1.0))
    neff = max(1.0, n / dv)
    p = k / n
    # 比例不变、样本量打折：把 k 按比例缩到有效样本里，否则 k>neff 会算出 p=3.4
    w = wilson(int(round(p * neff)), max(1, int(round(neff))), z)
    w.update({"k": k, "n": n, "neff": round(neff, 1), "deff": round(dv, 2)})
    return w


def two_prop(k1: int, n1: int, k2: int, n2: int) -> dict | None:
    """两比例 z 检验（我们 vs 基线）。返回 `{d, z, p}`，样本不足返回 None。"""
    if min(int(n1 or 0), int(n2 or 0)) <= 0:
        return None
    p1, p2 = k1 / n1, k2 / n2
    p = (k1 + k2) / (n1 + n2)
    se = math.sqrt(p * (1 - p) * (1.0 / n1 + 1.0 / n2))
    if se <= 0:
        return None
    z = (p1 - p2) / se
    return {"d": p1 - p2, "z": z, "p": _erfc(abs(z) / math.sqrt(2.0))}


def fmt_ci(d: dict, pct: bool = True) -> str:
    """`82%（95%CI 48~97%，n=11，deff 1.8 → 有效 6）`。"""
    if not d or d.get("p") is None:
        return "—"
    f = (lambda v: "%.0f%%" % (100 * v)) if pct else (lambda v: "%.2f" % v)
    s = "%s（95%%CI %s~%s，n=%d" % (f(d["p"]), f(d["lo"]), f(d["hi"]), d["n"])
    dv = d.get("deff")
    if dv and dv > 1.05:
        s += "，deff %.1f → 有效 %.0f" % (dv, d.get("neff") or d["n"] / dv)
    return s + "）"
