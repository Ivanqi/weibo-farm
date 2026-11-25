"""批次注册（regday）的单元测试。

要点只有三条：同一天 ≥3 个号才算一组、凑不够不报、渲染要说清「看了几个号」。
"""
from __future__ import annotations

from src.evidence import regday as RD


def test_groups_needs_three_same_day():
    cache = {
        "1": {"reg_day": "2018-06-14", "ip": "河南"},
        "2": {"reg_day": "2018-06-14", "ip": "河南"},
        "3": {"reg_day": "2018-06-14", "ip": "河南"},
        "4": {"reg_day": "2011-02-03"},
    }
    accts = [{"uid": u, "name": "n" + u, "fans": 10} for u in cache]
    gs = RD.groups(accts, cache)
    assert len(gs) == 1
    assert gs[0]["day"] == "2018-06-14"
    assert len(gs[0]["uids"]) == 3


def test_two_same_day_is_not_a_batch():
    cache = {"1": {"reg_day": "2020-01-01"}, "2": {"reg_day": "2020-01-01"}}
    accts = [{"uid": u, "name": "n" + u} for u in cache]
    assert RD.groups(accts, cache) == []


def test_missing_lists_only_unchecked():
    cache = {"1": {"reg_day": "2020-01-01"}, "2": {"kind": "normal"}}
    accts = [{"uid": "1"}, {"uid": "2"}, {"uid": "3"}]
    assert RD.missing(accts, cache) == ["2", "3"]


def test_lines_says_nothing_when_no_group():
    out = "\n".join(RD.lines([], checked=0, total=12))
    assert "看了 12 个号" in out and "没有同一天注册" in out


def test_lines_lists_accounts_and_caveat():
    gs = [{"day": "2018-06-14", "uids": [
        {"uid": "1", "name": "甲", "fans": 10, "ip": "河南"},
        {"uid": "2", "name": "乙", "fans": 11, "ip": "河南"},
        {"uid": "3", "name": "丙", "fans": 12, "ip": ""},
    ]}]
    out = "\n".join(RD.lines(gs, checked=3, total=20))
    assert "同注册日 2018-06-14" in out and "3 个号" in out
    assert "| 甲 | 1 | 10 |" in out
    # 被反驳的点必须写在卡片里，否则读者以为这就是结论
    assert "同一天注册也可能是同一次活动真实拉来的新人" in out


def test_harvest_stops_after_three_failures():
    calls = []

    def boom(_uid):
        calls.append(_uid)
        raise RuntimeError("403")

    got = RD.harvest(["1", "2", "3", "4", "5"], boom, {}, budget=10)
    assert got == []
    assert len(calls) == 3          # 连续三次失败就收手，不再空耗
