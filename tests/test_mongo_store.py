"""MongoStore 的接口对齐测试。

钉的东西只有一个主题：**换后端不能改变语义**。

`scripts/monitor.py` 从 `MonitorDB`（SQLite）切到 `MongoStore`（MongoDB）时，
只改了构造那一行 —— 这意味着两边的 19 个方法必须逐条同语义。任何一条语义偏了，
表现都不是崩溃，而是**静默给出错误的数字**：

    - `add_posts` 变成覆盖写 → 同一 mid 重复入库计数翻倍（对账永远对不上）
    - `unseen` 用错判据      → 检测器每轮重跑全量，省不下的算力
    - `save_verdict` 不是 upsert → 同一条帖同一次检测留下几十条历史
    - `flagged` 用 INNER 语义 → 跨帖结果（挂 `__topic__议题` 伪 mid）永远查不出来
    - `start_run` 不自增      → 每轮 run_id 都是 0，轮次统计归零

这些都不会报错。所以这里每条都拿「跑两次 / 换顺序 / 查反向」来验。

MongoDB 连不上时这些函数直接返回（本机没装也可以跑其余测试），
但会打印一行提示，别让它悄悄变成「测过了」。
"""
from __future__ import annotations

import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.mongo_store import MongoStore, coll_of, default_db, default_uri   # noqa: E402

METHODS = ("add_posts", "posts_of", "unseen", "count_posts", "save_verdict",
           "verdicts_of", "flagged", "cursor", "set_cursor", "pulled_seeds",
           "mark_seed", "seed_stats", "start_run", "end_run", "recent_runs",
           "stats", "add_detections", "add_rounds", "close")


def _open() -> MongoStore | None:
    """每轮都用一个随机库名 —— 测试之间不共享状态，也不会碰到真正的 monitor 库。"""
    tag = uuid.uuid4().hex[:8]
    name = "monitor_t_" + tag
    try:
        # line_suffix 同样要隔离 —— 检测明细写的是 `client[线][日]`，
        # 不隔离的话测试会往真正的 whistle / rumor / spam 库里写记录。
        db = MongoStore(default_uri(), name, line_suffix="_t_" + tag)
    except RuntimeError:
        print("    （MongoDB 连不上，跳过 —— 这不是通过，是没测）")
        return None
    return db


def _drop(db: MongoStore) -> None:
    """删掉这个测试用到的**所有**库：随机命名的 monitor 库 + 带 suffix 的线库。

    只删 `db_name` 不够 —— `add_detections` 写到 `client[线 + suffix][日]`，
    那是另外几个库。漏掉的话每跑一次测试就多三个 `whistle_t_xxx` 库，
    现场实测攒了 20 个。
    """
    try:
        names = [db.db_name] + [ln + db.line_suffix for ln in ("whistle", "rumor", "spam")]
        for n in names:
            db.client.drop_database(n)
    finally:
        db.close()


# ---------------------------------------------------------------- 接口面

def test_store_has_all_methods():
    """19 个方法一个不能少 —— 少一个 monitor.py 就在运行时 AttributeError，
    而且只在跑到那个分支时才炸（比如只在有警报时才调 flagged）。"""
    for m in METHODS:
        assert hasattr(MongoStore, m), f"MongoStore 缺 {m}"


def test_store_is_drop_in_for_monitor_db():
    """两个后端的方法名集合必须一致。MonitorDB 多出来的（如果有）不影响，
    但 MongoStore 不能少。"""
    from src.monitor_db import MonitorDB
    need = {m for m in dir(MonitorDB) if not m.startswith("_") and callable(getattr(MonitorDB, m))}
    have = {m for m in dir(MongoStore) if not m.startswith("_") and callable(getattr(MongoStore, m))}
    missing = need - have
    assert not missing, f"MongoStore 缺 MonitorDB 有的方法：{sorted(missing)}"


# ---------------------------------------------------------------- posts

def test_add_posts_only_counts_new():
    """同一 mid 第二次不该再加。这是对账的基准 —— 翻了倍说明变成了覆盖写。"""
    db = _open()
    if db is None:
        return
    try:
        row = {"mid": "m1", "text": "卫生巾长度缩水", "uid": "u1", "topic": "卫生巾"}
        assert db.add_posts([row], "卫生巾") == 1
        assert db.add_posts([row], "卫生巾") == 0        # 幂等
        assert db.count_posts() == 1
    finally:
        _drop(db)


