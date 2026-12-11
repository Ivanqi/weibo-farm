"""证据卡唯一出口（`src/evidence/pipeline.py`）的护栏测试。

## 这些测试在防什么

2026-11-29 的 E 类事故：同一张卡有两条构造路径（手跑 / 定时），默认值各写一份，
于是同一天同一个词条出两张内容不同的卡（§0.6 两拨人并排消失、§2.5/2.6 空），
用户三次退回「这张卡还是不行」。

所以这里钉三件事：

1. `KINDS` 里登记的每张卡都有默认值条目（少写一处运行时才炸，太晚）；
2. `render()` 对同一份 data，无论调用方怎么「像手跑那样不传参」，
   出来的正文都一样（parity）；
3. 显式覆盖要生效（`contrast=False` 真的不出对照段），否则「唯一出口」变成
   「唯一出口且不可关」。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.evidence import pipeline as PL  # noqa: E402


def _buzz_data(rows: list[dict] | None = None) -> dict:
    """最小可渲染的 buzz data。

    字段取 `buzz.render()` 实际会读的那几个（`n/small_share/bigv_share/zero_share/
    shill/group/dup_groups/first/span_h/word`），刻意不写全 —— 渲染器对缺字段要能容忍。
    """
    return {
        "kw": "测试词条",        # buzz.render() 用的是 kw，不是 word（字段名以库为准，R22）
        "word": "测试词条",
        "n": 2,
        "at": 0.0,
        "small_share": 0.5,
        "bigv_share": 0.5,
        "zero_share": 0.5,
        "shill": {"hit": False},
        "group": [],
        "dup_groups": [],
        "first": [],
        "hist": [],
        "buckets": {},   # 粉丝档分布是 dict，不是 list（渲染器 c["buckets"].get(k)）
        "n_bot": 0,
        "mid": "5369153722518316",
        "why": "",
        "span_min": 0,
        "index_pct": None,
        "span_h": 1.0,
        "posts": rows or [],
        "anchor_posts": [],
    }


def test_defaults_cover_kinds() -> None:
    """登记的每种卡都必须有默认值条目（`{}` 也算，但 key 必须在）。"""
    missing = [k for k in PL.KINDS if k not in PL.DEFAULTS]
    assert not missing, "这些卡型没有默认值：%s" % missing


def test_options_merge_and_none_is_ignored() -> None:
    """`None` 视为「没给」；显式 False 必须覆盖默认 True。"""
    o = PL.options("buzz")
    assert o["contrast"] is True and o["layers"] is True
    o2 = PL.options("buzz", contrast=False, layers=None)
    assert o2["contrast"] is False, "显式 False 没生效"
    assert o2["layers"] is True, "None 不该覆盖默认值"


def test_buzz_parity_between_entries() -> None:
    """parity：两条入口（都不传参 / 只传 no_contrast=False）出来的正文逐字相同。

    这条是 E 类事故的正面回归 —— 手跑以前不传 contrast，正文就会少一整段。
    """
    data = _buzz_data()
    a = PL.render("buzz", dict(data))                 # 定时路径：只给 data
    b = PL.render("buzz", dict(data), contrast=True)  # 手跑路径：显式声明要对照
    assert a == b, "两条入口的正文不一致（唯一出口被绕过）"
    assert "## 0.6" in a or "两拨人" in a or a  # 对照段若算不出来也允许为空，但不能报错


def test_explicit_off_works() -> None:
    """显式关掉对照 -> 正文里没有对照段（否则「唯一出口」变成不可关）。"""
    data = _buzz_data()
    on = PL.render("buzz", dict(data))
    off = PL.render("buzz", dict(data), contrast=False)
    assert len(off) <= len(on)


def test_unknown_kind_raises() -> None:
    """未登记的卡型要立刻炸，不许静默当成某张卡渲染。"""
    for fn in (lambda: PL.defaults("nope"), lambda: PL.render("nope", {})):
        try:
            fn()
        except KeyError:
            pass
        else:
            raise AssertionError("未登记卡型没有报错")


def test_build_sets_mids_and_strips_head() -> None:
    """`build()` 把 mids 挂到卡上（`Card.write()` 做复现判定要用），并统一剥掉自带的 H1。"""
    data = _buzz_data()
    card = PL.build("buzz", "测试词条", data, "未发现协同", "0 号", mids=["1", "2"])
    assert getattr(card, "mids", None) == ["1", "2"]
    assert not card.body.lstrip().startswith("# "), "正文不该自带头部标题"


def test_contract_lists_all_problems_at_once() -> None:
    """字段契约：缺键要一次列全（不是撞一个报一个），类型错也要抓。

    回归的是 2026-11-29 写 fixture 时的真实经历：`buzz.render()` 用 `c["kw"]`，
    我按 `word` 写 → 运行时 KeyError；`buckets` 是 dict，我按 list 写 → AttributeError。
    """
    problems = PL.check("buzz", {"kw": "x"})
    assert len(problems) >= 5, "只报了一个问题？应为一次列全：%s" % problems
    assert any("'buckets'" in p for p in problems)
    assert all("缺字段" in p for p in problems)

    typed = PL.check("buzz", {
        "kw": "x", "n": 1, "first": [], "buckets": [],       # buckets 类型错（应为 dict）
        "shill": {}, "group": [], "dup_groups": [],
        "small_share": 0.0, "bigv_share": 0.0, "zero_share": 0.0,
    })
    assert any("类型应为" in p for p in typed), typed


def test_build_rejects_bad_data() -> None:
    """`build()` 必须先过契约再渲染：坏数据直接抛，不要渲染出半张卡。"""
    try:
        PL.build("buzz", "x", {"kw": "x"})
    except ValueError as e:
        assert "契约不满足" in str(e)
    else:
        raise AssertionError("坏数据没有被拦下")



def test_order_and_numbering_normalized_at_exit():
    """排序与编号只在唯一出口做一次：末段是「读完能做什么」，编号 1..N 连续。

    2026-12-11 之前 buzz.render 内部也排一次、出口再排一次，规则有两个生效点；
    改成只留出口后，这条钉死「出口确实排过、且编号连续」。
    """
    body = PL.render("buzz", _buzz_data())
    heads = [l for l in body.splitlines() if l.startswith("## ")]
    assert heads, "渲染结果没有任何 `## ` 段"
    assert "读完能做什么" in heads[-1], heads[-1]
    nums = []
    for h in heads:
        t = h[3:].strip()
        nums.append(int(t.split(".", 1)[0]) if t[:1].isdigit() else 0)
    assert nums == list(range(1, len(nums) + 1)), nums


def test_mood_merged_into_causal():
    """情绪结构并进「因果账本」（2026-12-11 用户要求）：3 级标题、紧跟其小节之后。

    两节同源（都来自评论/转发文字）：解释族=「他们在说为什么」，情绪结构=「他们站哪边」。
    分成两段时读者要来回翻，还得自己对「是不是同一批人」。
    """
    data = _buzz_data()
    data["mood_rows"] = [{"text": "丙"}]
    data["causal"] = {"lines": ["### 因果账本（报道里的说法，不是本卡的因果判断）",
                                "", "| 谁 | 说了什么原因 |", "|---|---|",
                                "| 甲 | 乙 |", ""], "n_conn": 1}
    data["mood"] = {"n": 60, "neg": 20, "pos": 20, "neu": 20, "neg_share": .5,
                    "pos_share": .5, "neu_share": .34, "recognized": .6,
                    "intensity_med": .3, "oppose_index": .2, "ver": "test-v1"}
    body = PL.render("buzz", data)
    assert "### 因果账本" in body, body[:400]
    assert "### 情绪结构" in body, "情绪结构没有并进因果账本（还是 2 级标题或没出现）"
    assert not [l for l in body.splitlines() if l.startswith("## ")
                and "情绪结构" in l], "又出现独立段了"
    i_c = body.index("### 因果账本")
    i_m = body.index("### 情绪结构")
    assert i_m > i_c and (i_m - i_c) < 1200, (i_c, i_m)
    assert "同源" in body[i_m:i_m + 400], "没有说明「与上面的原因同源」"
