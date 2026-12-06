"""解释族累积池的纯函数测试（不连 mongo）。

背景：buzz 卡每次只抓 1 页（17~22 帖），而解释族要「出现 ≥2 次」才列 → 单卡几乎
永远抽不出族。池把每次算出的族累加进库，第二张卡就能看到「累计」。这里只测
merge_pool 的合并语义（纯函数），不测 mongo 读写。
"""
from src import causal as CL


def test_merge_pool_adds_history():
    fams = [{"key": "电池老化", "n": 2, "n_comment": 0, "first": 100.0}]
    pool = {"电池老化": {"n": 5, "first": 50.0, "last": 200.0}}
    out = CL.merge_pool(fams, pool)
    assert out[0]["n_pool"] == 5, out
    # merge_pool 出口处会把 first/last/first_pool 统一成 datetime（见 _to_dt 的
    # R31 注释：池里 epoch 与 datetime 混存会让 $min 比较与排序出错），所以这里比
    # 「时间语义」而不是比原始 float——2026-12-06 之前它比的是 `== 50.0`，加了归一化
    # 之后就一直红着，属于测试没跟上契约。
    assert CL._ts_key(out[0]["first_pool"]) == CL._ts_key(50.0), out


def test_merge_pool_keeps_historical_only():
    fams = [{"key": "电池老化", "n": 1}]
    pool = {"充电桩没电": {"n": 3, "first": 10.0, "example": "桩没电"}}
    out = CL.merge_pool(fams, pool)
    keys = [f["key"] for f in out]
    assert "充电桩没电" in keys, out
    hist = [f for f in out if f["key"] == "充电桩没电"][0]
    assert hist["n"] == 0 and hist["from_pool"] is True and hist["n_pool"] == 3, hist


def test_merge_pool_sorts_by_total():
    fams = [{"key": "租金太高", "n": 1}]
    pool = {"租金太高": {"n": 1}, "物业不管": {"n": 9}}
    out = CL.merge_pool(fams, pool)
    assert out[0]["key"] == "物业不管", out


def test_merge_pool_empty_pool_is_noop():
    fams = [{"key": "a", "n": 3}]
    assert CL.merge_pool(fams, {}) == fams