def test_add_posts_does_not_overwrite_text():
    """旧正文不能被覆盖。

    微博会改文（删图、补一句「已更正」），但旧正文已经检测过并写了 verdict。
    覆盖掉的话，「这条帖当时的原文是什么」这条证据链就断了 ——
    事后无法解释「为什么它当时被判成谣言」。
    """
    db = _open()
    if db is None:
        return
    try:
        db.add_posts([{"mid": "m1", "text": "原文"}], "t")
        db.add_posts([{"mid": "m1", "text": "改过的"}], "t")
        got = db.posts_of("t", limit=10)
        assert len(got) == 1
        assert got[0]["text"] == "原文"
    finally:
        _drop(db)


def test_posts_carry_three_times():
    """三个时间必须同时落库：发布 / 抓取 / 检测。

    只留一个就看不出「这条帖哪天发的、哪天抓的、哪天判的」。
    这条在 to_mongo 里验过一次，这里是验**实时写入路径**也补上了。
    """
    db = _open()
    if db is None:
        return
    try:
        db.add_posts([{"mid": "m1", "text": "x",
                       "when": "Fri Nov 06 22:56:19 +0800 2026"}], "t")
        p = db.posts_of("t", limit=1)[0]
        assert p["when_ts"] > 0, "原时间没解析"
        assert p["when_iso"].startswith("2026-11-06")
        assert p.get("fetched_at", 0) > 0, "抓取时间没落"
        assert p.get("fetched_iso")
    finally:
        _drop(db)


def test_posts_bad_time_is_zero_not_missing():
    """解析不出来给 0，不删字段 —— 0 能参与排序统计，缺字段每次查都要判 $exists。"""
    db = _open()
    if db is None:
        return
    try:
        db.add_posts([{"mid": "m1", "text": "x", "when": "不知道什么时候"}], "t")
        p = db.posts_of("t", limit=1)[0]
        assert p["when_ts"] == 0
        assert p["when_iso"] == ""
    finally:
        _drop(db)


# ---------------------------------------------------------------- unseen

def test_unseen_excludes_already_checked():
    """`unseen(module)` 是增量的核心。它要的是「这个模块还没看过」的帖，
    不是「没被任何模块看过」的帖 —— 每个检测器独立推进自己的游标。"""
    db = _open()
    if db is None:
        return
    try:
        db.add_posts([{"mid": "a", "text": "1"}, {"mid": "b", "text": "2"}], "t")
        assert len(db.unseen("presup")) == 2
        db.save_verdict("a", "presup", 0.9, "有预设", {})
        assert len(db.unseen("presup")) == 1              # a 已看过
        assert len(db.unseen("irony")) == 2               # irony 还没看过 a
    finally:
        _drop(db)


def test_save_verdict_is_upsert():
    """同 (mid, module) 只留一条，后写的覆盖前写的。

    不是 `(mid, module, at)` —— 那样同一条帖会攒几十条历史，
    `unseen` 和 `flagged` 都要先挑最新的那条，每处都得写一遍，早晚有一处忘。
    """
    db = _open()
    if db is None:
        return
    try:
        db.add_posts([{"mid": "a", "text": "1"}], "t")
        db.save_verdict("a", "presup", 0.3, "无", {})
        db.save_verdict("a", "presup", 0.9, "有预设", {"k": 1})
        # verdicts_of 返回 {module: doc}，不是 list —— 两个后端都是这个形状，
        # 「按 module 取一条」是调用方的事，别在 db 层做过滤
        got = db.verdicts_of("a")
        assert "presup" in got
        assert abs(got["presup"]["score"] - 0.9) < 1e-9
        assert got["presup"]["verdict"] == "有预设"
    finally:
        _drop(db)


# ---------------------------------------------------------------- flagged

def test_flagged_finds_cross_post_rows():
    """跨帖结果挂的是伪 mid `__topic__议题`，posts 表里没有这一行。

    SQLite 版用 `JOIN posts` 时整批静默丢掉（不报错、返回空），
    `--status` 的「最近的狗哨警报」永远是空的。这条钉住它必须是 LEFT 语义。
    """
    db = _open()
    if db is None:
        return
    try:
        db.save_verdict("__topic__彩礼", "whistle", 2.0, "疑似狗哨",
                        {"topic": "彩礼", "targets": ["张某"]})
        got = db.flagged("whistle", limit=5)
        assert len(got) == 1, "跨帖结果被丢了"
        assert got[0].get("topic") == "彩礼" or got[0]["detail"].get("topic") == "彩礼"
    finally:
        _drop(db)


