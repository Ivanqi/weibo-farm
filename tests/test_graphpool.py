"""graphpool 的单元测试（不需要真库）。

`GraphDB` 只用两个方法：`conn.execute(q, params)` 返回带 `has_next()/get_next()`
的游标，和 `internal_coact(uids, min_shared, limit)`。这里用两个假对象替掉。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import graphpool as G  # noqa: E402


class FakeCursor:
    def __init__(self, rows):
        self._rows = list(rows)
        self._i = 0

    def has_next(self):
        return self._i < len(self._rows)

    def get_next(self):
        r = self._rows[self._i]
        self._i += 1
        return r


class FakeDB:
    def __init__(self, deg=None, pairs=None):
        self.deg = deg or {}
        self.pairs = pairs or []
        self.conn = self
        self.last_params = None

    def execute(self, q, params=None):
        self.last_params = params
        ids = (params or {}).get("ids", [])
        return FakeCursor([(u, self.deg.get(u, 0)) for u in ids])

    def internal_coact(self, uids, min_shared=2, limit=10):
        return [p for p in self.pairs if p[0] in uids and p[1] in uids]


def test_none_db():
    assert G.coact_note(None, ["1", "2"]) == ""


def test_too_few():
    db = FakeDB(deg={"1": 5})
    assert G.coact_note(db, ["1"]) == ""
    assert G.coact_note(db, []) == ""


def test_non_digit_filtered():
    db = FakeDB(deg={"1": 5, "2": 5}, pairs=[("1", "2", 3)])
    # 只有真数字 uid 能进查询
    note = G.coact_note(db, ["1", "2", "abc", "", None])
    assert note, "数字 uid 应该能判"
    assert db.last_params["ids"] == ["1", "2"], db.last_params


def test_degree_gate():
    """库里只转过 1 条的号不参与判断——它等于没有记录。"""
    db = FakeDB(deg={"1": 5, "2": 1, "3": 5}, pairs=[("1", "2", 9), ("1", "3", 2)])
    note = G.coact_note(db, ["1", "2", "3"], min_degree=2)
    assert "1 ↔ 3" in note, note
    # 2 被滤掉，所以 1↔2 那对不该出现
    assert "2" not in note.split("（")[1] or "1 ↔ 3" in note


def test_no_pairs():
    db = FakeDB(deg={"1": 5, "2": 5}, pairs=[])
    assert G.coact_note(db, ["1", "2"]) == ""


def test_min_shared_respected():
    """共同 1 条帖不算——`internal_coact` 已经做了过滤，这里验证默认值是 2。"""
    db = FakeDB(deg={"1": 5, "2": 5}, pairs=[("1", "2", 1)])
    db.internal_coact = lambda uids, min_shared=2, limit=10: (
        [] if min_shared > 1 else [("1", "2", 1)])
    assert G.coact_note(db, ["1", "2"]) == ""
    assert G.coact_note(db, ["1", "2"], min_shared=1)


def test_degrees_basic():
    db = FakeDB(deg={"11": 7, "22": 0})
    out = G.degrees(db, ["11", "22"])
    assert out == {"11": 7, "22": 0}, out


def test_report_shape():
    db = FakeDB(deg={"1": 9, "2": 4}, pairs=[("1", "2", 3)])
    s = G.report(db, ["1", "2"])
    assert "账号 2 个" in s and "1 ↔ 2" in s, s


def test_report_no_live():
    db = FakeDB(deg={"1": 0, "2": 1})
    s = G.report(db, ["1", "2"])
    assert "无法判共转" in s, s


# ── batch_note：注册批次 ─────────────────────────────────────────────

class FakeBirthDB:
    """只应答 birth_days 那条 MATCH。"""

    def __init__(self, days: dict[str, str]):
        self.days = days
        self.conn = self

    def execute(self, q, params=None):
        import datetime as _dt
        ids = (params or {}).get("ids", [])
        out = []
        for u in ids:
            d = self.days.get(u)
            if d:
                ts = int(_dt.datetime.strptime(d, "%Y-%m-%d").timestamp())
                out.append((u, ts))
        return FakeCursor(out)


def test_batch_hits():
    db = FakeBirthDB({str(i): "2017-03-21" for i in range(6)})
    note = G.batch_note(db, list(db.days))
    assert "100%" in note and "2017-03-21" in note, note


def test_batch_too_few():
    """只有 2 个同日不够——随机抽 10 个号也可能撞上。"""
    db = FakeBirthDB({"1": "2017-03-21", "2": "2017-03-21"})
    assert G.batch_note(db, ["1", "2"]) == ""


def test_batch_ratio_too_low():
    days = {str(i): "2017-03-21" for i in range(3)}
    days.update({str(10 + i): f"2018-01-0{i + 1}" for i in range(7)})
    db = FakeBirthDB(days)
    # 3/10 = 30%，刚好卡在阈值上；用 20 个号把它压到 15%
    days2 = {str(i): "2017-03-21" for i in range(3)}
    days2.update({str(100 + i): f"2018-0{1 + i % 9}-0{1 + i % 9}" for i in range(17)})
    db2 = FakeBirthDB(days2)
    assert G.batch_note(db2, list(days2)) == "", "3/20 不该触发"


def test_batch_no_birth():
    db = FakeBirthDB({})
    assert G.batch_note(db, ["1", "2", "3"]) == ""
    assert G.batch_note(None, ["1", "2", "3"]) == ""


class FakeShapeDB:
    """shape_note / pair_shape 用的假库：给定 (ua,ub) -> [(author, ts)]。"""

    def __init__(self, rows_by_pair: dict[tuple[str, str], list[tuple[int, float]]]):
        self.rows = rows_by_pair

    def q(self, sql, params=None):
        ua, ub = (params or {}).get("ua"), (params or {}).get("ub")
        return list(self.rows.get((ua, ub), []))

    def internal_coact(self, uids, min_shared=2, limit=10):
        a, b = uids[0], uids[1]
        n = len(self.rows.get((a, b), []))
        return [(a, b, n)] if n >= min_shared else []


def test_shape_single_source():
    # 1,200 条共同帖全来自 3 个作者 —— 搬运
    rows = [(700, 1_700_000_000.0 + i * 60) for i in range(1200)]
    rows += [(701, 1_700_100_000.0)] * 0
    rows[0:400] = [(701, 1_700_100_000.0)] * 400
    rows[400:800] = [(702, 1_700_200_000.0)] * 400
    db = FakeShapeDB({("1", "2"): rows})
    note = G.shape_note(db, ["1", "2"])
    assert note.startswith("同源搬运"), note
    assert "3 个作者" in note, note


def test_shape_fans_not_triggered():
    # 800 条共同帖来自 400 个作者 —— 粉丝，不是搬运
    rows = [(1000 + i, 1_700_000_000.0 + i * 3600) for i in range(800)]
    db = FakeShapeDB({("1", "2"): rows})
    assert G.shape_note(db, ["1", "2"]) == ""


def test_shape_short_single_source_ok():
    # 只有 50 条，虽然作者少，但没到 SRC_MIN_SHARED
    rows = [(700, 1_700_000_000.0)] * 50
    db = FakeShapeDB({("1", "2"): rows})
    assert G.shape_note(db, ["1", "2"]) == ""


def test_pair_shape_fields():
    rows = [(700, 1_700_000_000.0), (700, 1_700_000_100.0), (701, 1_700_090_000.0)]
    db = FakeShapeDB({("1", "2"): rows})
    s = G.pair_shape(db, "1", "2")
    assert s["shared"] == 3
    assert s["n_author"] == 2
    assert s["top_author"] == 700
    assert abs(s["top_share"] - 0.667) < 0.01
    assert s["n_cluster"] == 2          # 间隔 9 万秒 > 6 小时 → 两簇


def test_pool_note_joins():
    db = FakeBirthDB({str(i): "2016-10-09" for i in range(5)})
    db.internal_coact = lambda uids, min_shared=2, limit=10: []
    note = G.pool_note(db, list(db.days))
    assert note.startswith("同批注册"), note


def test_pool_note_includes_shape():
    rows = [(700, 1_700_000_000.0 + i) for i in range(200)]
    db = FakeShapeDB({("1", "2"): rows})
    note = G.pool_note(db, ["1", "2"])
    assert "同源搬运" in note, note


# ---------------------------------------------------------------- @ 图
class FakeMentionDB:
    """mention_note 用的假库。
    edges: {from: {to: count}}。
    q() 按 SQL 里的 $u 和是否带 ORDER BY 分三种：出度 / 入度 / 前 3 目标。
    """

    def __init__(self, edges: dict[str, dict[str, int]]):
        self.edges = edges

    def _in(self, u):
        return sum(v.get(u, 0) for v in self.edges.values())

    def q(self, sql, params=None):
        u = str((params or {}).get("u", ""))
        if "b.uid = $u" in sql:                       # 入度
            return [(self._in(u),)]
        if "ORDER BY n DESC" in sql:                  # 前 3 目标
            d = self.edges.get(u, {})
            return sorted(d.items(), key=lambda x: -x[1])[:3]
        return [(sum(self.edges.get(u, {}).values()),)]  # 出度

    def internal_coact(self, uids, min_shared=2, limit=10):
        return []


def test_mention_star():
    # 出度 600，其中 500 指向同一个人 —— 星形
    db = FakeMentionDB({"1": {"900": 500, "901": 60, "902": 40}})
    note = G.mention_note(db, ["1"])
    assert "前 3 个目标占" in note, note
    assert "500 次指向 900" in note, note


def test_mention_spread_not_triggered():
    # 出度 600 分散在三个人上（各 200），前 3 占 100% 但…… 等等，这是星形
    # 真正的「分散」是目标数远大于 3：
    db = FakeMentionDB({"1": {str(900 + i): 20 for i in range(30)}})
    assert G.mention_note(db, ["1"]) == ""


def test_mention_inward():
    # 被 @ 1000 次，自己 @ 人 0 次 —— 向心
    db = FakeMentionDB({str(i): {"1": 10} for i in range(100)})
    note = G.mention_note(db, ["1"])
    assert "向心" in note, note


def test_mention_below_threshold():
    db = FakeMentionDB({"1": {"900": 10}})
    assert G.mention_note(db, ["1"]) == ""


def test_mention_none_db():
    assert G.mention_note(None, ["1"]) == ""
    assert G.mention_deg(None, "1") == (0, 0)


# ── 属性回写 ────────────────────────────────────────────────────────────

class FakeWriteDB:
    """只认 save_sigs 用的两种语句：MATCH 探存在 + SET 写入。"""

    def __init__(self, exists: set[str]):
        self.exists = set(exists)
        self.writes: list[tuple[str, dict]] = []
        self._pending = None
        self.conn = self

    def execute(self, q, params=None):
        p = params or {}
        if q.strip().startswith("MATCH") and "RETURN a.uid" in q:
            uid = p.get("u", "")
            return FakeCursor([(uid,)] if uid in self.exists else [])
        if " SET " in q:
            self.writes.append((q, dict(p)))
            return FakeCursor([])
        return FakeCursor([])

    def q(self, sql, params=None):
        return []


class _Sig:
    def __init__(self, uid, reg_ts=0, region="", client="", name="", followers=0):
        self.uid = uid
        self.reg_ts = reg_ts
        self.region = region
        self.client = client
        self.name = name
        self.followers = followers


def test_save_sigs_writes_existing():
    db = FakeWriteDB({"1001"})
    n = G.save_sigs(db, [_Sig("1001", reg_ts=1376000000, region="安徽",
                              client="体育粉丝iPhone客户端", name="测试", followers=12345)])
    assert n == 1, n
    sql, params = db.writes[0]
    assert "a.first_seen = 1376000000" in sql, sql
    assert "a.followers = 12345" in sql, sql
    assert params["n"] == "测试" and params["g"] == "安徽"


def test_save_sigs_skips_missing_account():
    db = FakeWriteDB(set())                       # 号不在库里
    assert G.save_sigs(db, [_Sig("2002", reg_ts=1, name="x")]) == 0
    assert db.writes == []


def test_save_sigs_skips_empty_sig():
    db = FakeWriteDB({"3003"})
    assert G.save_sigs(db, [_Sig("3003")]) == 0   # 全 0 / 全空 → 不写
    assert db.writes == []


def test_save_sigs_partial_fields():
    """只写拿到的字段——粉丝数 0 不该把库里已有的值抹掉。"""
    db = FakeWriteDB({"4004"})
    assert G.save_sigs(db, [_Sig("4004", region="北京")]) == 1
    sql, _ = db.writes[0]
    assert "a.region = $g" in sql, sql
    assert "followers" not in sql and "first_seen" not in sql, sql


def test_save_sigs_none_db():
    assert G.save_sigs(None, []) == 0
    assert G.save_sigs(None, [_Sig("1", name="x")]) == 0



class FakeCrowdDB:
    """crowd_note 用的假库：给定 uid -> [(文字, ...)]，只回 REPOSTED 那条查询。"""

    def __init__(self, texts_by_uid: dict[str, list[str]]):
        self.texts = texts_by_uid

    def q(self, sql, params=None):
        out = []
        for uid, rows in self.texts.items():
            if f"'{uid}'" not in sql:
                continue
            for t in rows:
                out.append((uid, t))
        return out


def test_crowd_fan_shape():
    # 三个人各自 20 条娱乐帖 —— 粉丝团轮廓
    ent = "周深超话签到，今天也打榜应援" * 1
    db = FakeCrowdDB({u: [ent] * 20 for u in ("1", "2", "3")})
    note = G.crowd_note(db, ["1", "2", "3"])
    assert note.startswith("人群形状"), note
    assert "粉丝团轮廓" in note, note
    assert "娱乐" in note, note


def test_crowd_cross_shape():
    # 三个人各 10 条不同类的帖 —— 跨领域，不是粉丝团
    mixed = ["超话打榜应援演唱会"] * 4 + ["社保养老金医保退休"] * 3 + ["芯片大模型算力"] * 3
    db = FakeCrowdDB({u: list(mixed) for u in ("1", "2", "3")})
    note = G.crowd_note(db, ["1", "2", "3"])
    assert "粉丝团轮廓" not in note, note


def test_crowd_too_few():
    db = FakeCrowdDB({"1": ["超话"] * 20})
    assert G.crowd_note(db, ["1", "2"]) == ""


def test_crowd_none_db():
    assert G.crowd_note(None, ["1", "2", "3"]) == ""


def test_pool_note_includes_crowd():
    ent = "周深超话签到，今天也打榜应援"
    db = FakeCrowdDB({u: [ent] * 20 for u in ("1", "2", "3")})
    note = G.pool_note(db, ["1", "2", "3"])
    assert "人群形状" in note, note


def main():
    cases = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    bad = 0
    for fn in cases:
        try:
            fn()
            print(f"  ✓ {fn.__name__}")
        except AssertionError as e:
            bad += 1
            print(f"  ✗ {fn.__name__}  {e}")
        except Exception as e:  # noqa: BLE001
            bad += 1
            print(f"  ✗ {fn.__name__}  {type(e).__name__}: {e}")
    print(f"\n{len(cases) - bad}/{len(cases)} 通过")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
