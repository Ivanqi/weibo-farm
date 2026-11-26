"""`src/statsx.py` 的统计口径测试（Wilson / 设计效应 / 两比例检验）。

这些数字会印在证据卡上，算错比不写更糟：卡上写着「82%（95%CI 48~97%）」，
读者就会按区间做判断。所以这里钉三件事：
1. 端点（0/n、n/n）不发散，区间不越界；
2. 设计效应只在簇内相关时 >1，且不超过「每簇全同」的理论上界；
3. 两比例检验在样本不足时返回 None，不返回假的 p。
"""
from src import statsx as SX


def test_wilson_endpoints():
    z = SX.wilson(0, 10)
    assert z["p"] == 0.0 and z["lo"] == 0.0 and 0.2 < z["hi"] < 0.35
    o = SX.wilson(10, 10)
    assert o["p"] == 1.0 and o["hi"] == 1.0 and 0.65 < o["lo"] < 0.8
    assert SX.wilson(0, 0)["p"] is None


def test_wilson_brackets_point():
    d = SX.wilson(41, 50)
    assert d["lo"] < d["p"] < d["hi"]
    assert abs(d["p"] - 0.82) < 1e-9


def test_deff_independent_is_one():
    # 每页命中率几乎一样 → 没有簇内相关 → deff 应≈1
    gs = [(2, 10), (2, 10), (2, 10), (2, 10)]
    assert abs(SX.deff(gs) - 1.0) < 0.05


def test_deff_clustered_is_bigger():
    # 每页要么全中要么全不中 → 强簇内相关 → deff 接近每簇样本数
    gs = [(10, 10), (0, 10), (10, 10), (0, 10)]
    d = SX.deff(gs)
    assert d > 5
    assert d <= 10.0


def test_deff_needs_three_clusters():
    assert SX.deff([(1, 10), (9, 10)]) == 1.0


def test_ci_shrinks_n_under_deff():
    plain = SX.ci(41, 50, 1.0)
    folded = SX.ci(41, 50, 4.0)
    assert folded["neff"] < plain["neff"]
    assert (folded["hi"] - folded["lo"]) > (plain["hi"] - plain["lo"])


def test_two_prop_detects_difference():
    # 82/100 vs 56/100，差值 26 个百分点，应该显著
    r = SX.two_prop(82, 100, 56, 100)
    assert r is not None and r["d"] > 0.2 and r["p"] < 0.01
    # 同样比例、样本极小 → 不显著
    r2 = SX.two_prop(8, 10, 6, 10)
    assert r2 is not None and r2["p"] > 0.05
    assert SX.two_prop(1, 0, 1, 10) is None