def test_flagged_excludes_non_hit():
    """`flagged` 只看命中，不是「所有有分数的」。"""
    db = _open()
    if db is None:
        return
    try:
        db.add_posts([{"mid": "a", "text": "1"}, {"mid": "b", "text": "2"}], "t")
        # verdicts 表没有 hit 列 —— 两个后端的 flagged 都用 score > 0 判。
        # 各检测器自己给的 hit 只在 detectors 层用（那里才有「-1 = 测不了」的语义），
        # 落库时 score 已经是那个口径了。
        db.save_verdict("a", "presup", 0.9, "有预设", {})
        db.save_verdict("b", "presup", -1.0, "测不了", {})     # -1 不该被捡出来
        db.save_verdict("c", "presup", 0.0, "无", {})
        got = db.flagged("presup", limit=10)
        assert len(got) == 1, f"捞出 {len(got)} 条"
        assert got[0]["mid"] == "a"
    finally:
        _drop(db)


# ---------------------------------------------------------------- cursor / seeds

def test_cursor_roundtrip():
    """游标要能原样取回。取不回就等于每轮从第一页重抓。"""
    db = _open()
    if db is None:
        return
    try:
        # 空游标返回的是带默认值的 dict，不是 {} —— 调用方直接 c["last_page"]
        # 就不用先判 key 在不在
        c0 = db.cursor("女司机")
        assert c0["last_page"] == 0 and c0["rounds"] == 0
        db.set_cursor("女司机", last_page=3, rounds=7)
        c = db.cursor("女司机")
        assert c.get("last_page") == 3
        assert c.get("rounds") == 7
    finally:
        _drop(db)


def test_seed_cooldown_survives():
    """拉过的种子要能查出来，否则 15 分钟一轮会把同一条转发链反复拉。"""
    db = _open()
    if db is None:
        return
    try:
        assert db.pulled_seeds(since_h=6) == set()
        db.mark_seed("s1", "女司机", "keyword", n_got=19)
        assert "s1" in db.pulled_seeds(since_h=6)
        st = db.seed_stats()
        assert st["seeds"] == 1
    finally:
        _drop(db)


def test_seed_out_of_window_not_pulled():
    """超出冷却窗口就不再算「拉过」。

    注意不能拿 `since_h=0` 测边界 —— Windows 上写入和读取的 time.time()
    可能落在同一刻度（~15ms），`pulled >= now` 判不出来。
    直接把时间改成一天前。
    """
    db = _open()
    if db is None:
        return
    try:
        db.mark_seed("s1", "t", "keyword", n_got=1)
        db.db["seeds"].update_one({"mid": "s1"}, {"$set": {"pulled": time.time() - 86400}})
        assert "s1" not in db.pulled_seeds(since_h=6)
        assert "s1" in db.pulled_seeds(since_h=48)
    finally:
        _drop(db)


# ---------------------------------------------------------------- runs

def test_run_id_increments():
    """Mongo 没有自增主键，要自己发。全是 0 的话轮次统计直接归零。"""
    db = _open()
    if db is None:
        return
    try:
        a = db.start_run()
        b = db.start_run()
        assert b == a + 1, f"{a} → {b}"
        db.end_run(b, 10, 20, 3, "", {})
        assert db.recent_runs(5)[0]["id"] == b
    finally:
        _drop(db)


def test_add_rounds_keeps_every_round():
    """rounds 是要看趋势的，同一议题多轮不能覆盖。

    和 `verdicts` 的区别就在这：verdicts 按 (mid, module) 只留最新，
    rounds 要的是「第 3 轮判成什么、第 4 轮又判成什么」这条时间线。
    """
    db = _open()
    if db is None:
        return
    try:
        rid = db.start_run()
        db.add_rounds(rid, [{"topic": "彩礼", "module": "whistle", "score": 1.0}])
        db.add_rounds(rid, [{"topic": "彩礼", "module": "whistle", "score": 2.0}])
        assert db.db["rounds"].count_documents({}) == 2
    finally:
        _drop(db)


# ---------------------------------------------------------------- detections

def test_add_detections_upsert_by_fingerprint():
    """`{module}_{day}` 平铺改成 `{线}.{day}` 之后，集合名就是日期。"""
    db = _open()
    if db is None:
        return
    day = db.day
    coll = db.client["whistle" + db.line_suffix][day]
    try:
        row = {"mid": "a", "hit": True, "score": 0.9}
        n_all, n_hit = db.add_detections("presup", [row], "t")
        assert n_all == 1 and n_hit == 1
        db.add_detections("presup", [row], "t")
        assert coll.count_documents({"module": "presup"}) == 1
        db.add_detections("presup", [{"mid": "a", "hit": True, "score": 0.5}], "t")
        assert coll.count_documents({"module": "presup"}) == 2
    finally:
        _drop(db)


