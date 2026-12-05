"""因果假设账本（src/causal.py）的四条底线。

四条都来自真实踩坑（2026-12-05 实现当天）：

1. **局部否定**：`没有到龄` 必须判成"反对年龄假设"，而不是"支持"。
   第一版用全局否定表，把「要么健康原因，要么另有任用」这种**提出替代解释**的句子
   也判成了"反对"，卡上出现过「年龄 支持 0 反对 2」这种明显错的读数。
2. **替代解释不是反证**：一句话同时点名两个替代假设时，对每个假设都算支持。
3. **结构性事实**：「官方口径 N 条、其中 M 条未给原因」是可以当场核的硬读数，
   不许因为句子里有「免去」就当成"给了原因"。
4. **同一段话只算一次**：同一批帖会被 `hot_posts` 与 `posts` 各收一次，
   不去重会把 3 条支持算成 6 条。
"""

from __future__ import annotations

from src import causal as C


def _row(text: str, name: str = "某网友") -> dict:
    return {"mid": "m1", "text": text, "name": name}


def test_local_negation_is_against():
    """「69年3月生，应该没有到龄」→ 反对「年龄」，不是支持。"""
    rows = [_row("#某馆长被免职#69年3月生，应该没有到龄，属于有问题官员，非正常免职。")]
    led = C.ledger(rows)
    by = {h["key"]: h for h in led["hyp"]}
    assert "h_age" in by, led
    assert by["h_age"]["against"] >= 1, by["h_age"]
    assert by["h_age"]["support"] == 0, by["h_age"]


def test_alternative_explanations_count_as_support():
    """「要么是健康原因，要么是另有任用」→ 对两个假设都是支持。"""
    rows = [_row("要么是健康原因，要么是另有任用。")]
    led = C.ledger(rows)
    by = {h["key"]: h for h in led["hyp"]}
    for k in ("h_age", "h_transfer"):
        assert k in by, (k, led["hyp"])
        assert by[k]["support"] >= 1, by[k]
        assert by[k]["against"] == 0, by[k]


def test_official_without_reason_is_structural_fact():
    """只写「免去职务」+ 文号 = 未给原因；写了「因为…」才算给了。"""
    rows = [
        _row("【#某馆长被免职#】江苏省政府关于李扬等职务任免的通知（苏政发〔2026〕120号）"
             "经研究决定：免去王某的南京博物院院长职务。", name="宁波晚报"),
        _row("省政府决定免去王某职务，因为其任内发生文物丢失。", name="某日报"),
    ]
    off = C.official(rows)
    assert off["n"] == 2, off
    assert off["no_reason"] == 1, off


def test_same_sentence_does_not_double_count():
    """同一段话出现在两个集合里（mid 不同），只算一次。"""
    text = "官方没说原因，但时间点太微妙了——南博刚因为那桩明代名画流失案公开道歉。"
    rows = [_row(text), dict(_row(text), mid="m2")]
    led = C.ledger(rows)
    by = {h["key"]: h for h in led["hyp"]}
    assert by["h_incident"]["support"] == 1, by["h_incident"]


def test_empty_rows_return_empty_table():
    """没有数据时不许编表——卡上会直接不印这一段。"""
    led = C.ledger([])
    assert led["hyp"] == [] and led["official"]["n"] == 0
    # 2026-12-06：改成「空结果也出声」——样本里 0 条因果说法本身就是结论。
    out = C.lines(led)
    assert out and "0 条" in " ".join(out)
    assert all("|" not in ln or "假设" in ln for ln in out)
