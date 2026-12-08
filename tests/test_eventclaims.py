#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""事件说法卡的口径（src/eventclaims.py）。

三条要钉住的行为：
  1. 准入：说法 <3 种不出卡；有同一天同语境数字冲突才算"有硬分歧"。
  2. 数字冲突按「语境 + 量纲 + 日期」分桶 —— 跨天的缩量数字不算冲突
     （A股 1900 亿 vs 4242 亿是两个交易日，第一版把它们并排，读起来像造谣）。
  3. 搜索结果页碎片（「…的相关内容来智搜看看」）不算任何人说的话。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import eventclaims as E     # noqa: E402


def _claim(rep, posts, nums, ts=1796000000.0, uid_n=3, variants=1):
    return {"rep": rep, "n_posts": posts, "n_uids": uid_n, "variants": variants,
            "first": ts, "nums": nums, "template": ""}


def test_admit_needs_three_claims():
    ok, why = E.admit([_claim("a", 5, {}), _claim("b", 5, {})])
    assert not ok and "2 种" in why, why


def test_conflict_same_day_same_context():
    a = _claim("成交额为 2 万亿", 6, {"成交额为·亿@12-04": ["2"]})
    b = _claim("成交额 20 万亿", 5, {"成交额为·亿@12-04": ["20"]})
    c = _claim("某说法", 5, {})
    conf = E.num_conflicts([a, b, c])
    assert "成交额为·亿@12-04" in conf, conf
    ok, why = E.admit([a, b, c])
    assert ok and "数字冲突" in why, why


def test_cross_day_not_conflict():
    a = _claim("A股缩量 1900 亿", 6, {"股缩量·亿@12-02": ["1900"]})
    b = _claim("A股缩量 4242 亿", 6, {"股缩量·亿@12-03": ["4242"]})
    c = _claim("另一个说法 5 帖", 5, {})
    assert not E.num_conflicts([a, b, c]), "跨天的同一指标不该算冲突"
