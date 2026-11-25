"""评论协同检测的口径测试（`tests/_runner.py` 只认模块级 test_* 函数）。"""

from src import comments as C


def test_norm_strips_tags_and_space():
    """表情是 <img alt=心 ...>，不剥标签时所有「只发表情」的评论会归一化成同一串。"""
    assert C.norm("你好 <img alt=心 src='x'> 啊") == "你好啊"
    assert C.norm("a\n b\tc") == "abc"


def test_scan_needs_three_conditions():
    """同句 + 同窗 + 成团，缺一条都不算。"""
    base = 1_700_000_000.0
    rows = [
        {"uid": "1", "name": "a", "text": "这条新闻看着就不对劲", "norm": "这条新闻看着就不对劲", "at": base, "likes": 0},
        {"uid": "2", "name": "b", "text": "这条新闻看着就不对劲", "norm": "这条新闻看着就不对劲", "at": base + 120, "likes": 0},
    ]
    g = C.scan(rows)
    assert len(g) == 1 and g[0]["n_uids"] == 2


def test_scan_rejects_single_account():
    """一个号刷两遍不是协同。"""
    base = 1_700_000_000.0
    rows = [
        {"uid": "1", "name": "a", "text": "同一个人说了两次这句", "norm": "同一个人说了两次这句", "at": base, "likes": 0},
        {"uid": "1", "name": "a", "text": "同一个人说了两次这句", "norm": "同一个人说了两次这句", "at": base + 30, "likes": 0},
    ]
    assert C.scan(rows) == []


def test_scan_rejects_wide_span():
    """同一句隔几小时 = 口癖/复读，不是同一批人一起动手。"""
    base = 1_700_000_000.0
    rows = [
        {"uid": "1", "name": "a", "text": "丢人丢到国外去了", "norm": "丢人丢到国外去了", "at": base, "likes": 0},
        {"uid": "2", "name": "b", "text": "丢人丢到国外去了", "norm": "丢人丢到国外去了", "at": base + 2432, "likes": 0},
    ]
    assert C.scan(rows) == []


def test_scan_ignores_short_text():
    """「6」「8」这种单字评论占了语料一大半，不能进同句比对。"""
    base = 1_700_000_000.0
    rows = [
        {"uid": "1", "name": "a", "text": "6", "norm": "6", "at": base, "likes": 0},
        {"uid": "2", "name": "b", "text": "6", "norm": "6", "at": base + 5, "likes": 0},
    ]
    assert C.scan(rows) == []


def test_rows_of_parses_dict_payload():
    """comments_web 回的是 dict（曾被按 tuple 解包，报 too many values to unpack）。"""
    payload = {"ok": 1, "data": [
        {"id": 11, "user": {"id": 7, "screen_name": "某人", "followers_count": "1.2万"},
         "text": "这条评论有八个字以上", "created_at": 1_700_000_000, "like_counts": 3},
    ]}
    rows = C.rows_of(payload)
    assert len(rows) == 1
    assert rows[0]["uid"] == "7" and rows[0]["cid"] == "11"
    assert rows[0]["norm"] == "这条评论有八个字以上"
    assert rows[0]["at"] == 1_700_000_000.0


def test_rows_of_skips_empty():
    """没 uid 或没正文的行直接丢，不静默写脏数据。"""
    payload = {"data": [{"id": 1, "user": {}, "text": "有字但没号"},
                        {"id": 2, "user": {"id": 9}, "text": ""}]}
    assert C.rows_of(payload) == []
