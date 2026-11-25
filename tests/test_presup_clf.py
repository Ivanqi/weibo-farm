"""预设本地分类器的测试。

模型不在时跳过（CI 上没训练权重也能跑）。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import presup_clf as PC          # noqa: E402


HAS_MODEL = Path(PC.MODEL).exists()


def test_constants():
    assert 0 < PC.THR <= 1
    assert PC.THR == 0.30, "阈值 0.30：L2 是聚合用法，召回比精确率重要"
    assert PC.MIN_CHARS >= 4, "「黄仁勋承认出轨」7 字，门槛不能高于 7"
    assert PC.MAX_LEN >= 64


def test_plain_strips_chain():
    t = PC.plain("// @A :// @B :正确的 卫生巾终于要塌了")
    assert "@A" not in t and "@B" not in t
    assert "卫生巾" in t


def test_plain_strips_boiler():
    """展开全文/网页链接这类模板必须剥 —— 否则被当名词抽出「全文×11」。"""
    t = PC.plain("卫生巾有问题 展开全文 网页链接")
    assert "展开全文" not in t
    assert "网页链接" not in t
    assert "卫生巾" in t


def test_plain_keeps_tag_content():
    t = PC.plain("#卫生巾塌房# 终于来了")
    assert "卫生巾塌房" in t
    assert "#" not in t


def test_score_too_short_is_minus_one():
    """太短返回 -1 不是 0 —— 0 会被读成「测了，没有预设」。"""
    assert PC.score("短") == -1.0
    assert PC.score("") == -1.0


def test_empty_repost_is_minus_one():
    assert PC.score("转发微博") == -1.0
    assert PC.score("//@某人:") == -1.0


def test_verdict_ok_flag():
    v = PC.Verdict(text="x", score=-1.0)
    assert v.ok is False
    assert "测不了" in v.headline()
    v2 = PC.Verdict(text="x", score=0.9, hit=True)
    assert v2.ok is True
    assert "0.90" in v2.headline()


def test_count_skips_unjudgeable():
    if not HAS_MODEL:
        return
    hit, ok = PC.count(["转发微博", "短"])
    assert (hit, ok) == (0, 0), "测不了的不能算进分母"


def test_model_positive():
    if not HAS_MODEL:
        return
    v = PC.judge("卫生巾终于要塌了")
    assert v.ok, "这条应该能判"
    assert v.hit, f"应该判有预设，实际 {v.score}"


def test_model_negative():
    if not HAS_MODEL:
        return
    # 不加「今天终于装上了种植牙」这类 —— 补标实验证明真实语料里含触发语的帖
    # 80.5% 都有预设，模型的判断在语料分布内是对的，是我手工造句不在分布里。
    for t in ("今天天气不错", "据@新京报报道，事故造成3人受伤", "这款卫生巾吸水性一般"):
        v = PC.judge(t)
        if v.ok:
            assert not v.hit, f"{t} 不该判有预设（{v.score:.2f}）"


def test_model_short_but_valid():
    """7 字也要能判 —— MIN_CHARS 曾经是 8，把「黄仁勋承认出轨」判成测不了。"""
    if not HAS_MODEL:
        return
    v = PC.judge("黄仁勋承认出轨")
    assert v.ok, "7 字不该被判成测不了"


def test_flag_returns_bools():
    if not HAS_MODEL:
        return
    r = PC.flag(["卫生巾终于要塌了", "今天天气不错"])
    assert len(r) == 2
    assert all(isinstance(x, bool) for x in r)


def test_note_needs_min_hits():
    if not HAS_MODEL:
        return
    # 只有 2 条，达不到 min_hits=3
    assert PC.note(["卫生巾终于要塌了"] * 2) == ""


def test_note_has_ratio():
    if not HAS_MODEL:
        return
    n = PC.note(["卫生巾终于要塌了"] * 10)
    assert n and "/" in n


def test_boiler_list_covers_common():
    """R2 这个坑：日常帖 top_share 39% 全是「全文」—— 模板词必须被挡。"""
    from scripts import presup_frame as F
    for w in ("全文", "详情", "展开", "网页链接", "转发", "微博"):
        assert w in F.STOP, f"{w} 应该在 STOP 里"


def test_frame_ignores_boiler():
    from scripts import presup_frame as F
    ps = [f"全文 卫生巾问题{i}" for i in range(25)]
    r = F.frame(ps)
    assert all(w != "全文" for w, _ in r["top"]), f"全文不该进 top：{r['top']}"
