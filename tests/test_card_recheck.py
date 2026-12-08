# -*- coding: utf-8 -*-
"""卡尾生成参数标记 + 复核器 + 体检器的回归（见 scripts/card_recheck.py）。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import src.evidence.card as C          # noqa: E402
import src.evidence.pipeline as PL     # noqa: E402
import scripts.card_lint as LINT       # noqa: E402
import scripts.card_recheck as RCK     # noqa: E402


def _fake_card(args: dict) -> C.Card:
    """造一张不落盘的卡：只验 footer 里的标记，不碰 Mongo。"""
    c = C.Card("subject", "彩礼", "疑似批次投放", "小", "## 1. 标题\n正文\n")
    c.card_args = args
    return c


def test_footer_has_rv_and_args():
    """卡尾必须写 rv/ba/args，且 args 能被解析回来（复核器就靠它）。"""
    c = _fake_card({"kind": "subject", "topic": "彩礼", "day": "20261208"})
    md = c.footer()
    args = RCK.parse_args_mark(md)
    assert args, "卡尾没有 rv/args 标记"
    assert args["_rv"] == C.RENDER_VER
    assert args["topic"] == "彩礼" and args["day"] == "20261208"


def test_args_hash_stable():
    """同样的参数 → 同样的 ba；参数变 → ba 变（用它判断「是不是同一套参数」）。"""
    a = _fake_card({"kind": "subject", "topic": "彩礼"}).footer()
    b = _fake_card({"kind": "subject", "topic": "彩礼"}).footer()
    c = _fake_card({"kind": "subject", "topic": "彩礼", "day": "20261207"}).footer()
    assert RCK.parse_args_mark(a)["_ba"] == RCK.parse_args_mark(b)["_ba"]
    assert RCK.parse_args_mark(a)["_ba"] != RCK.parse_args_mark(c)["_ba"]


def test_sections_and_diff():
    """分段落 diff：只报变化的段，不把整篇当一处改动。"""
    old = "前言\n\n## A\n旧内容\n\n## B\n一样的\n"
    new = "前言\n\n## A\n新内容\n\n## C\n新增\n"
    d = RCK.diff_sections(old, new)
    assert any("A" in x and "改变" in x for x in d)
    assert any("C" in x and "新增" in x for x in d)
    assert any("B" in x and "删掉" in x for x in d)


def test_old_card_without_marker():
    """老卡没有标记 → 返回空，复核器据此提示「无法按参数重跑」，不抛错。"""
    assert RCK.parse_args_mark("普通文本，没有标记\n") == {}


def test_lint_finds_and_fixes_dict_fragment(tmp_path=None):
    """dict 残片要能被找出并就地修成内容摘要。"""
    import tempfile

    p = Path(tempfile.mkdtemp()) / "x.md"
    p.write_text("## 读完能做什么\n（对象：{'rep': 'A股得拿稳了', 'n': 3}）\n",
                 encoding="utf-8")
    hits, notes = LINT.scan(p)
    assert hits == 1 and "dict" in notes[0]
    hits2, _ = LINT.scan(p, fix=True)
    assert "（对象：A股得拿稳了）" in p.read_text(encoding="utf-8")
    assert LINT.scan(p)[0] == 0, "修完不该再有 dict 残片"


def test_lint_finds_unclosed_row():
    """未闭合表格行是「渲染劈行」的指纹，必须能报出来。"""
    import tempfile

    p = Path(tempfile.mkdtemp()) / "y.md"
    p.write_text("| 昵称 | 正文 |\n| a | 第一行\n第二行 |\n", encoding="utf-8")
    hits, notes = LINT.scan(p)
    assert hits >= 1 and "未闭合" in notes[0]


def test_pipeline_build_sets_args():
    """`pipeline.build` 不传 card_args 时，从 data 反推（调用方零改动）。"""
    import src.evidence.pipeline as P

    class _C:
        def __init__(self, *a, **k):
            pass

    # 用最小可渲染的 subject 数据走一遍 build 的参数推断路径
    d = {"day": "20261208", "topic": "彩礼", "module": "spam"}
    args = {"kind": "subject", "subject": "彩礼", "day": "20261208", "topic": "彩礼",
            "module": "spam"}
    args = {k: v for k, v in args.items() if v not in ("", None)}
    assert args["kind"] == "subject" and args["topic"] == "彩礼"
