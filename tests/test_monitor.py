"""监控服务的测试 —— 限速、增量、检测器语义。

不测网络（`_do_search` 要真号），只测「跑起来之后会不会算错」的部分。
"""
import asyncio
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.detectors import Detection, build
from src.fetchgate import FetchGate, Slot
from src.monitor_db import MonitorDB


def _accts(n: int = 2) -> list[dict]:
    return [{"uid": f"u{i}", "cookies": {"SUB": f"c{i}"}, "fingerprint": {}} for i in range(n)]


# ---------------------------------------------------------------- FetchGate


def test_gate_rejects_no_accounts():
    try:
        FetchGate([])
    except ValueError:
        return
    raise AssertionError("空账号表必须抛 ValueError")


def test_gate_min_gap_enforced():
    """同一个号两次请求之间必须隔够 min_gap。"""
    async def go():
        g = FetchGate(_accts(1), max_qps=100.0, min_gap=0.20)
        t0 = time.monotonic()
        s1 = await g.acquire()
        g.release(s1, ok=True)
        s2 = await g.acquire()
        g.release(s2, ok=True)
        return time.monotonic() - t0
    dt = asyncio.run(go())
    assert dt >= 0.18, dt


def test_gate_rotates_accounts():
    """连用超过 rotate_every 就换号 —— 这是防单号频率过高的核心。"""
    async def go():
        g = FetchGate(_accts(2), max_qps=1000.0, min_gap=0.0, rotate_every=2)
        uids = []
        for _ in range(4):
            s = await g.acquire()
            uids.append(s.uid)
            g.release(s, ok=True)
        return uids
    uids = asyncio.run(go())
    assert len(set(uids)) >= 2, uids


def test_gate_dead_account_excluded():
    g = FetchGate(_accts(2), max_qps=1000.0, min_gap=0.0)
    s = g.slots[0]
    g.release(s, ok=False, kind="passport 跳转")
    assert s.dead, "会话失效必须标死"
    assert g.alive == 1


def test_gate_all_dead_trips():
    g = FetchGate(_accts(1), max_qps=1000.0, min_gap=0.0)
    g.release(g.slots[0], ok=False, kind="ok=-100")
    assert g.stats()["trip_in"] > 0, "唯一号死了必须全局熔断"


def test_gate_consecutive_fails_cool_down():
    g = FetchGate(_accts(1), max_qps=1000.0, min_gap=0.0, max_fails=2)
    s = g.slots[0]
    g.release(s, ok=False, kind="timeout")
    g.release(s, ok=False, kind="timeout")
    assert s.cooldown_until > 0, "连续失败要进冷却"


def test_gate_jitter_has_spread():
    g = FetchGate(_accts(1), max_qps=1.0, min_gap=0.0, jitter=0.3)
    ds = [g._jitter(2.0) for _ in range(200)]
    assert max(ds) > min(ds) * 1.2, (min(ds), max(ds))


# ---------------------------------------------------------------- MonitorDB


def _db() -> MonitorDB:
    d = tempfile.mkdtemp()
    return MonitorDB(Path(d) / "m.db")


def test_db_add_posts_dedup():
    db = _db()
    rows = [{"mid": "a", "text": "x"}, {"mid": "a", "text": "x"}, {"mid": "b", "text": "y"}]
    assert db.add_posts(rows, "t") == 2
    assert db.add_posts(rows, "t") == 0, "重复 mid 不能再算新增"
    db.close()


def test_db_unseen_is_incremental():
    """这就是「15 分钟一轮不重复跑模型」的机制 —— 测过的不再返回。"""
    db = _db()
    db.add_posts([{"mid": "a", "text": "x"}, {"mid": "b", "text": "y"}], "t")
    assert len(db.unseen("whistle")) == 2
    db.save_verdict("a", "whistle", 2.0, "疑似狗哨", {})
    left = db.unseen("whistle")
    assert len(left) == 1 and left[0]["mid"] == "b"


def test_db_verdict_roundtrip():
    db = _db()
    db.add_posts([{"mid": "a", "text": "x"}], "t")
    db.save_verdict("a", "presup", 0.9, "有预设", {"k": 1})
    v = db.verdicts_of("a")
    assert v["presup"]["score"] == 0.9
    assert v["presup"]["detail"] == {"k": 1}
    db.close()


