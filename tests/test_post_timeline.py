"""单帖热度时间线的测试 —— 热度 / 账号广度 / 账号属性。

三层各自会怎么错，都不是抛异常，而是**静默给出错的数字**：

    账号聚合按条数而不是按 uid   → 翻页重叠把「9 个转发者」算成「18 个」
    `verified_type = -1` 没并进 normal → 普通人全进 other，属性分布失真
    缺字段写成 0                → 时间线上「没采」和「一个都没有」混为一谈
    watch 的 last_at 不初始化    → 关注列表满着，回访永远是 0 条，且不报错

所以每一条都按「错的时候会怎样」来钉。
"""
from __future__ import annotations

import contextlib
import io
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.mongo_store import MongoStore, default_uri                    # noqa: E402
from scripts.monitor import (_agg_accounts, _fan_bucket, _items_of,    # noqa: E402
                             _verified_kind)
from scripts.mongo_q import cmd_post                                   # noqa: E402


def _open() -> MongoStore | None:
    tag = uuid.uuid4().hex[:8]
    try:
        return MongoStore(default_uri(), "monitor_t_" + tag, line_suffix="_t_" + tag)
    except RuntimeError:
        print("    （MongoDB 连不上，跳过 —— 这不是通过，是没测）")
        return None


def _drop(db: MongoStore) -> None:
    try:
        for n in [db.db_name] + [ln + db.line_suffix for ln in ("whistle", "rumor", "spam")]:
            db.client.drop_database(n)
    finally:
        db.close()


# ---------------------------------------------------------------- 纯函数

def test_verified_kind_merges_minus_one():
    """-1 和 0 都是「无认证」。不并的话实测 9 个转发者里 8 个落进 other。"""
    assert _verified_kind(-1) == "normal"
    assert _verified_kind(0) == "normal"
    assert _verified_kind(None) == "normal"
    assert _verified_kind(1) == "person"
    assert _verified_kind(3) == "media"
    assert _verified_kind(220) == "star"
    assert _verified_kind("7") == "gov"
    # 没见过的认证类型不能算 normal —— 那会把「某类认证号」说成路人
    assert _verified_kind(99) == "other"


def test_fan_bucket_boundaries():
    """档位边界错一格，整个分布就偏。"""
    assert _fan_bucket(0) == "0-99"
    assert _fan_bucket(99) == "0-99"
    assert _fan_bucket(100) == "100-999"
    assert _fan_bucket(999) == "100-999"
    assert _fan_bucket(1000) == "1k-9.9k"
    assert _fan_bucket(9999) == "1k-9.9k"
    assert _fan_bucket(10000) == "10k-99k"
    assert _fan_bucket(99999) == "10k-99k"
    assert _fan_bucket(100000) == "100k+"
    # 取不到粉丝数是「未知」，不能和「0-99 的小号」混为一谈
    assert _fan_bucket(None) == "未知"


def test_agg_counts_accounts_not_rows():
    """同一 uid 出现两次只算一个人 —— 翻页重叠是这个函数的常态输入。"""
    items = [
        {"user": {"id": 1, "verified_type": -1, "followers_count": "113", "gender": "m"}},
        {"user": {"id": 1, "verified_type": 220, "followers_count": 999999,
                  "gender": "f"}},          # 同一个人，属性以第一次为准
        {"user": {"id": "2", "verified_type": 3, "followers_count": 12000, "gender": "f"}},
        {"user": {"id": 3}},                 # 没有属性字段
        {"user": {}},                        # 取不到 uid 的脏数据要丢掉
        {},
    ]
    uids, attrs = _agg_accounts(items)
    assert uids == {"1", "2", "3"}, uids
    assert attrs["uid_kinds"] == {"normal": 2, "media": 1}, attrs["uid_kinds"]
    assert attrs["fans"] == {"100-999": 1, "10k-99k": 1, "未知": 1}, attrs["fans"]
    # uid3 没有 gender → 记成 u（未知），不要静默丢掉这个人
    assert attrs["genders"] == {"m": 1, "f": 1, "u": 1}, attrs["genders"]


def test_agg_without_gender_for_comments():
    """评论者的 user 里没有 gender 字段，不能因此把所有人都记成 u。"""
    _, attrs = _agg_accounts([{"user": {"id": 5, "verified_type": -1}}],
                             with_gender=False)
    assert attrs["genders"] == {}
    assert attrs["uid_kinds"] == {"normal": 1}


