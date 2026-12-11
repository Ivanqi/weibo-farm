"""数据面探针（`scripts/sched.py::probe_data`）的两个分支。

为什么要有这个测试：探针本身是「检查器」，检查器算错时最安静 —— 它会一直说 ok。
2026-12-11 的事故正是这样：hot 静默 11.5 小时，心跳新鲜、sched 全程 ok。

判据靠数据里真实存在的行（`hot_posts`），所以这里只验「阈值把同一个集合判成
ok / silent 两种」，不构造假集合（假集合会掩盖字段类型问题：这个库的时间字段
既有 epoch 浮点，也有 naive UTC datetime）。
"""
import time

from scripts import sched as S


def test_huge_window_is_ok():
    """窗口放到 30 天 → 一定 ok（除非库空了）。"""
    old = dict(S.DATA_PROBES["hot"])
    try:
        S.DATA_PROBES["hot"] = dict(old, max_age=30 * 86400)
        st, why = S.probe_data("hot", time.time())
        assert st == "ok", (st, why)
        # 说明里必须带出「最新一条多久前」，否则读者无法判断这是数据还是心跳
        assert "热搜帖" in why, why
    finally:
        S.DATA_PROBES["hot"] = old


def test_one_second_window_is_silent():
    """窗口压到 1 秒 → 除非刚好有行写入，必判 silent。"""
    old = dict(S.DATA_PROBES["hot"])
    try:
        now = time.time()
        S.DATA_PROBES["hot"] = dict(old, max_age=1)
        st, why = S.probe_data("hot", now + 120)   # 把「现在」往后拨 2 分钟，避开边界
        assert st == "silent", (st, why)
        assert "没有新行" in why, why
    finally:
        S.DATA_PROBES["hot"] = old


def test_no_probe_means_ok():
    """没配探针的插件一律 ok —— 缺失不等于故障（R7）。"""
    st, why = S.probe_data("patrol", time.time())
    assert (st, why) == ("ok", "")
