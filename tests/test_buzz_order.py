"""buzz 卡章序（`src/evidence/sources/buzz.py::reorder`）。

2026-12-11 用户提出五条章序要求，都是「哪几段必须在哪一段旁边/最后」，
所以这里用一段人造 markdown 把**位置关系**钉死，不去跑真卡（真卡依赖库）。

对应的五条：
1. 受众面五段（受众构成/扩散分层/转发者画像/互动者画像/触达层画像）挨着
2. 「不能说的」「怎么自己复核」在最后
3. 「谁的内容被转得最多」与「谁在为它花钱」挨着
4. 「这一类热搜先看什么」紧跟「附录：特征」，并与「跟同期词条比」合成一段
5. 「情绪结构」在「因果假设账本」后面
"""
from src.evidence.sources import buzz as BZ


def _md(*titles):
    out = ["# 热搜 · 证据卡：测试", "", "> 元信息行", ""]
    for t in titles:
        out += ["## %s" % t, "", "%s 的正文" % t, ""]
    return "\n".join(out)


def _titles(md):
    out = []
    for l in md.splitlines():
        if not l.startswith("## "):
            continue
        t = l[3:].strip()
        if t[:1].isdigit():
            t = t.split(" ", 1)[1] if " " in t else t.lstrip("0123456789.")
        out.append(t)
    return out


def test_audience_block_is_adjacent():
    md = _md("触达层画像（三拨人）", "谁在为它花钱", "受众构成", "扩散分层",
             "谁的内容被转得最多", "转发者画像", "互动者画像")
    order = _titles(BZ.reorder(md))
    idx = [i for i, t in enumerate(order)
           if any(k in t for k in ("受众构成", "扩散分层", "转发者画像", "互动者画像", "触达层画像"))]
    assert idx == list(range(idx[0], idx[0] + 5)), order


def test_money_next_to_repost():
    md = _md("谁在为它花钱", "结论", "谁的内容被转得最多")
    order = _titles(BZ.reorder(md))
    a = next(i for i, t in enumerate(order) if "谁的内容被转得最多" in t)
    b = next(i for i, t in enumerate(order) if "谁在为它花钱" in t)
    assert b == a + 1, order


def test_last_two_are_limits_and_howto():
    md = _md("不能说的", "结论", "怎么自己复核 + 这份卡的局限")
    order = _titles(BZ.reorder(md))
    assert order[-2].startswith("不能说的"), order
    assert "怎么自己复核" in order[-1], order


def test_merge_first_what_to_watch_with_baseline():
    md = _md("跟同期词条比（基线对照）", "结论", "这一类热搜先看什么（本卡按「时政」侧重）")
    order = _titles(BZ.reorder(md))
    merged = [t for t in order if "与同期词条比" in t]
    assert len(merged) == 1, order
    # 两段的正文都得在（不是丢掉一段）
    body = BZ.reorder(md)
    assert "这一类热搜先看什么（本卡按「时政」侧重） 的正文" in body
    assert "跟同期词条比（基线对照） 的正文" in body
    # 合并段紧跟在附录之后（附录不在时排在第一位）
    assert order[0].startswith("这一类热搜先看什么"), order


def test_mood_no_longer_standalone():
    """2026-12-11：情绪结构并进「因果账本」，不再单独成段（故 _ORDER 里没有它）。

    真卡里它出现在 `### 因果账本` 之后、作为 3 级标题（插入在 pipeline 做，
    见 tests/test_pipeline.py::test_mood_merged_into_causal）。这里只钉死
    「reorder 不再把它当独立段安排位置」——若又冒出来，说明合并没生效。
    """
    md = _md("情绪结构（评论 80 条）", "同稿")
    order = _titles(BZ.reorder(md))
    assert "情绪结构" not in "".join(order[:-1]), order


def test_numbering_is_continuous():
    md = _md("结论", "附录：特征（不是结论）", "一个人（材料里能指认的当事人）")
    body = BZ.reorder(md)
    nums = [l.split(".")[0][3:] for l in body.splitlines() if l.startswith("## ")]
    assert nums == ["1", "2", "3"], nums
    assert "一个人名，一个数字，一个后果" in body       # 旧标题被改名


def test_diff_note_ignores_renumbering():
    """章序调整后，diff 不该把「同一段换了序号」印成新增/删掉。

    2026-12-11 实卡发生过：重排后卡头写「删掉段：2. 结论 / 情绪结构…」，
    而这两段正文一字未改，只是序号变了。
    """
    from src.evidence import card as C

    a = "## 1. 结论\n同一段正文\n\n## 2. 首发时序\n也相同\n"
    b = "## 7. 结论\n同一段正文\n\n## 9. 首发时序\n也相同\n"
    assert C.diff_note(a, b) == ""

    c = "## 7. 结论\n换了正文\n\n## 9. 首发时序\n也相同\n"
    note = C.diff_note(a, c)
    assert "结论" in note and "首发时序" not in note


def test_diff_note_ignores_title_counts():
    """段标题尾部的「（… 154 条）」是样本数，换一次样本不该算新增/删掉段。"""
    from src.evidence import card as C

    a = "## 12. 情绪结构（评论/转发文字 154 条）\n负 40% / 正 20%\n"
    b = "## 12. 情绪结构（评论/转发文字 163 条）\n负 40% / 正 20%\n"
    assert C.diff_note(a, b) == ""

    c = "## 12. 情绪结构（评论/转发文字 163 条）\n负 55% / 正 20%\n"
    assert "情绪结构" in C.diff_note(a, c)


def test_reorder_is_idempotent():
    """排第二遍必须与排一遍逐字相同 —— 出口只排一次靠这个性质兜底。"""
    md = _md("5. 首发时序", "9. 谁在为它花钱", "1. 结论", "7. 受众构成",
             "2. 触发层画像", "3. 一个人（材料里能指认的当事人）", "8. 不能说的")
    once = BZ.reorder(md)
    assert BZ.reorder(once) == once
