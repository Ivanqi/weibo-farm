"""心跳判活（L0）的判定逻辑测试。

只测纯函数 `judge()` 与配置一致性 —— 打数据库的部分由实跑验证。
重点是两条容易搞错的口径：
1. **心跳新鲜 ≠ 正常**：`items_out` 连续为 0 要判空转（这是本项目最贵的一类故障）；
2. **`items_out=None` ≠ 0**：没有产出概念的插件不参与零产出判定（规则 R7）。
"""
from src import heartbeat as HB


def _doc(**kw):
    base = {"at": 1000.0, "ok": True, "items_out": 5, "zero_streak": 0}
    base.update(kw)
    return base


def test_fresh_with_output_is_ok():
    st, why = HB.judge(_doc(), now=1030.0, stale_after=600)
    assert st == "ok", (st, why)


def test_stale_when_heartbeat_old():
    st, why = HB.judge(_doc(at=100.0), now=1000.0, stale_after=600)
    assert st == "stale"
    assert "分钟没心跳" in why


def test_zero_output_is_flagged_even_though_fresh():
    """心跳新鲜但连续 3 轮零产出 → 空转。这正是 NameError 空转两天的形态。"""
    st, why = HB.judge(_doc(zero_streak=3, items_out=0), now=1030.0, stale_after=600)
    assert st == "zero", (st, why)
    assert "零产出" in why


def test_zero_below_threshold_is_ok():
    st, _ = HB.judge(_doc(zero_streak=2, items_out=0), now=1030.0,
                     stale_after=600, zero_rounds=3)
    assert st == "ok"


def test_none_items_does_not_trigger_zero():
    """`items_out=None`（没有产出概念的插件）不能被当成 0 判空转。"""
    st, _ = HB.judge(_doc(items_out=None, zero_streak=0), now=1030.0, stale_after=600)
    assert st == "ok"


def test_failed_round_reports_error():
    st, why = HB.judge(_doc(ok=False, err="RuntimeError: 登录态失效"), now=1030.0,
                       stale_after=600)
    assert st == "err"
    assert "登录态失效" in why


def test_missing_doc_is_absent():
    st, _ = HB.judge({}, now=1030.0, stale_after=600)
    assert st == "absent"


def test_every_plugin_has_both_thresholds():
    """每个插件都要有 stale_after 与 zero_rounds，且 stale_after 不小于自己的周期量级。"""
    for name, cfg in __import__("scripts.sched", fromlist=["PLUGINS"]).PLUGINS.items():
        assert cfg["stale_after"] >= 300, name
        assert cfg["zero_rounds"] >= 2, name
        assert cfg["every"], name
