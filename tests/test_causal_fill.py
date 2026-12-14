"""`scripts/causal_fill.py`：因果账本的替换必须幂等、只动这一段、不硬插。"""

from scripts import causal_fill as CF
from scripts.family_fill import _norm

CARD = """# 热搜 · 证据卡

对象 **会宁5.8级地震61遇难121伤** · 抓取时刻 **12-14 23:53**

## 1. 附录：特征

## 4. 结论

### 因果账本（报道里的说法，不是本卡的因果判断）

**有没有人给原因**：样本里 1 条带因果说法（个人 1 条）；官方解释：**没有**。

**这批人各自给的原因**（没有一条重复出现 ≥2 次）：

| 谁 | 说了什么 |
|---|---|
| 糖果不甜虾（个人） | 因为这边土地上的人，也在用力地活着。 |

> **一句话**：未发现协同。

## 5. 读完能做什么
- 看第一条
"""

NEW = [
    "### 因果账本（报道里的说法，不是本卡的因果判断）",
    "",
    "**有没有人给原因**：样本里 2 条带因果说法（个人 1 条、媒体 1 条）；官方解释：**没有**。",
    "",
    "| 谁 | 说了什么 |",
    "|---|---|",
    "| 热度新闻（媒体） | 主要与三个因素有关：一是震区位于黄土高原西部山区 |",
]


def test_splice_replaces_block_and_keeps_surroundings():
    out = CF.splice(CARD, NEW)
    assert out is not None
    assert "用力地活着" not in out
    assert "主要与三个因素有关" in out
    assert "## 1. 附录：特征" in out
    assert "## 5. 读完能做什么" in out
    # `> **一句话**` 不能被吃进账本块里，只能出现一次
    assert out.count("> **一句话**：未发现协同。") == 1


def test_splice_is_idempotent():
    once = CF.splice(CARD, NEW)
    twice = CF.splice(once, NEW)
    assert _norm(once) == _norm(twice), "同一块再写一次必须判定为「没变化」"


def test_splice_returns_none_without_ledger_heading():
    md = "# 热搜 · 证据卡\n\n## 1. 附录：特征\n内容\n"
    assert CF.splice(md, NEW) is None, "卡里没有因果账本段就不该硬插"