def test_items_of_both_payload_shapes():
    """`{data:[...]}` 和 `{data:{data:[...]}}` 两种形状都要吃。"""
    assert _items_of({"data": [{"a": 1}]}) == [{"a": 1}]
    assert _items_of({"data": {"data": [{"a": 2}]}}) == [{"a": 2}]
    assert _items_of({"ok": 0, "data": []}) == []
    assert _items_of({}) == []
    assert _items_of(None) == []


# ---------------------------------------------------------------- 入库

def test_add_post_stats_keeps_breadth_and_attrs():
    db = _open()
    if not db:
        return
    try:
        db.add_post_stats("m1", {
            "reposts": 1056, "comments": 3824, "likes": 48588,
            "n_reposters": 18, "n_commenters": 10, "n_both": 3,
            "uid_kinds": {"normal": 15, "media": 3},
            "fans": {"0-99": 6, "1k-9.9k": 12},
            "genders": {"m": 9, "f": 9},
        })
        p = db.post_growth("m1")[0]
        assert p["reposts"] == 1056, p
        assert p["n_reposters"] == 18, p
        assert p["n_commenters"] == 10, p
        assert p["n_both"] == 3, p
        assert p["uid_kinds"] == {"normal": 15, "media": 3}, p
        assert p["fans"] == {"0-99": 6, "1k-9.9k": 12}, p
        assert p["genders"] == {"m": 9, "f": 9}, p
    finally:
        _drop(db)


def test_absent_fields_stay_absent():
    """没采到的字段不要写成 0 —— 0 是「查过，一个没有」，缺失是「没采」。"""
    db = _open()
    if not db:
        return
    try:
        db.add_post_stats("m1", {"reposts": 1, "comments": 0, "likes": 0})
        p = db.post_growth("m1")[0]
        for k in ("n_reposters", "n_commenters", "n_both", "uid_kinds", "fans"):
            assert k not in p, f"{k} 不该出现：{p}"
        # 帖本身也一样：没带属性的帖不能变成「无认证 / 0 粉丝」
        db.add_posts([{"mid": "m2", "uid": "u1", "text": "t"}], topic="T")
        cur = db.posts.find_one({"mid": "m2"})
        assert "verified_type" not in cur, cur
        assert "followers" not in cur, cur
    finally:
        _drop(db)


def test_post_stats_not_deduped():
    """同一个 mid 写两次要留两个点 —— 时间线就是靠这些点连出来的。"""
    db = _open()
    if not db:
        return
    try:
        db.add_post_stats("m1", {"reposts": 100})
        db.add_post_stats("m1", {"reposts": 160})
        pts = db.post_growth("m1")
        assert len(pts) == 2, pts
        # post_growth 是倒序（最新在前），cmd_post 会自己翻过来
        assert [p["reposts"] for p in pts] == [160, 100], pts
    finally:
        _drop(db)


# ---------------------------------------------------------------- 关注队列

def test_watch_queue_lifecycle():
    db = _open()
    if not db:
        return
    try:
        db.watch("m1", topic="女司机", why="hot")
        db.watch("m1", topic="女司机", why="hit")     # 重复加不该变成两条
        assert len(db.watch_list()) == 1, db.watch_list()
        # 刚加的帖 last_at=0，必须立刻排队 —— 初始化成缺失就是永远排不进来
        rows = db.watched(limit=10)
        assert [r["mid"] for r in rows] == ["m1"], rows
        db.mark_watched("m1")
        # 刚回访过，10 分钟窗口内不该再被挑中
        assert db.watched(limit=10, gap_s=600) == []
        # 窗口设 0 就立刻又能挑到
        assert [r["mid"] for r in db.watched(limit=10, gap_s=0)] == ["m1"]
        assert db.watch_list()[0]["rounds"] == 1
        db.unwatch("m1")
        assert db.watch_list() == []
    finally:
        _drop(db)


def test_watched_prefers_hot_posts():
    """热度优先于「谁先入队」—— 否则一条 0 转发的帖会把 5 万赞的帖挤到后面。"""
    db = _open()
    if not db:
        return
    try:
        db.watch("cold", heat=5)
        db.watch("hot", heat=1000)
        db.watch("warm", heat=10)
        order = [r["mid"] for r in db.watched(limit=3, gap_s=0)]
        assert order == ["hot", "warm", "cold"], order
    finally:
        _drop(db)


def test_watch_heat_updates_and_hit_flag_sticks():
    """热度每轮都要更新（帖会变冷）；「被检测命中」是独立标记，不能被 hot 盖掉。

    这条钉的是 `$set` / `$setOnInsert` 路径冲突：把 why 放进两边，MongoDB 报错、
    异常被吞，表现是「命中标记永远打不上，且没有任何报错」。
    """
    db = _open()
    if not db:
        return
    try:
        db.watch("m1", topic="T", why="hot", heat=5)
        db.watch("m1", topic="T", why="hit", heat=7)
        db.watch("m1", topic="T", why="hot", heat=9)
        w = db.watch_list()[0]
        assert w["heat"] == 9, w
        assert w["why"] == "hot", w          # 首次原因保留
        assert w["hit"] is True, w           # 命中标记保留
        assert w["topic"] == "T", w
    finally:
        _drop(db)