def test_detections_split_hits_from_full():
    """明细全量落库，靠 `hit` 字段区分命中 —— 不再拆成两份。"""
    db = _open()
    if db is None:
        return
    day = db.day
    coll = db.client["whistle" + db.line_suffix][day]
    try:
        rows = [
            {"mid": "a", "hit": True, "score": 0.9, "verdict": "有预设"},
            {"mid": "b", "hit": False, "score": -1.0, "verdict": "不是断言",
             "detail": {"skip": "不是断言"}},
        ]
        n_all, n_hit = db.add_detections("presup", rows, "t")
        assert n_all == 2, "两条都要落库"
        assert n_hit == 1, "命中的只有一条"
        assert coll.count_documents({"module": "presup"}) == 2
        assert coll.count_documents({"module": "presup", "hit": True}) == 1
        miss = coll.find_one({"mid": "b"})
        assert miss["detail"]["skip"] == "不是断言"
    finally:
        _drop(db)


def test_detections_go_to_line_db_not_monitor():
    """检测明细进 `{线}.{日}`，不进 monitor 库。"""
    db = _open()
    if db is None:
        return
    day = db.day
    try:
        db.add_detections("whistle", [{"mid": "__topic__x", "hit": True, "score": 3}], "x")
        db.add_detections("presup", [{"mid": "m1", "hit": True, "score": 0.9}], "x")
        db.add_detections("early", [{"mid": "m2", "hit": False, "score": -1}], "x")
        w = db.client["whistle" + db.line_suffix][day]
        r = db.client["rumor" + db.line_suffix][day]
        assert w.count_documents({"module": "whistle"}) == 1
        assert w.count_documents({"module": "presup"}) == 1
        assert r.count_documents({"module": "early"}) == 1
        assert day not in db.db.list_collection_names()
    finally:
        _drop(db)


def test_detections_carry_post_text():
    """明细带帖正文，库里点开就能看。"""
    db = _open()
    if db is None:
        return
    day = db.day
    coll = db.client["rumor" + db.line_suffix][day]
    try:
        pidx = {"m1": {"mid": "m1", "text": "彩礼问题，男朋友这么说怎么办",
                       "name": "某用户",
                       "when": "Fri Nov 13 17:52:09 +0800 2026"}}
        db.add_detections("early", [{"mid": "m1", "hit": False, "score": -1.0,
                                     "verdict": "不是断言"}], "t", posts=pidx)
        d = coll.find_one({"mid": "m1"})
        assert "彩礼问题" in (d.get("text") or "")
        assert d.get("name") == "某用户"
    finally:
        _drop(db)

# ---------------------------------------------------------------- 杂

def test_uri_comes_from_env_not_from_code():
    """连接串必须从 .env / 环境变量来，代码里不留地址。

    写死的代价：换机器、换端口、上 Atlas 都要改源码；而且默认值连不上时报的是
    `ServerSelectionTimeoutError`，完全指不出「你少配了一个环境变量」。
    """
    import os as _os
    old = {k: _os.environ.pop(k, None) for k in ("MONGO_URI", "MONGO_DB")}
    try:
        # 屏蔽 .env 的兜底：让 get() 读不到文件
        import src.envfile as _env
        _orig = _env.DEFAULT
        _env.DEFAULT = _env.Path("/不存在/.env")
        try:
            try:
                default_uri()
                raise AssertionError("没配 MONGO_URI 时应该抛错，不能给默认值")
            except RuntimeError as e:
                assert "MONGO_URI" in str(e)
                assert ".env" in str(e)          # 报错要说清写在哪
            assert default_db() == "monitor"     # 库名不依赖部署，有默认值
            _os.environ["MONGO_URI"] = "mongodb://10.0.0.9:27017"
            _os.environ["MONGO_DB"] = "wb_test"
            assert default_uri() == "mongodb://10.0.0.9:27017"
            assert default_db() == "wb_test"
        finally:
            _env.DEFAULT = _orig
    finally:
        for k, v in old.items():
            if v is None:
                _os.environ.pop(k, None)
            else:
                _os.environ[k] = v


