"""协同度分位（`src/coord.py`）的单元测试。

**模块级函数**，不用 unittest.TestCase —— 本仓库的 runner 只收模块顶层 `test_*`
（用 TestCase 会「通过 0」，R10）。只测纯函数与「缺失怎么表达」，
不写死分布数字（R5）。
"""

from src import coord as C


def _rows(n, t0=1_790_000_000.0, gap=3600.0, text="同一条转发文案占位内容超过八个字"):
    return [{"uid": str(10000 + i), "name": "用户%d" % i,
             "text": "%s%d" % (text, i), "when_ts": t0 + i * gap} for i in range(n)]


def test_bucket_bounds():
    assert C._bucket_of(4) == "4~19"
    assert C._bucket_of(19) == "4~19"
    assert C._bucket_of(20) == "20~49"
    assert C._bucket_of(149) == "50~149"
    assert C._bucket_of(150) == "150+"
    assert C._bucket_of(99999) == "150+"


def test_empty_is_zero_not_crash():
    m = C.metrics([])
    assert m["n_posts"] == 0
    assert m["rate"] is None          # 缺失不是 0（R7）
    assert m["media_share"] is None


def test_rate_uses_robust_span():
    m = C.metrics(_rows(20, gap=3600.0))          # 每小时一条
    assert abs(m["rate"] - 1.0) <= 0.3, m["rate"]


def test_outlier_does_not_blow_up_rate():
    """一条一年前的离群帖不能把「帖/小时」压到 0（旧版算过 1131 帖/小时）。"""
    rs = _rows(20, gap=3600.0)
    rs[0]["when_ts"] = rs[0]["when_ts"] - 365 * 86400
    m = C.metrics(rs)
    assert 0.5 <= m["rate"] <= 4.0, m["rate"]


def test_span_floor_is_window():
    """12 帖挤在 30 秒里 → 跨度按 10 分钟算；且这时的「帖/小时」是抓取形状，
    不该给数（2026-12-10 起契约：跨度 <30 分钟 → rate=None + rate_why）。"""
    m = C.metrics(_rows(12, gap=3.0))
    assert m["span_h"] >= C.BURST_MIN / 60.0 - 1e-6
    assert m["rate"] is None, m["rate"]
    assert "抓回来" in (m.get("rate_why") or ""), m.get("rate_why")


def test_rate_needs_enough_posts():
    assert C.metrics(_rows(5, gap=3600.0))["rate"] is None


def test_media_share_counts_names():
    rs = _rows(10)
    rs[0]["name"] = "人民日报"
    rs[1]["name"] = "某某市公安局"
    m = C.metrics(rs)
    assert abs(m["media_share"] - 0.2) < 1e-6, m["media_share"]


def test_pct_basic():
    vals = [1.0, 2.0, 3.0, 4.0]
    assert C._pct(vals, 0.0) == 0.0
    assert C._pct(vals, 5.0) == 100.0
    # 平局取中点（2.0 之前有 1 个、≤2.0 有 2 个 → 37.5，不是 50）
    assert C._pct(vals, 2.0) == 37.5
    assert C._pct([], 1.0) == -1.0     # 空分布返回 -1（不可用），不是 0


def test_pct_ties_take_midpoint():
    """大面积 0% 同稿的桶里，0 应给 P50 而不是「74% 的样本 ≤ 0 → P74」。"""
    vals = [0.0] * 70 + [0.1] * 20 + [0.5] * 10
    p = C._pct(vals, 0.0)
    assert p == 35.0, p          # 中点法（midrank）：(0 + 70) / 2 / 100


def test_baseline_keeps_two_denominators():
    us = [{"word": "w%d" % i, "day": "20261210", "n_posts": 12 + (i % 5),
           "n_uids": 10, "copy_n": 1, "copy_share": 0.01 * (i % 5),
           "peak_n": 3, "span_h": 2.0,
           "rate": (5.0 + i) if i % 3 else None, "media_share": 0.0}
          for i in range(30)]
    base = C.baseline(us)
    b = C._bucket_of(12)
    want = [u for u in us if C._bucket_of(u["n_posts"]) == b]
    assert base[b]["n"] == len(want)
    # rate 缺失的那部分单独记分母（不是把 None 当 0 混进去）
    assert base[b]["n_rate"] == len([u for u in want if u["rate"] is not None])
    assert base[b]["n_rate"] < base[b]["n"]


def test_line_no_data_is_empty():
    assert C.line({}) == ""


def test_line_unmeasurable_says_so():
    res = {"coord_pct": 88.0, "bucket": "20~49", "n_peers": 30, "copy_n": 4,
           "copy_share": 0.1, "rate": None, "peak_n": 5, "span_h": 0.5,
           "media_share": None, "peers_q": {"copy": [0, 0.1, 0.2, 0.3], "rate": None}}
    txt = C.line(res)
    assert "P88" in txt
    assert "不可测" in txt                    # 不印「0 帖/小时」
    assert "不是「有人操纵的概率」" in txt


def test_line_renders_rate_when_available():
    res = {"coord_pct": 61.0, "bucket": "50~149", "n_peers": 40, "copy_n": 12,
           "copy_share": 0.16, "rate": 33.0, "peak_n": 20, "span_h": 3.2,
           "media_share": 0.21,
           "peers_q": {"copy": [0.04, 0.09, 0.14, 0.17], "rate": [24.0, 61.0, 79.0, 91.0]}}
    txt = C.line(res)
    assert "33 帖/小时" in txt
    assert "21%" in txt
    assert "P61" in txt


def test_reorder_puts_coord_after_conclusion():
    """协同度段要排在「结论」之后（2026-12-10 用户定），不能落到卡尾。"""
    from src.evidence.sources import buzz as B
    md = chr(10).join([
        "## 9. 协同度（同量级对比）", "", "> x", "",
        "## 1. 结论", "", "> y", "",
        "## 5. 首发时序（同一件事的时间线）", "", "> z", "",
    ])
    out = B.reorder(md)
    i_c = out.index("协同度（同量级对比）")
    i_k = out.index("结论")
    i_f = out.index("首发时序")
    assert i_k < i_c < i_f, (i_k, i_c, i_f)
