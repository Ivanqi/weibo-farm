"""事件 ID 的契约测试（2026-12-10）。

要守住的三件事：
1. 动作抽取命中可复核（命中哪个词能说清）；
2. 同一件事的不同说法（遇袭 / 遇害 / 身亡）落**同一轮**，不同进展（遇袭 → 判决）
   落**不同轮**；
3. 断了窗口就开新轮，不把两周前的旧事并进今天。
"""

from __future__ import annotations

import unittest

from src import eventid as E


class _Cur(list):
    """假游标：`find()` 的返回值必须能迭代（真 mongo 返回 Cursor）。"""


class FakeColl:
    def __init__(self, docs=None):
        self.docs = {d["_id"]: dict(d) for d in (docs or [])}
        self.upserts = []

    def find(self, q, proj=None):
        ents = set(q.get("entity", {}).get("$in") or [])
        lo = (q.get("last_at") or {}).get("$gte") or 0
        return _Cur([dict(d) for d in self.docs.values()
                     if d.get("entity") in ents and float(d.get("last_at") or 0) >= lo])

    def find_one(self, q, proj=None):
        d = self.docs.get(q["_id"])
        return dict(d) if d else None

    def update_one(self, q, upd, upsert=False):
        _id = q["_id"]
        d = self.docs.setdefault(_id, {"_id": _id, "n": 0, "uids": [], "examples": []})
        d["n"] = int(d.get("n") or 0) + int(upd["$inc"]["n"])
        for k, v in (upd.get("$set") or {}).items():
            d[k] = v
        d["last_at"] = max(float(d.get("last_at") or 0), float(upd["$max"]["last_at"]))
        d["first_at"] = min(float(d.get("first_at") or 9e18), float(upd["$min"]["first_at"]))
        add = upd.get("$addToSet") or {}
        for k, spec in add.items():
            for v in (spec.get("$each") or []):
                if v not in d.setdefault(k, []):
                    d[k].append(v)
        self.upserts.append(_id)


class FakeDB:
    """假 store：只实现 `.client["monitor"]["event_ids"]` 这一条取集合的路径
    （真实 MongoStore 也不能下标，所以模块里走的就是这条路）。"""

    def __init__(self, coll):
        self.client = {"monitor": {"event_ids": coll}}


def test_acts_keeps_order_and_limit():
    t = "纽约华人厨师遇袭身亡，嫌犯已被逮捕，检方以二级谋杀罪起诉"
    got = E.acts(t)
    assert got[:3] == ["身亡", "被捕", "起诉"], got


def test_acts_empty_returns_empty():
    assert E.acts("今天天气不错，出门走了走") == []


def test_key_is_stable_and_不含随机():
    import time as _t
    ts = _t.mktime((2026, 12, 10, 3, 0, 0, 0, 0, -1))
    a = E.key_of("梁杰财", "身亡", ts)
    b = E.key_of("梁杰财", "身亡", ts)
    assert a == b and a.startswith("e:") and len(a) == 14


def test_same_event_different_words_same_round():
    """遇袭 / 遇害 / 身亡 说的是同一件事 —— 必须进同一轮。"""
    coll = FakeColl()
    db = FakeDB(coll)
    now = 1_800_000_000.0
    rows = [
        {"entity": "梁杰财", "uid": "1", "ts": now, "text": "华人厨师遇袭身亡"},
        {"entity": "梁杰财", "uid": "2", "ts": now + 600, "text": "遇害厨师身后事"},
        {"entity": "梁杰财", "uid": "3", "ts": now + 900, "text": "遇害者遗体今日运回"},
    ]
    st = E.assign(db, rows, write=True)
    ids = {r["event_id"] for r in rows}
    assert len(ids) == 1, ids
    assert st["new"] == 1 and st["n"] == 3
    assert list(coll.docs.values())[0]["n"] == 3
    assert rows[0]["event_acts"] == ["身亡"], rows[0]["event_acts"]


def test_new_development_starts_new_round():
    """遇袭 → 判决：同一实体、不同动作 = 两件事的一条新进展。"""
    coll = FakeColl()
    db = FakeDB(coll)
    now = 1_800_000_000.0
    rows = [
        {"entity": "梁杰财", "uid": "1", "ts": now, "text": "华人厨师遇袭身亡"},
        {"entity": "梁杰财", "uid": "9", "ts": now + 3600, "text": "嫌犯获刑25年 宣判"},
    ]
    E.assign(db, rows, write=True)
    assert rows[0]["event_id"] != rows[1]["event_id"]
    assert rows[0]["event_act"] == "身亡" and rows[1]["event_act"] in ("判决", "身亡")


def test_gap_opens_new_round():
    """隔了两周的同 (实体, 动作) 是新的一轮，不并进旧轮。"""
    now = 1_800_000_000.0
    old_eid = E.key_of("某公司", "召回", now - 14 * 86400)
    coll = FakeColl([{"_id": old_eid, "entity": "某公司", "act": "召回",
                      "first_at": now - 14 * 86400, "last_at": now - 14 * 86400, "n": 3}])
    db = FakeDB(coll)
    rows = [{"entity": "某公司", "uid": "1", "ts": now, "text": "再次召回 12 万件"}]
    st = E.assign(db, rows, write=True)
    assert rows[0]["event_id"] != old_eid
    assert st["new"] == 1 and st["join"] == 0


def test_join_existing_round():
    now = 1_800_000_000.0
    eid = E.key_of("某公司", "召回", now - 3600)
    coll = FakeColl([{"_id": eid, "entity": "某公司", "act": "召回",
                      "first_at": now - 3600, "last_at": now - 3600, "n": 1}])
    db = FakeDB(coll)
    rows = [{"entity": "某公司", "uid": "1", "ts": now, "text": "召回公告已下架"}]
    st = E.assign(db, rows, write=True)
    assert rows[0]["event_id"] == eid and st["join"] == 1


def test_no_action_falls_into_other_and_is_visible():
    """动作没命中不许静默丢：落「其它」并计数（R31 的「为什么没留下」）。"""
    coll = FakeColl()
    db = FakeDB(coll)
    rows = [{"entity": "拼豆", "uid": "1", "ts": 1_800_000_000.0, "text": "拼豆真好玩"}]
    st = E.assign(db, rows, write=True)
    assert rows[0]["event_act"] == E.OTHER
    assert st["no_act"] == 1
    assert "没命中词表" in E.line(st)


def test_line_says_what_happened():
    st = {"n": 10, "no_entity": 0, "no_act": 2, "join": 5, "new": 2, "rounds": 3, "keys": {}}
    s = E.line(st)
    assert "10 条帖" in s and "新开轮次 2" in s and "共 3 段" in s
