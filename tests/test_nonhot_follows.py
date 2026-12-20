"""关注列表同步到非热搜账号池（scripts/nonhot_follows.py）的纯逻辑测试。"""
from __future__ import annotations

import tempfile
from pathlib import Path

import yaml

import scripts.nonhot_follows as NF


class _FakeSession:
    def __init__(self, pages):
        self.pages = list(pages)
        self.urls = []

    def get_json(self, url, **kw):
        self.urls.append((url, kw))
        if not self.pages:
            return {"ok": 0, "msg": "no more"}
        return self.pages.pop(0)


def _page(users, total=0, next_cursor=0):
    return {"ok": 1, "users": users, "total_number": total,
            "next_cursor": next_cursor}


def test_fetch_following_paginates_dedupes_and_stops():
    s = _FakeSession([
        _page([{"id": 1, "screen_name": "甲"}, {"id": 2, "screen_name": "乙"}], 3, 20),
        _page([{"id": 2, "screen_name": "乙"}, {"id": 3, "screen_name": "丙"}], 3, 0),
    ])
    rows, done = NF.fetch_following(s, "99", log=lambda _: None)
    assert done is True
    assert [r["uid"] for r in rows] == ["1", "2", "3"]
    assert "page=2" in s.urls[1][0]
    assert "/friendships/friends" in s.urls[0][0]


def test_following_page_rejects_blocked_response():
    s = _FakeSession([{"ok": 0, "msg": "博主设置仅针对粉丝展示全部关注"}])
    try:
        NF.following_page(s, "99")
    except RuntimeError as e:
        assert "关注" in str(e)
    else:
        raise AssertionError("blocked response must raise")


def test_following_page_excludes_host_and_blank_users():
    s = _FakeSession([_page([{"id": 99, "screen_name": "采集号"},
                             {"id": "", "screen_name": "坏行"},
                             {"id": 7, "screen_name": "七"}])])
    rows, total, more = NF.following_page(s, "99")
    assert [r["uid"] for r in rows] == ["7"]
    assert rows[0]["name"] == "七"
    assert (total, more) == (0, False)


class _PoolColl:
    """最小集合替身：够跑 sync_follows / load_pool。"""

    def __init__(self, docs=None):
        self.docs = {str(d.get("_id")): dict(d) for d in (docs or [])}
        self.ops = []

    def find(self, query):
        return [dict(v) for v in self.docs.values()]

    def find_one(self, query):
        return dict(self.docs[str(query.get("_id"))]) if str(query.get("_id")) in self.docs else None

    def update_one(self, query, update, upsert=False):
        self.ops.append((query, update, upsert))
        uid = str(query.get("_id"))
        if uid in self.docs:
            self.docs[uid].update(update.get("$set", {}))
        elif upsert:
            d = {"_id": uid}
            d.update(update.get("$setOnInsert", {}))
            d.update(update.get("$set", {}))
            self.docs[uid] = d
        else:
            raise AssertionError("update_one without match")

    def delete_one(self, query):
        self.docs.pop(str(query.get("_id")), None)


class _PoolDB:
    def __init__(self, docs=None):
        self.db = {"nonhot_accounts": _PoolColl(docs)}


def test_sync_follows_writes_db_preserves_seed_and_prunes_only_following():
    db = _PoolDB([
        {"_id": "1", "uid": "1", "name": "甲", "why": "sources"},
        {"_id": "2", "uid": "2", "name": "乙", "why": "following:99"},
        {"_id": "3", "uid": "3", "name": "丙", "why": "following:99"},
        {"_id": "4", "uid": "4", "name": "丁", "why": "following:77"},
    ])
    st = NF.NP.sync_follows(db, "99", [
        {"uid": "1", "name": "甲新"},
        {"uid": "2", "name": "乙"},
        {"uid": "5", "name": "戊"},
        {"uid": "5", "name": "戊重复"},
        {"uid": "", "name": "空"},
    ])
    assert st["added"] == 1 and st["updated"] == 1
    assert st["removed"] == 1 and st["unchanged"] == 1
    pool = {r["uid"]: r for r in NF.NP.load_pool(db)}
    assert set(pool) == {"1", "2", "4", "5"}
    assert pool["1"]["why"] == "sources" and pool["1"]["name"] == "甲新"
    assert pool["5"]["why"] == "following:99"
    assert pool["4"]["why"] == "following:77"

    st2 = NF.NP.sync_follows(db, "99", [{"uid": "2", "name": "乙"}],
                             prune=False)
    assert st2["removed"] == 0
    assert "5" in {r["uid"] for r in NF.NP.load_pool(db)}


def test_import_yaml_migrates_seed_and_skips_old_following():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "accounts.yaml"
        p.write_text(
            "accounts:\n"
            "  - {uid: '1', name: '甲', why: sources}\n"
            "  - {uid: '2', name: '乙', why: 'following:99'}\n",
            encoding="utf-8",
        )
        db = _PoolDB()
        st = NF.NP.import_yaml(db, p, skip_why_prefix="following:")
        assert st["added"] == 1
        rows = NF.NP.load_pool(db)
        assert [r["uid"] for r in rows] == ["1"]
        assert rows[0]["why"] == "sources"
