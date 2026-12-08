#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""卡尾 `args` 的两个契约（R42）。

1. `_env_args()` 只收**显式设置过**的环境变量 —— 未设置时返回 {}，
   否则每张卡都会拖一串 `"top": "13"` 这种默认值 noise。
2. `Card.footer()` 的 `args` 里带 `env` 时，`card_recheck` 才可能在
   「配置变了」和「数据变了」之间分辨清楚。
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.evidence import pipeline as PL          # noqa: E402
from src.evidence.card import Card, RENDER_VER   # noqa: E402

_KEYS = ("BUZZ_DD_TOP", "CARD_KINDS", "MOOD_ENABLED", "POLARITY_RULE",
         "RUMOR_ALARM", "ABSTRACT_THR")


def _clear():
    for k in _KEYS:
        os.environ.pop(k, None)


def test_env_args_empty_by_default():
    _clear()
    assert PL._env_args() == {}, "没设置任何变量时不该记录任何 env"


def test_env_args_only_explicit():
    _clear()
    os.environ["BUZZ_DD_TOP"] = "20"
    try:
        got = PL._env_args()
        assert got == {"top": "20"}, got
        assert "mood" not in got, "没设置的开关不该出现在 args 里"
    finally:
        _clear()


def test_footer_keeps_env_args():
    c = Card(kind="subject", subject="测试", at=None)
    c.card_args = {"kind": "subject", "subject": "测试", "env": {"top": "20"}}
    f = c.footer()
    assert "rv:%d" % RENDER_VER in f, f
    assert '"env"' in f and '"top":"20"' in f.replace("\u00a0", " "), f
