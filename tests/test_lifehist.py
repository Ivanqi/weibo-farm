"""词条生命史（src/evidence/lifehist.py）的模块级测试。

注意：本仓库的 runner 只认模块顶层 `test_*` 函数，`unittest.TestCase` 会「通过 0」（R10）。
"""

from src import times as T
from src.evidence import lifehist as LH


class _Cur(list):
    """假游标：真代码会 `.limit(n)`，list 没有这个方法（踩过一次 AttributeError）。"""

    def limit(self, n):
        return _Cur(self[:n])


class _Coll:
    def __init__(self, rows):
        self.rows = rows

    def find(self, q=None, proj=None):
        rows = list(self.rows)
        if q and "word" in q:
            rows = [r for r in rows if r.get("word") == q["word"]]
        return _Cur(rows)


class _DB:
    def __init__(self, items=None, posts=None):
        self.client = {"monitor": {"hot_items": _Coll(items or []),
                                   "hot_posts": _Coll(posts or [])}}


def _item(word, ts, rank):
    # 库里 ts / rank 都是**字符串**（2026-12-10 实测），测试必须还原这个形态
    return {"word": word, "ts": str(ts), "rank": str(rank)}


def _post(word, when, name="某人", mid="1", reposts="0", likes="0"):
    return {"word": word, "when_ts": str(when), "ts": str(when + 600),
            "name": name, "uid": mid, "mid": mid,
            "reposts": reposts, "likes": likes}


def test_birth_reads_string_ts_and_ranks():
    now = T.now()
    db = _DB(items=[_item("甲事件", now - 7200, 9), _item("甲事件", now - 3600, 3)],
             posts=[_post("甲事件", now - 9000)])
    b = LH.birth(db, "甲事件")
    assert b["n_items"] == 2, b
    assert b["n_posts"] == 1, b
    assert b["first_item_rank"] == 9, b          # 最早那次是第 9 名
    assert b["best_rank"] == 3, b


def test_board_lag_is_positive_when_post_came_first():
    now = T.now()
    db = _DB(items=[_item("乙事", now - 3600, 5)], posts=[_post("乙事", now - 7200)])
    b = LH.birth(db, "乙事")
    assert b["board_lag_h"] == 1.0, b            # 发帖比上榜早 1 小时


def test_no_data_returns_empty_not_fake_zero():
    """一条数据都没有 → {}（调用方据此印「没算出来」），不能返回全 0 冒充「没上过榜」（R2）。"""
    assert LH.birth(_DB(), "没有这个词") == {}
    assert LH.build(_DB(), "没有这个词", []) == {}


def test_relay_ranks_by_reposts_and_counts_official():
    rows = [_post("丙", 0, name="人民日报", mid="1", reposts="5"),
            _post("丙", 0, name="小明", mid="2", reposts="900"),
            _post("丙", 0, name="同一个人", mid="2", reposts="1")]
    r = LH.relay(rows, cap=2)
    assert [t["name"] for t in r["top"]][0] == "小明", r
    assert r["n"] == 3, r
    assert r["official"] == 1, r                 # 人民日报算媒体；同一 uid 不重复计入 top


def test_counter_finds_opposite_item_in_same_family():
    split = {"frag": "谷爱凌", "examples": ["谷爱凌口碑反转", "谷爱凌火力全开了"]}
    assert LH.counter(split, "谷爱凌口碑反转") == ["谷爱凌火力全开了"]
    assert LH.counter(split, "谷爱凌火力全开了") == ["谷爱凌口碑反转"]
    # 没有评价词时不硬凑（宁可不印，也不猜方向）
    assert LH.counter({"frag": "谷爱凌", "examples": ["谷爱凌今天训练"]},
                      "谷爱凌今天训练") == []


def test_section_always_states_what_it_cannot_say():
    now = T.now()
    db = _DB(items=[_item("丁", now - 3600, 2)], posts=[_post("丁", now - 7200)])
    h = LH.build(db, "丁", [_post("丁", now - 7200, reposts="7")],
                 {"frag": "丁", "examples": ["丁出事了", "丁大获成功"]})
    md = LH.section(h)
    assert "这个词条是怎么来的" in md, md
    assert "不能说的" in md, md                  # 边界必须印在卡上
    assert "首次" not in md or "第一次出现在榜上" in md


def test_line_when_not_on_board_says_so():
    """词条不在 hot_items 里（直搜/哨点捞到的）要说清楚，不能默默不印。"""
    now = T.now()
    db = _DB(items=[], posts=[_post("戊", now - 3600)])
    h = LH.build(db, "戊", [])
    md = "\n".join(LH.lines(h))
    assert "没有这个词条" in md, md


def test_first_post_falls_back_to_sample_and_says_so():
    """hot_posts 里没有这个词的行时，用本卡样本最早一条兜底，但必须标「本卡样本里」。"""
    now = T.now()
    db = _DB(items=[_item("己", now - 3600, 8)], posts=[])
    rows = [_post("己", now - 7200, name="张三", mid="9"), _post("己", now - 3000, name="李四", mid="8")]
    h = LH.build(db, "己", rows)
    assert h["first_post_name"] == "张三", h
    assert h["first_post_src"] == "sample", h
    assert "本卡样本里最早" in "\n".join(LH.lines(h))


def test_counter_from_board_finds_opposite_item():
    """走 evidence_buzz 时 split 是空的，对冲要靠 hot_items 直接查（2026-12-10 实测漏印）。"""
    now = T.now()
    db = _DB(items=[_item("谷爱凌火力全开了", now - 3600, 2),
                    _item("谷爱凌从被质疑到捐款第二", now - 3000, 5)],
             posts=[_post("谷爱凌火力全开了", now - 7200)])
    got = LH.counter_from_board(db, "谷爱凌火力全开了")
    assert got == ["谷爱凌从被质疑到捐款第二"], got
    h = LH.build(db, "谷爱凌火力全开了", [_post("谷爱凌火力全开了", now - 7200)])
    assert "对冲" in "\n".join(LH.lines(h))


def test_late_first_post_is_labelled_as_sampling_start():
    """词条先上榜、帖后抓到 —— 不能把抓到的第一条帖写成「事件的第一条帖」。"""
    now = T.now()
    db = _DB(items=[_item("庚", now - 7200, 3)], posts=[_post("庚", now - 3600)])
    md = "\n".join(LH.lines(LH.build(db, "庚", [])))
    assert "采样起点" in md, md
