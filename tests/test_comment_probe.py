"""评论区观测（`scripts/comment_probe.py`）的单测。

只测纯函数与判据：抓取部分要登录态，不在这里跑。
"""
from __future__ import annotations

from scripts import comment_probe as CP


def test_norm_strips_entities():
    """表情、@、话题、URL、标点都要剥掉，否则「同一句」永远对不上。"""
    a = CP._norm("哈哈哈[笑cry] @小明 你看 #彩礼# https://t.cn/abc 太好笑了！！")
    b = CP._norm("哈哈哈 @小红 你看 #彩礼# 太好笑了")
    assert a == b
    assert "笑" in a or "哈哈哈" in a


def test_norm_keeps_chinese_and_digits():
    s = CP._norm("男子杀妻抛尸 10 年")
    assert "男子杀妻抛尸" in s
    assert "10" in s


def test_dups_needs_three_uids():
    """两个号发同一句不算控评（可能是互关对话）。"""
    rows = [{"uid": "1", "text": "这波支持主播", "likes": 0, "t": 0.0},
            {"uid": "2", "text": "这波支持主播", "likes": 1, "t": 0.0}]
    assert CP._dups(rows) == []


def test_dups_requires_tight_window():
    """三个号同一句但跨了 1 小时 → 不是齐发，不算控评。"""
    rows = [{"uid": "1", "text": "这波支持主播", "likes": 0, "t": 0.0},
            {"uid": "2", "text": "这波支持主播", "likes": 0, "t": 3600.0},
            {"uid": "3", "text": "这波支持主播", "likes": 0, "t": 7200.0}]
    assert CP._dups(rows) == []


def test_dups_hits_when_simultaneous():
    rows = [{"uid": "1", "text": "这波支持主播", "likes": 0, "t": 0.0},
            {"uid": "2", "text": "这波支持主播", "likes": 0, "t": 60.0},
            {"uid": "3", "text": "这波支持主播！", "likes": 2, "t": 120.0}]
    out = CP._dups(rows)
    assert len(out) == 1
    assert out[0]["n_uids"] == 3
    assert out[0]["likes_max"] == 2


def test_short_text_ignored():
    """「6」「哈哈哈哈」这种不算模板句。"""
    rows = [{"uid": str(i), "text": "6", "likes": 0, "t": 0.0} for i in range(5)]
    assert CP._dups(rows) == []


def test_median_even_and_odd():
    assert CP._median([3.0, 1.0, 2.0]) == 2.0
    assert CP._median([1.0, 2.0, 3.0, 4.0]) == 2.5
    assert CP._median([]) == 0.0
