"""卡上「政策库核对」段的三条硬规矩（2026-12-07）。

1. 标题命中优先；只有正文命中时必须打警告（否则「顺带提一句」会被当成「针对这件事的政策」）；
2. L2（这份决定动了哪些法规）只在 ≤5 部且人工抽样核验过时出现；
3. 没命中就返回空 dict，不渲染任何东西（R2：空结果不是结论）。
"""
from src import policy_ctx as PC


class _Cur(list):
    """pymongo 的 find() 返回 cursor，`.limit()` 是它的一部分——假对象也得有。"""

    def limit(self, n):
        return _Cur(self[:n])


class _FakeDB:
    def __init__(self, rows):
        self.rows = rows
        self.got = None

    def __getitem__(self, name):
        return self

    def find(self, q, proj=None):
        self.got = q
        return _Cur(self.rows)


def _row(title, body="", affects=None, verified=False):
    return {"title": title, "body": body, "affects": affects or [], "doc_no": "国发〔2026〕1号",
            "url": "https://x", "pubtime": "2026-01-01", "status": "pub",
            "fetched_at": "2026-12-07T00:00:00+00:00", "affects_verified": verified}


def test_title_hit_preferred_over_body_hit():
    db = _FakeDB([_row("关于规范预付卡的通知"), _row("十五五规划", body="高价彩礼治理")])
    ctx = PC.context(db, "预付卡")
    assert ctx["basis"] == "title"
    assert all("预付卡" in r["title"] for r in ctx["rows"])


def test_body_hit_is_flagged():
    db = _FakeDB([_row("十五五规划", body="高价彩礼治理")])
    ctx = PC.context(db, "彩礼")
    assert ctx["basis"] == "body"
    md = PC.section(ctx)
    assert "正文提及" in md and len(md.strip().splitlines()) == 1


def test_l2_requires_small_and_verified():
    small_unverified = [{"title": "某条例", "action": "repeal"}]
    db = _FakeDB([_row("关于废止预付卡条例的决定", affects=small_unverified, verified=False)])
    assert PC.context(db, "预付卡")["l2"] == []

    db2 = _FakeDB([_row("关于废止预付卡条例的决定", affects=small_unverified, verified=True)])
    assert len(PC.context(db2, "预付卡")["l2"]) == 1


def test_l2_skips_big_lists_even_if_verified():
    big = [{"title": "条例%d" % i, "action": "repeal"} for i in range(PC.MAX_L2 + 1)]
    db = _FakeDB([_row("关于废止部分预付卡法规的决定", affects=big, verified=True)])
    assert PC.context(db, "预付卡")["l2"] == []


def test_no_hit_returns_empty():
    assert PC.context(_FakeDB([]), "不存在的词") == {}
    assert PC.section({}) == ""
