"""非热搜定时采集（scripts/nonhot_watch.py）的纯逻辑测试。"""
from __future__ import annotations

import tempfile
import time
from pathlib import Path

import scripts.nonhot_watch as NW


class _FakeColl:
    def __init__(self, docs=None):
        self.docs = list(docs or [])
        self.updates = []

    def find(self, query, projection=None):
        return list(self.docs)

    def update_one(self, query, update, upsert=False):
        self.updates.append((query, update, upsert))
        return None


class _FakeDB:
    def __init__(self, docs=None, accounts=None):
        self.db = {"nonhot_seen": _FakeColl(docs),
                   "nonhot_accounts": _FakeColl(accounts)}


def test_load_default_config_and_accounts():
    cfg = NW.load_config()
    assert cfg["interval_s"] >= 30
    assert cfg["account"]["limit"] >= 1
    assert cfg["watchword"]["sort"] in ("realtime", "hot")
    assert cfg["hashtag"]["targets"], "hashtag 目标不应为空"
    db = _FakeDB(accounts=[
        {"_id": "2", "name": "乙", "why": "sources"},
        {"_id": "1", "name": "甲", "why": "following:9"},
        {"_id": "1", "name": "重复", "why": "manual"},
    ])
    accts = NW.load_accounts(db)
    assert [a["uid"] for a in accts] == ["1", "2"]
    assert accts[0]["name"] == "甲"
    assert len({a["uid"] for a in accts}) == len(accts)


def test_load_config_rejects_bad_target_and_sort():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "bad.yaml"
        p.write_text("watchword:\n  sort: nope\n", encoding="utf-8")
        try:
            NW.load_config(p)
        except ValueError as e:
            assert "sort" in str(e)
        else:
            raise AssertionError("bad sort should raise")
        p.write_text("hashtag:\n  targets:\n    - topic: ''\n      tag: x\n",
                     encoding="utf-8")
        try:
            NW.load_config(p)
        except ValueError as e:
            assert "topic" in str(e)
        else:
            raise AssertionError("empty topic should raise")


def test_match_topic_and_topic_of_word():
    assert NW._match_topic("今天聊彩礼和婚恋") == "彩礼"
    assert NW._match_topic("这只流浪狗很可爱") == "宠物动保"
    assert NW._match_topic("一条无关的篮球新闻") != "彩礼"
    assert NW._topic_of_word("虐猫") == "宠物动保"
    assert NW._topic_of_word("彩礼") == "彩礼"
    assert NW._topic_of_word("一个未登记的新词") == "一个未登记的新词"


def test_mblog_row_maps_fields_and_age():
    m = {
        "mid": 123456,
        "text": "正文内容...全文",
        "created_at": "Sun Dec 20 15:00:00 +0800 2026",
        "reposts_count": 3, "comments_count": 2, "attitudes_count": 9,
        "pic_num": 1, "user": {"id": 99, "screen_name": "测试号",
                                "verified_type": 0, "followers_count": 1234},
    }
    r = NW._mblog_row(m, "nonhot_account")
    assert r["mid"] == "123456" and r["uid"] == "99"
    assert r["name"] == "测试号"
    assert r["likes"] == 9 and r["reposts"] == 3 and r["comments"] == 2
    assert r.get("text_truncated") is True
    assert "followers" in r and "verified_type" in r
    from datetime import datetime, timezone, timedelta
    ts = datetime(2026, 12, 20, 15, 0, tzinfo=timezone(timedelta(hours=8))).timestamp()
    assert NW._age_ok({"when": "Sun Dec 20 15:00:00 +0800 2026"}, 1.0, ts + 60) is True
    assert NW._age_ok({"when": "Sun Dec 20 15:00:00 +0800 2026"}, 1.0, ts + 7200) is False
    assert NW._age_ok({"when": ""}, 1.0, time.time()) is True


def test_rotation_uses_last_at_and_kind_order():
    db = _FakeDB([
        {"_id": "acct:2", "last_at": 200},
        {"_id": "acct:1", "last_at": 100},
        {"_id": "kw:b", "last_at": 300},
        {"_id": "tag:甲:乙", "last_at": 400},
    ])
    accts = [{"uid": "1", "name": "a"}, {"uid": "2", "name": "b"},
             {"uid": "3", "name": "c"}]
    got = NW._plan_accounts(db, accts, 2)
    assert [a["uid"] for a in got] == ["3", "1"], got
    targets = [{"topic": "甲", "tag": "乙"}, {"topic": "丙", "tag": "丁"}]
    got2 = NW._plan_hashtags(targets, db, 1)
    assert got2[0]["tag"] == "丁", got2


def test_mark_seen_inserts_with_upsert_and_rounds():
    db = _FakeDB()
    NW._mark_seen(db, "kw:测试", "kw", 123.0, print, word="测试")
    q, upd, upsert = db.db["nonhot_seen"].updates[-1]
    assert q == {"_id": "kw:测试"} and upsert is True
    assert upd["$set"]["kind"] == "kw" and upd["$set"]["last_at"] == 123.0
    assert upd["$inc"]["rounds"] == 1
    assert upd["$set"]["word"] == "测试"


def test_downgrade_spam_only_when_anchor_offtopic():
    class _D:
        module = "spam"
        verdict = "同步行为"
        hit = True
        detail = {"anchor": {"text": "今天是无关的篮球新闻", "name": "某号"}}

    d = _D()
    NW._downgrade_spam(d, "留学生")
    assert d.hit is False
    assert d.verdict == "同批号转发与本议题无关"
    assert d.detail["anchor_offtopic"] is True

    class _E:
        module = "spam"
        verdict = "同步行为"
        hit = True
        detail = {"anchor": {"text": "留学生回国", "name": "某号"}}

    e = _E()
    NW._downgrade_spam(e, "留学生")
    assert e.hit is True and e.verdict == "同步行为"