def test_stats_shape():
    """stats() 的键名是 monitor.py 和 mongo_q.py 都在用的，不能改。"""
    db = _open()
    if db is None:
        return
    try:
        db.add_posts([{"mid": "a", "text": "1", "topic": "t"}], "t")
        st = db.stats()
        assert "posts" in st and "runs" in st
        assert st["posts"] == 1
    finally:
        _drop(db)


def test_known_mids_prefills_seen():
    """跨轮去重的支点：抓取循环用 `known_mids()` 预填 `seen`。

    原来 `seen` 每轮从空开始，「整页都是旧的就不翻了」只在本轮内成立
    （议题 A 抓完、议题 B 搜到同样的帖）。跨轮永远不触发。
    """
    db = _open()
    if db is None:
        return
    try:
        db.add_posts([{"mid": "m1", "text": "a", "uid": "u1"},
                      {"mid": "m2", "text": "b", "uid": "u2"}], "t")
        got = db.known_mids(since_h=24)
        assert {"m1", "m2"} <= got
        # 窗口为负 = 只看未来，一定取不到 —— 证明 since_h 真的在用
        assert db.known_mids(since_h=-1) == set()
    finally:
        db.db["posts"].drop()
        db.close()


def test_uids_of_counts_posts_per_account():
    """按账号看分布。用来判「这轮是不是被一两个号占满了」。

    议题级一批 150 条来自 100+ 个号是正常，来自 8 个号就是刷屏。
    """
    db = _open()
    if db is None:
        return
    try:
        db.add_posts([
            {"mid": "a1", "text": "1", "uid": "spammer"},
            {"mid": "a2", "text": "2", "uid": "spammer"},
            {"mid": "a3", "text": "3", "uid": "spammer"},
            {"mid": "b1", "text": "4", "uid": "normal"},
        ], "测试议题")
        u = db.uids_of("测试议题", since_h=0)
        assert u["spammer"] == 3
        assert u["normal"] == 1
        assert sum(u.values()) == 4
        # 别的议题不该混进来
        assert db.uids_of("不存在的议题", since_h=0) == {}
    finally:
        db.db["posts"].drop()
        db.close()


def test_collections_grouped_by_line():
    """库 = 检测线，集合 = 检测日。"""
    """
    狗哨线的结论和支撑它的三条逐帖判据在同一个库同一天同一集合里，
    靠 `module` 字段区分 —— 看一天的数据只点一个集合。
    """
    from src.mongo_store import coll_of, line_of
    assert line_of("whistle") == "whistle"
    assert line_of("presup") == "whistle"
    assert line_of("irony") == "whistle"
    assert line_of("attitude") == "whistle"
    assert line_of("early") == "rumor"
    assert line_of("spam") == "spam"
    assert line_of("brandnew") == "brandnew"
    for mod in ("whistle", "presup", "irony", "attitude", "early", "spam"):
        assert coll_of(mod, "20261114") == "20261114"


# ---------------------------------------------------------------- 时间线

def test_timeseries_collections_exist():
    """obs / post_stats 必须是**时序集合**，不是普通集合。

    普通集合也能存，但：1) 查「这周分数怎么走」要扫全表 2) 不压缩
    3) 没有 TTL，观测越攒越多。这三种差别在写入时不报错，只在半年后
    变成「库怎么这么大、查询怎么这么慢」。
    """
    db = _open()
    if not db:
        return
    try:
        names = db.db.list_collection_names()
        assert "obs" in names, names
        assert "post_stats" in names, names
        for n in ("obs", "post_stats"):
            info = db.db[n].index_information()
            keys = [k for v in info.values() for k, _ in v["key"]]
            assert "at" in keys, f"{n} 没有按时间的索引: {info}"
    finally:
        _drop(db)


def test_add_observation_roundtrip():
    db = _open()
    if not db:
        return
    try:
        db.add_observation("T", {"n_posts": 3, "score": 1.5}, round_no=7)
        got = db.observations("T")
        assert len(got) == 1, got
        o = got[0]
        assert o["meta"]["topic"] == "T"
        assert o["n_posts"] == 3
        assert o["round"] == 7
        assert "at" in o
    finally:
        _drop(db)


def test_observations_are_not_deduped():
    """时间线的命门：同一条指标写两遍必须留两条。

    如果走指纹去重（add_detections 那套），后一次的会被覆盖掉 ——
    而「这一轮 163 条、下一轮 170 条」正是最该看见的东西。
    """
    db = _open()
    if not db:
        return
    try:
        for n in (3, 4, 5):
            db.add_observation("T", {"n_posts": n})
        got = db.observations("T")
        assert len(got) == 3, [x["n_posts"] for x in got]
        assert sorted(x["n_posts"] for x in got) == [3, 4, 5]
    finally:
        _drop(db)


