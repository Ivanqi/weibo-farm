"""时间语义与出卡游标的测试（2026-12-01 事故的护栏）。

事故：一个 4 天前的事件被重搜一次就重新成为「新鲜候选」出卡。根因两条：
  1. 候选按处理时间（我们抓到的时刻）计时，样本按搜索返回值给；
  2. 全仓十处各自解析 `when`，格式三种（epoch / 微博字符串 / datetime）。
这里钉住两件事：`pub_ts()` 认得所有格式且**绝不**用处理时间顶替；游标按发布时间推进。
"""

from __future__ import annotations

import datetime as dt
import time

from src import cardcursors as CC
from src import pubrate as PR
from src import times as T


def test_pub_ts_epoch_float():
    assert T.pub_ts({"when": 1796004339.0}) == 1796004339.0


def test_pub_ts_weibo_string():
    # 微博接口的样子；时间戳必须按 +0800 解释，不能偏移
    ts = T.pub_ts({"when": "Fri Nov 27 10:31:44 +0800 2026"})
    assert T.fmt(ts) == "11-27 10:31"


def test_pub_ts_datetime_and_iso():
    d = dt.datetime(2026, 11, 27, 10, 31)
    assert T.fmt(T.pub_ts({"when": d})) == "11-27 10:31"
    assert T.fmt(T.pub_ts({"when": "2026-11-27 10:31"})) == "11-27 10:31"
    # ISO 带 Z（接口偶发形态）：以前格式表全不匹配 → 0.0，被当成「没有发布时间」
    assert T.pub_ts({"when": "2026-11-27T02:31:00Z"}) == 1795746660.0


def test_relative_time_uses_now_as_base():
    """移动端给「刚刚 / N分钟前 / 今天 HH:MM」——相对时间只能相对取数时刻算。"""
    now = dt.datetime.now(T.CST)
    t = T.ts_of("刚刚")
    assert now.timestamp() - 120 <= t <= now.timestamp() + 120
    t = T.ts_of("2小时前")
    assert abs((now.timestamp() - 7200) - t) <= 120
    t = T.ts_of("今天 10:31")
    assert T.fmt(t) == "今天 10:31" or T.fmt(t) == now.strftime("%m-%d") + " 10:31"
    # 认不出的相对写法（「前天」的分钟级、外文）仍然是 0，不能瞎猜
    assert T.ts_of("上周三") == 0.0


def test_pub_ts_never_falls_back_to_processing_time():
    # 只有抓取时间（ts/at）没有发布时间 → 0.0，绝不能拿 ts 顶上（这就是那次事故）
    assert T.pub_ts({"ts": 1796004339.0, "at": 1796004339.0}) == 0.0
    assert T.seen_ts({"ts": 1796004339.0}) == 1796004339.0


def test_span_line_reports_missing_separately():
    rows = [{"when": 1795746732.0}, {"when": "Fri Nov 27 10:31:44 +0800 2026"}, {"when": None}]
    line = T.span_line(rows)
    assert "覆盖" in line and "1 条没有发布时间" in line


def test_cursor_first_time_then_incremental():
    rows = [{"when": 1000.0}, {"when": 2000.0}]
    ok, why, info = CC.decide(None, "w:x", rows)          # 没有库时按首次处理
    assert ok and info["n_rows"] == 2


def test_new_rows_only_counts_after_watermark():
    rows = [{"when": 1000.0}, {"when": 2000.0}, {"when": 3000.0}]
    assert len(CC.new_rows(rows, 2000.0)) == 1
    assert len(CC.new_rows(rows, 3000.0)) == 0
    assert len(CC.new_rows(rows, 0.0)) == 3


def test_pubrate_alive_keeps_unknown_and_drops_dead():
    table = {"a": (2.0, 0.0), "b": (0.01, 0.0)}
    keep, dead = PR.alive(["a", "b", "c"], table)
    assert keep == ["a", "c"] and dead == ["b"]        # c 没数据 → 保留（缺失≠0）
    assert PR.order(["b", "a"], table)[0] == "a"
