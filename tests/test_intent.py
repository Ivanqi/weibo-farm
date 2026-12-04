# -*- coding: utf-8 -*-
"""意图检测器（规则版）的几个硬要求。"""
from src import intent as IT

MAIN = ("被诈骗+损失200w 我老公问我，如果放他身上，我能不能一起扛。"
        "他把债都背在身上。他真的把自己所有的正能量给了我。"
        "有时候想想，他应该上辈子欠我的。")
CHOICE = ("当你的老公帮你抗下了两百万的债务，你会选择：A语言上感恩 "
          "B用行动补偿 C一起努力赚钱还 D在网上说“他上辈子欠我的”")
NEWS = "据新华社报道，国新办今日举行新闻发布会，介绍前三季度经济运行情况。"
PROMO = "京东好价 领券拍下 到手价99 包邮 链接"


def test_victim_credit():
    r = IT.judge(MAIN)
    assert r["intent"] == "victim_credit", r
    assert r["score"] >= 0.9
    assert any(t.startswith("结构:") for t in r["tags"])


def test_news_is_assert():
    assert IT.judge(NEWS)["intent"] == "assert"


def test_promo():
    assert IT.judge(PROMO)["intent"] == "promo"


def test_too_short_no_label():
    r = IT.judge("啊这")
    assert r["intent"] is None and "太短" in r["tags"]


def test_choice_is_multiple_mock_or_validation():
    r = IT.judge(CHOICE)
    assert r["intent"] in ("seek_validation", "victim_credit", "mock"), r


def test_line_empty_when_none():
    assert IT.line({"intent": None}) == ""
    assert "victim_credit" in IT.line(IT.judge(MAIN))