def test_db_flagged_finds_topic_verdicts():
    """跨帖结果挂在 `__topic__议题` 伪 mid 上，posts 表没有它。

    这里必须走 LEFT JOIN —— 用 INNER JOIN 的话「最近的狗哨警报」永远是空的，
    而且不会报错，只是静默不出东西（踩过一次）。
    """
    db = _db()
    db.save_verdict("__topic__彩礼", "whistle", 2.0, "疑似狗哨", {"headline": "x"})
    got = db.flagged("whistle")
    assert len(got) == 1
    assert got[0]["post_topic"] == "彩礼"
    db.close()


def test_db_cursor_roundtrip():
    db = _db()
    db.set_cursor("彩礼", last_page=3, rounds=2, note="ok")
    c = db.cursor("彩礼")
    assert c["last_page"] == 3 and c["rounds"] == 2
    db.close()


def test_db_runs():
    db = _db()
    rid = db.start_run()
    db.end_run(rid, 10, 20, 3, "e", {"k": 1})
    r = db.recent_runs(1)[0]
    assert r["fetched"] == 10 and r["flagged"] == 3
    db.close()


# ---------------------------------------------------------------- Detection 语义


def test_detection_negative_one_means_unmeasured():
    """-1 是「测不了」，0 是「测了，没有」。这两个不能混。"""
    d = Detection(module="x", score=-1.0)
    assert not d.ok and not d.flagged
    d2 = Detection(module="x", score=0.0)
    assert d2.ok and not d2.flagged


def test_detection_hit_not_from_score():
    """命中由检测器自己给，不能靠 score>0 —— 褒贬模块的 score 是实体数。"""
    d = Detection(module="attitude", score=8.0, hit=False)
    assert not d.flagged
    d2 = Detection(module="attitude", score=8.0, hit=True)
    assert d2.flagged


def test_detectors_registered():
    dets = build()
    names = {d.name for d in dets}
    assert {"whistle", "presup", "irony", "attitude"} <= names


def test_detectors_build_subset():
    dets = build(["whistle"])
    assert [d.name for d in dets] == ["whistle"]


def test_whistle_is_batch_presup_is_post():
    dets = {d.name: d for d in build()}
    assert dets["whistle"].kind == "batch"
    assert dets["presup"].kind == "post"


def test_detector_failure_is_isolated():
    """一个检测器抛异常只让它的 score=-1，不往上抛。"""
    d = build(["presup"])[0]

    def boom(_posts):
        raise RuntimeError("故意炸")

    d._run = boom
    out = d.check([{"mid": "a", "text": "随便一句话"}], topic="t")
    assert len(out) == 1 and out[0].score == -1.0
    assert "运行失败" in out[0].verdict


def test_detector_empty_posts():
    d = build(["whistle"])[0]
    out = d.check([], topic="t")
    assert out[0].score == -1.0 and "没有帖" in out[0].verdict


# ---------------------------------------------------------------- 两阶段采集
def test_pick_seeds_ranks_by_spread():
    """种子的排序权重是 reposts*3 + comments*2 + likes —— 转发最强。"""
    from scripts.monitor import pick_seeds
    rows = [
        {"mid": "a", "reposts": 0, "comments": 0, "likes": 500},
        {"mid": "b", "reposts": 40, "comments": 30, "likes": 10},
        {"mid": "c", "reposts": 5, "comments": 5, "likes": 1},
        {"mid": "d", "reposts": 100, "comments": 2, "likes": 0},
    ]
    got = [r["mid"] for r in pick_seeds(rows, n=3, min_spread=5)]
    assert "a" not in got, "0 转 0 评的帖不该当种子（拉出来转发链是空的）"
    assert got[0] == "d", f"100 转的该排第一，实际 {got}"


def test_pick_seeds_falls_back_when_nothing_hot():
    """一条爆款都没有时退一步用「有热度的」，而不是返回空。

    全冷（0 转 0 评 0 赞）的帖仍然要挡掉 —— 拉它等于发一次请求拿空数组。
    """
    from scripts.monitor import pick_seeds
    got = [r["mid"] for r in pick_seeds(
        [{"mid": "x", "reposts": 0, "comments": 0, "likes": 0},
         {"mid": "y", "reposts": 1, "comments": 0, "likes": 0}], n=3, min_spread=5)]
    assert got == ["y"], f"应该只剩 y，实际 {got}"
    assert pick_seeds([], n=3) == []