def test_watched_oldest_first():
    """按上次回访时间升序 —— 最久没看的先看，不然热帖永远轮不到。"""
    db = _open()
    if not db:
        return
    try:
        for mid in ("a", "b", "c"):
            db.watch(mid)
        db.mark_watched("a")           # a 刚看过
        order = [r["mid"] for r in db.watched(limit=3, gap_s=0)]
        assert order[-1] == "a", order
        assert set(order[:2]) == {"b", "c"}, order
    finally:
        _drop(db)


# ---------------------------------------------------------------- 视图

class _Args:
    def __init__(self, mid: str, n: int = 10):
        self.mid = mid
        self.n = n


def _render(db: MongoStore, mid: str, n: int = 10) -> str:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        cmd_post(default_uri(), db.db_name, _Args(mid, n))
    return buf.getvalue()


def test_view_prints_dash_when_not_sampled():
    db = _open()
    if not db:
        return
    try:
        db.add_posts([{"mid": "m1", "uid": "u1", "text": "正文",
                       "reposts": 100, "comments": 5, "likes": 9}], topic="T")
        db.add_post_stats("m1", {"reposts": 100, "comments": 5, "likes": 9})
        out = _render(db, "m1")
        assert "转发者" in out and "评论者" in out, out
        assert "-" in out, out
        # 只有一个点，不该编出增速
        assert "折合每小时" not in out, out
    finally:
        _drop(db)


def test_add_post_stats_keeps_sample_depth():
    """抽样深度必须跟着点一起存 —— 页数从 1 调到 2，转发者数会从 9 跳到 18。"""
    db = _open()
    if not db:
        return
    try:
        db.add_post_stats("m1", {"reposts": 10, "n_reposters": 18,
                                 "repost_pages": 2, "n_commenters": 10,
                                 "comment_pages": 1})
        p = db.post_growth("m1")[0]
        assert p["repost_pages"] == 2, p
        assert p["comment_pages"] == 1, p
    finally:
        _drop(db)


def test_view_refuses_to_compare_different_sample_depth():
    """1 页 → 2 页不是「扩散了一倍」，这种曲线一条都不能画出来。"""
    db = _open()
    if not db:
        return
    try:
        db.add_posts([{"mid": "m1", "uid": "u1", "text": "正文",
                       "reposts": 100}], topic="T")
        db.add_post_stats("m1", {"reposts": 100, "n_reposters": 9, "repost_pages": 1})
        db.add_post_stats("m1", {"reposts": 100, "n_reposters": 18, "repost_pages": 2})
        out = _render(db, "m1")
        assert "抽样页数不同" in out, out
        assert "+9" not in out, out
    finally:
        _drop(db)


def test_view_shows_delta_and_attrs():
    db = _open()
    if not db:
        return
    try:
        db.add_posts([{"mid": "m1", "uid": "u1", "text": "正文",
                       "reposts": 100, "comments": 5, "likes": 9}], topic="T")
        db.add_post_stats("m1", {"reposts": 100, "comments": 5, "likes": 9,
                                 "n_reposters": 9, "n_commenters": 8,
                                 "repost_pages": 2, "uid_kinds": {"normal": 9}})
        db.add_post_stats("m1", {"reposts": 107, "comments": 31, "likes": 322,
                                 "n_reposters": 18, "n_commenters": 10, "n_both": 2,
                                 "repost_pages": 2,
                                 "uid_kinds": {"normal": 15, "star": 2, "media": 1},
                                 "fans": {"0-99": 6, "100-999": 9, "1k-9.9k": 3},
                                 "genders": {"m": 11, "f": 7}})
        out = _render(db, "m1")
        assert "+7" in out, out                  # 转发增量
        assert "账号属性" in out, out
        assert "star 2" in out and "media 1" in out, out
        assert "0-99 6" in out, out
        assert "转发者 9 → 18（+9）" in out, out
    finally:
        _drop(db)


def test_view_handles_unknown_post():
    """查一个库里没有的 mid 要给出怎么补数据，而不是 KeyError。"""
    db = _open()
    if not db:
        return
    try:
        out = _render(db, "nope")
        assert "库里没有这条帖" in out, out
    finally:
        _drop(db)
