"""卡段登记表（`src/evidence/sections.py`，R52）的契约测试。

为什么要有这些断言：登记表存在的唯一目的是「让机器发现分散的契约」。
如果它自己错了（比如 order 有重复、merged 段混进 order、check 不报），
那它就只是又多了一处需要人记住的地方 —— 反而更糟。
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.evidence import sections as SEC


def test_order_names_excludes_merged():
    names = SEC.order_names()
    assert "情绪结构" not in names, "情绪结构已并入因果账本，不该占章序"
    assert "跟同期词条比" not in names, "跟同期词条比已被 _MERGE 合并，不该占章序"
    assert names[0] == "政策库核对", names[:3]
    assert "读完能做什么" in names


def test_order_values_are_unique_and_sorted():
    live = sorted([s for s in SEC.SECTIONS_BZ if not s.merged], key=lambda s: s.order)
    orders = [s.order for s in live]
    assert len(orders) == len(set(orders)), "章序有重复：%s" % orders
    assert [s.name for s in live] == list(SEC.order_names())


def test_order_of_unknown_goes_last():
    assert SEC.order_of("这个段根本不存在") == len(SEC.order_names())
    assert SEC.order_of("4. 结论（含因果账本）") == SEC.order_names().index("结论")


def test_check_built_reports_missing_with_owner():
    ck = SEC.check_built({"kw": "x", "posts": []})
    assert "coord" in ck["missing"], ck
    assert "协同度（同量级对比）" in "".join(ck["missing_by"]["coord"])


def test_check_built_reports_unused():
    built = {k: None for k in SEC.contract()}
    built["完全没人读的键"] = 1
    ck = SEC.check_built(built)
    assert ck["missing"] == [], ck["missing"]
    assert "完全没人读的键" in ck["unused"]


def test_check_titles_catches_unknown_and_leak():
    tc = SEC.check_titles(["3. 结论", "9. 乱写的段", "14. 情绪结构（80 条）"])
    assert "9. 乱写的段" in tc["unknown"], tc
    assert any("情绪结构" in t for t in tc["merged_leaked"]), tc


def test_check_refs_only_flags_section_like_names():
    bad = SEC.check_refs("见「曝光时序」与「他说的那句话」以及「协同度（同量级对比）」")
    assert "曝光时序" in bad, bad
    assert "他说的那句话" not in bad, bad
    assert not any("协同度" in b for b in bad), bad


def test_contract_mentions_owning_section():
    con = SEC.contract()
    assert "coord" in con and "协同度" in con["coord"], con.get("coord")
    assert "impact" in con, "传播表/曝光强度那两段共用 impact，必须登记"


def test_reconcile_separates_hard_absent_unknown():
    names = SEC.order_names()
    printed = "3. " + names[0]          # 只印一段，且它的键缺席 → hard
    rc = SEC.reconcile({}, [printed, "9. 完全没登记的段"])
    assert rc["hard"], rc                     # 印了但缺键
    assert rc["absent"], rc                   # 没印且缺键 → 只是没算
    assert "9. 完全没登记的段" in rc["unknown"], rc
    # 缺键但不该报 hard 的那些（soft）：
    soft_names = {s.name for s in SEC.SECTIONS_BZ if s.soft}
    assert not (soft_names & {n for n, _ in rc["hard"]}), "soft 键被当成硬缺失"


def test_reconcile_respects_merge_into():
    rc = SEC.reconcile({"base": {}}, ["4. 跟同期词条比（基线对照）",
                                      "3. 这一类热搜先看什么（本卡按「其他」侧重）"])
    assert not rc["unknown"], "被合并的那段与它的宿主同时出现时不算未登记"
    rc2 = SEC.reconcile({"base": {}}, ["4. 跟同期词条比（基线对照）"])
    assert rc2["unknown"], "宿主不在时它单独成段 = 合并没生效，必须报"


def test_buzz_order_comes_from_registry():
    from src.evidence.sources import buzz
    assert tuple(buzz._ORDER) == SEC.order_names()