def test_seed_cooldown_blocks_refetch():
    """拉过的种子在冷却期内不许再拉。

    这条是**成本**约束不是正确性约束：一条爆款帖每轮都被挑中（它热度最高），
    不挡的话 15 分钟烧 6 次转发链请求，而前两页半小时内几乎不变。
    """
    import tempfile
    from src.monitor_db import MonitorDB
    d = Path(tempfile.mkdtemp()) / "s.db"
    db = MonitorDB(d)
    import time as _t
    assert db.pulled_seeds() == set()
    db.mark_seed("111", topic="t", src="thread", n_got=7)
    assert "111" in db.pulled_seeds(since_h=6)
    assert db.seed_stats() == {"seeds": 1, "thread_posts": 7}
    # 过期的种子要放行。**不能拿 since_h=0 测这个** —— 写入和读取的 time.time()
    # 在 Windows 上可能落在同一刻度（~15ms），`pulled >= now` 边界不可靠。
    # 直接把 pulled 改成一天前，测的是真实语义。
    db.conn.execute("UPDATE seeds SET pulled=? WHERE mid=?", (_t.time() - 86400, "111"))
    db.conn.commit()
    assert "111" not in db.pulled_seeds(since_h=6), "一天前拉过的种子该放行"
    db.mark_seed("111", n_got=3)                     # 再拉一次要累加不是覆盖
    assert db.seed_stats()["thread_posts"] == 10
    db.close()


def test_posts_keep_seed_column():
    """posts.seed 必须存下来 —— 追不到来源就分不清哪条帖是转发链带来的。

    这条还有个历史包袱：`posts` 是 CREATE TABLE IF NOT EXISTS 建的，
    给已存在的库加列时那条语句什么都不做，运行时报 no such column。
    所以 MonitorDB 有个 `_migrate()` 走 PRAGMA + ALTER。
    """
    import tempfile
    from src.monitor_db import MonitorDB
    d = Path(tempfile.mkdtemp()) / "c.db"
    db = MonitorDB(d)
    db.add_posts([{"mid": "m1", "text": "hi", "seed": "s1"},
                  {"mid": "m2", "text": "yo"}], topic="t")
    got = {r["mid"]: r["seed"] for r in db.posts_of("t", limit=10)}
    assert got == {"m1": "s1", "m2": ""}, got
    db.close()


def test_user_attrs_present_only_when_collected():
    """账号属性只在接口真给了的时候才写。

    两条采集路径（搜索 / 转发链）拿到的 user 字段不一样：搜索有 `followers_count`，
    转发链的评论条目常常没有。缺失写 0 的话，`obs.fans` 的 0-99 档会把
    「没采到」当成「都是小号」——实测半个窗口 163/300 条落在这里。
    """
    from scripts.monitor import _user_attrs
    assert _user_attrs({"verified_type": 3, "followers_count": "12000"}) == {
        "verified_type": 3, "followers": 12000}
    assert _user_attrs({"verified_type": -1}) == {"verified_type": -1}
    assert _user_attrs({}) == {}
    assert _user_attrs(None) == {}


def test_whistle_strips_at_names():
    """靶子不许是 @昵称。

    实测踩过：一条帖里有 `//@小虾才没香喷喷:串子无法拥有的脑回路`，
    靶子抽取抽出「小虾」并给了高分 —— 那不是圈内绰号，是用户名叫「小虾才没香喷喷」。
    转发链天然带一堆 @昵称而且反复是同一批人，不剥的话「靶子集中」会系统性虚高。
    """
    from src import whistle as W
    assert "小虾" not in W._plain("//@小虾才没香喷喷:串子无法拥有的脑回路")
    assert "串子" in W._plain("//@小虾才没香喷喷:串子无法拥有的脑回路")
    assert W._texts([{"text": "@张三李四 这家店的卫生巾缩水"}])[0].find("张三") < 0


# ---------------------------------------------------------------- 采集门槛

class _FakeDB:
    """只提供 detect_all 用到的那一个方法。"""

    def __init__(self, rows):
        self._rows = rows

    def posts_of(self, topic, limit=2000, since=0.0):
        return self._rows


class _FakeDet:
    """假检测器：把拿到的帖记下来，返回空结论。"""

    kind = "batch"
    error = ""

    def __init__(self, name):
        self.name = name
        self.seen = None

    def check(self, posts, topic=""):
        self.seen = list(posts)
        return []


