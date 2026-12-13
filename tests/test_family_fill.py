"""`scripts/family_fill.py`：族行的拼接必须幂等、只动族行、位置对。"""

from scripts import family_fill as FF

CARD = """# 热搜 · 证据卡

对象 **某词条** · 抓取时刻 **12-13 10:00**

## 1. 附录：特征

> 别的引用行，不许动

## 4. 结论
> 事件族【旧族】（`f:00000000`）当时第 **1 / 3** 个词条 —— 旧的
> 前情：旧前情（1 帖）
> 帖级共现：旧证据

结论正文。

## 5. 读完能做什么
- 看第一条
"""

NEW = ["> 事件族【新族】（`f:11111111`）当时第 **2 / 9** 个词条 —— 新的",
       "> 族内像**两件事**：场地「X」3 条、品牌「Y」2 条（合计占这族 50%）"]


def test_splice_replaces_old_block_in_place():
    out, changed = FF.splice(CARD, NEW)
    assert changed is True
    assert "旧族" not in out and "旧前情" not in out and "旧证据" not in out
    assert "> 别的引用行，不许动" in out
    assert "结论正文。" in out
    # 族行必须紧贴 `## 4. 结论`（放更前面会被 Card.strip_head() 剥掉）
    i = out.index("## 4. 结论")
    assert out[i:].splitlines()[1:3] == NEW, out[i:i + 200]


def test_splice_is_idempotent():
    once, _ = FF.splice(CARD, NEW)
    twice, changed = FF.splice(once, NEW)
    assert changed is False, "同样的族行再写一次必须判定为「没变化」"
    assert once == twice


def test_splice_ignores_card_without_conclusion_heading():
    md = "# 热搜 · 证据卡\n\n对象 **x**\n\n## 1. 附录\n内容\n"
    out, changed = FF.splice(md, NEW)
    assert changed is False and out == md, "找不到「结论」标题就不该乱插"
