"""字段契约检查器（`scripts/field_contract.py`）的单元测试。

不连真库：用假 client 造三个场景——

1. **时序集合的 metaField 在 meta 下**：`meta.mid` 必须用点号路径取，
   用 `field in doc` 会永远 False（2026-11-30 就是这么误报了一轮）；
2. **时间字段存 BSON datetime 而不是 epoch 浮点**：post_stats/opinion/comments 全这样，
   契约写 `epoch` 会 400/400 全红；
3. **`when` 有值但 `when_ts` 缺失**：这是「拿抓取时间当发布时间」的指纹，必须报出来。
"""
from __future__ import annotations

import datetime
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import field_contract as FC  # noqa: E402


class _Coll:
    def __init__(self, rows):
        self.rows = rows

    def find(self, q=None, *a, **k):
        return _Cursor(self.rows)


class _Cursor:
    def __init__(self, rows):
        self.rows = list(rows)

    def limit(self, n):
        return self.rows[:n]

    def __iter__(self):
        return iter(self.rows)


class _DB:
    def __init__(self, colls):
        self.colls = colls

    def list_collection_names(self):
        return list(self.colls)

    def __getitem__(self, name):
        return _Coll(self.colls.get(name, []))


class _Client:
    def __init__(self, dbs):
        self.dbs = dbs

    def list_database_names(self):
        return list(self.dbs)

    def __getitem__(self, name):
        return _DB(self.dbs.get(name, {}))


def test_dotted_meta_field_is_read() -> None:
    """`meta.mid` 走点号路径能取到值（否则存在率恒 0）。"""
    doc = {"meta": {"mid": "123"}, "at": datetime.datetime(2026, 11, 16)}
    assert FC._get(doc, "meta.mid") == "123"
    assert FC._get(doc, "meta.nope") is None
    assert FC._get({"a": 1}, "meta.mid") is None


def test_datetime_kind_accepts_bson_datetime() -> None:
    """时序集合的时间是 BSON datetime：`dt` 认它，`epoch` 不认（这正是今天修的那条）。"""
    v = datetime.datetime(2026, 11, 16, 12, 31, 14)
    assert FC._type_ok(v, "dt") is True
    assert FC._type_ok(v, "epoch") is False
    assert FC._type_ok(1.79e9, "epoch") is True
    assert FC._type_ok("1790000000", "epoch") is False      # 字符串时间戳是错的
    assert FC._type_ok(True, "num") is False                # bool 不是数字


def test_when_without_when_ts_is_reported() -> None:
    """只有 `when`（str）没有 `when_ts`（epoch）→ 必须报，这是 825 天那次事故的形状。"""
    rows = [{"mid": "1", "when": "Mon Nov 25 09:07:00 +0800 2026"}]
    spec = FC.Spec("monitor.posts", "when_ts", "epoch", 0.0, "")
    old = FC.CONTRACTS
    try:
        FC.CONTRACTS = [spec]
        client = _Client({"monitor": {"posts": rows}})
        problems = FC.check(client, n=10)
    finally:
        FC.CONTRACTS = old
    assert any("when_ts" in p[0] for p in problems), problems


def test_missing_collection_is_not_an_error() -> None:
    """集合不存在要标 no_data，不能算失败（R2：空结果 ≠ 失败）。"""
    spec = FC.Spec("monitor.nope", "x", "str", 0.99, "")
    old = FC.CONTRACTS
    try:
        FC.CONTRACTS = [spec]
        problems = FC.check(_Client({"monitor": {}}), n=10)
    finally:
        FC.CONTRACTS = old
    assert problems and problems[0][1] == "no_data"