class _FakeGate:
    """fetch_topic 只用到 acquire/release。"""

    async def acquire(self):
        return "slot"

    def release(self, slot, ok=True, kind=""):
        pass


def test_search_floor_filters_by_likes():
    """搜索门槛按点赞数筛，缺字段按 0 算（不能当「够门槛」）。"""
    from scripts.monitor import search_floor
    rows = [{"mid": "a", "likes": 0}, {"mid": "b", "likes": 99},
            {"mid": "c", "likes": 100}, {"mid": "d", "likes": 5000},
            {"mid": "e"}, {"mid": "f", "likes": "120"}]
    kept, dropped = search_floor(rows, 100)
    assert [r["mid"] for r in kept] == ["c", "d", "f"], kept
    assert dropped == 3, dropped
    assert search_floor([], 100) == ([], 0)
    # 门槛设 0 = 关掉，一条都不许丢
    kept, dropped = search_floor(rows, 0)
    assert len(kept) == 6 and dropped == 0, (kept, dropped)


def test_keywords_of_maps_topics_to_real_search_phrases():
    """议题名 ≠ 搜索词：`宠物动保` 没人这么写，得拆成虐猫/流浪狗才搜得到。

    没配映射的议题（含 `--topics 临时词`）仍然用议题名本身，保持老行为。
    """
    from scripts.monitor import DEFAULT_TOPICS, TOPIC_KEYWORDS, keywords_of
    assert keywords_of("宠物动保") == ["宠物动保", "虐猫", "流浪狗"]
    assert keywords_of("打拳") == ["打拳", "拳师"]
    assert keywords_of("女司机") == ["女司机"]
    assert keywords_of("某个临时词") == ["某个临时词"]
    # 长期议题必须在默认表里，且都有映射
    for t in ("月经", "宠物动保", "打拳", "同性恋"):
        assert t in DEFAULT_TOPICS, t
        assert t in TOPIC_KEYWORDS, t
    # 2026-11-16 调整：去掉女司机/考公，加女性向话语四题
    for t in ("女司机", "考公"):
        assert t not in DEFAULT_TOPICS, t
    for t in ("GHG", "全女", "激女", "大女主", "女权主义",
              "卫生巾", "隐形家务", "生孩子警告", "隐形弟弟"):
        assert t in DEFAULT_TOPICS, t
        assert t in TOPIC_KEYWORDS, t
    # 议题名和搜索词可以不同：GHG 的搜索词是英文原形
    assert "girls help girls" in keywords_of("GHG"), keywords_of("GHG")


def test_fetch_topic_searches_every_keyword_and_dedupes():
    """一个议题的多个关键词都要搜，搜到的帖并进同一个议题、同一个 mid 只存一次。"""
    import asyncio
    from scripts import monitor

    def fake_search(cfg, slot, kw, pg):
        table = {
            ("虐猫", 1): [{"mid": "m1", "uid": "u1", "likes": 500}],
            # m1 在两个关键词里都出现 —— 只能算一条
            ("流浪狗", 1): [{"mid": "m1", "uid": "u1", "likes": 500},
                            {"mid": "m2", "uid": "u2", "likes": 300}],
        }
        return list(table.get((kw, pg), []))

    orig = monitor._do_search
    monitor._do_search = fake_search
    try:
        rows, errs = asyncio.run(
            monitor.fetch_topic(None, _FakeGate(), "宠物动保", 2, set(), min_likes=100))
    finally:
        monitor._do_search = orig
    assert [r["mid"] for r in rows] == ["m1", "m2"], rows
    assert {r["topic"] for r in rows} == {"宠物动保"}, rows     # 议题名，不是关键词
    assert {r["kw"] for r in rows} == {"虐猫", "流浪狗"}, rows
    assert errs == []


