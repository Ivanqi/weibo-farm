"""`src/signals.py` 的总闸口径。

重点钉住 2026-11-30 影子运行暴露的那条：`dup_text`（逐字同稿）**单独不足以报警** ——
新闻通稿簇里官媒发、媒体逐字转，这个信号必然命中，而它不是水军。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src import signals as SG  # noqa: E402


def _sig(**kw):
    base = {"n_posts": 20, "n_uids": 20, "repeater": 0.0, "formation": 0.0,
            "coord": 0, "cross": 0, "batch": False, "batch_by": "", "bots": False}
    base.update(kw)
    return base


def test_dup_text_needs_low_fans() -> None:
    """大号逐字转（通稿）→ 不过闸；低粉号逐字转 → 过闸。"""
    bigv = _sig(batch=True, batch_by="dup_text", low_share=0.05)
    ok, why = SG.gate(bigv)
    assert not ok, why
    assert "被忽略" in why, why

    small = _sig(batch=True, batch_by="dup_text", low_share=0.85)
    ok2, why2 = SG.gate(small)
    assert ok2, why2
    assert "dup_text" in why2, why2


def test_uid_segment_not_subject_to_low_fan() -> None:
    """连号段不靠文本相似，不受低粉门槛约束。"""
    ok, why = SG.gate(_sig(batch=True, batch_by="uid_segment", low_share=0.0))
    assert ok, why
    assert "uid_segment" in why, why


def test_low_share_none_suppresses_dup_text() -> None:
    """拿不到低粉占比时宁可不过闸（R7：缺失不等于 0，也不等于「可疑」）。"""
    ok, why = SG.gate(_sig(batch=True, batch_by="dup_text", low_share=None))
    assert not ok, why


def test_skip_kinds_drops_news() -> None:
    """新闻簇不参与判定：剔掉之后样本变少，条数如实反映。"""
    news = [{"uid": str(i),
             "text": "【#神舟二十三号返回全记录#】据中国载人航天工程办公室消息，"
                     "北京时间今天六时十三分，神舟二十三号载人飞船返回舱在东风着陆场成功着陆。"}
            for i in range(10)]
    other = [{"uid": "u%d" % i, "text": "今天食堂的饭真难吃啊我真的服了这帮人怎么做的"}
             for i in range(10)]
    rows = news + other
    all_sig = SG.signals(rows)
    no_news = SG.signals(rows, skip_kinds=("新闻",))
    assert all_sig["n_posts"] == 20, all_sig["n_posts"]
    assert no_news["n_posts"] < 20, no_news["n_posts"]
    assert no_news.get("skip_kinds") == ["新闻"], no_news