def test_observe_uses_window_not_just_new_posts():
    """指标口径必须和检测器一致 —— 都是跨帖窗口，不是本轮新帖。

    不一致的话会出现「n_posts 3、whistle 3.0 狗哨」这种记录：
    两列数字讲的不是同一批数据，看的人会以为样本很小却判得很重。
    """
    db = _open()
    if not db:
        return
    try:
        rows = [{"mid": str(i), "uid": str(i % 3), "text": "t",
                 "reposts": i, "comments": 0, "likes": 0} for i in range(6)]
        db.add_posts(rows, topic="T")
        fresh = [{"mid": "new", "uid": "9", "text": "t", "reposts": 0}]
        m = db.observe("T", fresh, [], round_no=1)
        assert m["n_posts"] == 6, m
        assert m["n_uids"] == 3, m
        assert m["reposts"]["sum"] == sum(range(6)), m["reposts"]
    finally:
        _drop(db)


def test_observe_carries_verdict_scores():
    """每条判据的分数要并进观测，否则时间线上只看得出「帖数在涨」。"""
    db = _open()
    if not db:
        return
    try:
        class V:
            module = "whistle"
            score = 2.5
            verdict = "疑似狗哨"
            hit = True
        m = db.observe("T", [{"mid": "1", "uid": "1", "text": "t"}], [V()])
        assert m["whistle"]["score"] == 2.5
        assert m["whistle"]["verdict"] == "疑似狗哨"
        assert m["whistle"]["hit"] is True
    finally:
        _drop(db)


def test_add_posts_updates_interaction_counts():
    """转评数要持续更新 —— 爆款帖的转发从 50 涨到 5000，
    库里停在 50 就等于没有「传播速度」这个指标。"""
    db = _open()
    if not db:
        return
    try:
        db.add_posts([{"mid": "m1", "uid": "u1", "text": "原文",
                       "reposts": 50, "comments": 1, "likes": 2}], topic="T")
        db.add_posts([{"mid": "m1", "uid": "u1", "text": "原文",
                       "reposts": 500, "comments": 9, "likes": 20}], topic="T")
        cur = db.posts.find_one({"mid": "m1"})
        assert cur["reposts"] == 500, cur
        assert cur["comments"] == 9, cur
        assert cur["text"] == "原文", cur
    finally:
        _drop(db)


def test_post_stats_only_on_change():
    """互动数没变就不写观测 —— 每轮给 280 条帖各写一遍，
    一天 96 轮就是 2.7 万条零信息记录。"""
    db = _open()
    if not db:
        return
    try:
        row = {"mid": "m1", "uid": "u1", "text": "t", "reposts": 5}
        db.add_posts([row], topic="T")
        db.add_posts([row], topic="T")
        assert db.db["post_stats"].count_documents({}) == 0
        db.add_posts([dict(row, reposts=99)], topic="T")
        assert db.db["post_stats"].count_documents({}) == 1
        assert db.post_growth("m1")[0]["reposts"] == 99
    finally:
        _drop(db)


def test_posts_keep_account_attributes():
    """账号属性（认证类型 / 粉丝数）要入库 —— 它是「被什么人参与」的唯一依据。"""
    db = _open()
    if not db:
        return
    try:
        db.add_posts([{"mid": "m1", "uid": "u1", "text": "t",
                       "verified_type": 3, "followers": 12000}], topic="T")
        cur = db.posts.find_one({"mid": "m1"})
        assert cur["verified_type"] == 3, cur
        assert cur["followers"] == 12000, cur
    finally:
        _drop(db)


# ---------------------------------------------------------------- 兜底清理
#
# 每个测试都自己 `_drop(db)`，但只要有任意一条在 _drop 之前 return（例如
# `if not db: return` 之后又抛异常），那几个库就留下来了。实测跑一轮漏 2 个。
# 这里在进程退出时把所有 `*_t_*` 清一遍 —— 测试库没有任何保留价值。

def _sweep_test_dbs() -> None:
    try:
        from src.mongo_store import MongoStore, default_uri
        c = MongoStore(default_uri(), "monitor")
        for n in c.client.list_database_names():
            if "_t_" in n:
                c.client.drop_database(n)
        c.close()
    except Exception:                             # noqa: BLE001
        pass


import atexit as _atexit
_atexit.register(_sweep_test_dbs)