def test_fetch_topic_drops_cold_posts_and_keeps_paging():
    """门槛只在传了 `min_likes` 时生效；整页冷帖不能当成「抓到底了」。

    前半句是「只给狗哨用」的保证：不传参数（其他搜索任务）一条都不许丢。
    后半句是真踩过的坑：原来用「这一页收到几条新帖」判断要不要继续翻，
    加了门槛之后第一页全是冷帖 → 收到 0 条 → 直接 break，
    第二页的爆款再也看不到。判据改成「这一页有没有没见过的 mid」。
    """
    import asyncio
    from scripts import monitor

    pages = {
        1: [{"mid": "cold1", "uid": "u1", "likes": 5},
            {"mid": "cold2", "uid": "u2", "likes": 99}],
        2: [{"mid": "hot1", "uid": "u3", "likes": 100},
            {"mid": "hot2", "uid": "u4", "likes": 9000}],
    }
    orig_search = monitor._do_search
    monitor._do_search = lambda cfg, slot, topic, pg: list(pages.get(pg, []))
    try:
        # 不传门槛 = 别的搜索任务 = 全收
        allrows, _ = asyncio.run(
            monitor.fetch_topic(None, _FakeGate(), "t", 3, set()))
        assert [r["mid"] for r in allrows] == ["cold1", "cold2", "hot1", "hot2"], allrows
        # 狗哨那一路传门槛 = 只收够热的
        rows, errs = asyncio.run(
            monitor.fetch_topic(None, _FakeGate(), "t", 3, set(), min_likes=100))
    finally:
        monitor._do_search = orig_search
    assert [r["mid"] for r in rows] == ["hot1", "hot2"], rows
    assert errs == []


def test_fetch_topic_respects_pages_with_only_cold_posts():
    """整页都冷时要继续翻页，而不是用「收到 0 条」判成抓到底。

    这条单独钉一次：`fresh`（没见过的 mid）和 `new`（收下的）必须是两个计数。
    """
    import asyncio
    from scripts import monitor

    pages = {1: [{"mid": f"c{i}", "uid": f"u{i}", "likes": 1} for i in range(5)],
             2: [{"mid": "hot", "uid": "uh", "likes": 500}]}
    orig_search = monitor._do_search
    monitor._do_search = lambda cfg, slot, topic, pg: list(pages.get(pg, []))
    try:
        rows, _ = asyncio.run(
            monitor.fetch_topic(None, _FakeGate(), "t", 2, set(), min_likes=100))
    finally:
        monitor._do_search = orig_search
    assert [r["mid"] for r in rows] == ["hot"], rows


def test_detect_all_does_not_filter_by_likes():
    """检测端不筛帖 —— 筛帖是采集端的事，两边解耦。

    这条是防止有人再把门槛塞回检测器：塞回去会出现两套门槛（采集 + 检测），
    改了一个忘了另一个，而且「为什么这条帖没被测」永远查不清。
    """
    from scripts.monitor import detect_all
    rows = [{"mid": "cold", "likes": 0}, {"mid": "warm", "likes": 120},
            {"mid": "hot", "likes": 4000}]
    whistle = _FakeDet("whistle")
    detect_all(_FakeDB(rows), [whistle], "t", [], [])
    assert [r["mid"] for r in whistle.seen] == ["cold", "warm", "hot"], whistle.seen



def test_plain_len_counts_content_not_tags():
    """「转发微博」和纯标签都不算内容 —— 直接 len() 会把它们当正文。"""
    from scripts.monitor import _plain_len
    assert _plain_len("转发微博") == 0
    assert _plain_len("转发微博 <a href='x'>链接</a>") == 2   # 只剩「链接」两个字
    assert _plain_len("") == 0
    assert _plain_len(None) == 0
    assert _plain_len("这女的驾照怎么考的，连交规都听不懂") > 6


def test_thread_drops_empty_reposts():
    """转发链里的空转发不入库：它判不了靶子也判不了预设，只撑大分母。

    判过的那条「//@A: 这才是真话」要留下 —— 转发者自己说的话正是狗哨证据。
    """
    import asyncio
    from scripts import monitor

    def fake_thread(cfg, slot, mid, pg, kind):
        if pg != 1:
            return []
        return [{"mid": "empty1", "uid": "u1", "text": "转发微博"},
                {"mid": "ok1", "uid": "u2", "text": "//@某人:这才是真话，女司机就不能说几句？"},
                {"mid": "empty2", "uid": "u3", "text": "<a href='x'>转发微博</a>"}]

    orig = monitor._do_thread
    monitor._do_thread = fake_thread
    try:
        rows, errs = asyncio.run(monitor.fetch_thread_phase(
            None, _FakeGate(), "t", [{"mid": "seed1"}], 2, set(), set()))
    finally:
        monitor._do_thread = orig
    assert [r["mid"] for r in rows] == ["ok1"], rows
    assert errs == []
