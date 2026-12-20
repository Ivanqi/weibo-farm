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


def _page(users, since_id=""):
    return {"ok": 1, "data": {
        "cards": [{"card_group": [{"user": u} for u in users]}],
        "cardlistInfo": {"since_id": since_id},
    }}


def test_fetch_following_paginates_dedupes_and_stops():
    s = _FakeSession([
        _page([{"id": 1, "screen_name": "甲"}, {"id": 2, "screen_name": "乙"}], "20"),
        _page([{"id": 2, "screen_name": "乙"}, {"id": 3, "screen_name": "丙"}], ""),
    ])
    rows, done = NF.fetch_following(s, "99", log=lambda _: None)
    assert done is True
    assert [r["uid"] for r in rows] == ["1", "2", "3"]
    assert "since_id=20" in s.urls[1][0]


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
    rows, nxt = NF.following_page(s, "99")
    assert [r["uid"] for r in rows] == ["7"]
    assert rows[0]["name"] == "七"
    assert nxt == ""


def test_merge_and_append_preserve_existing_comments_and_dedupe():
    existing = [{"uid": "1", "name": "甲", "why": "seed"}]
    follows = [
        {"uid": "1", "name": "甲"},
        {"uid": "2", "name": "乙"},
        {"uid": "3", "name": "丙"},
        {"uid": "3", "name": "丙"},
    ]
    new_rows = NF.merge_accounts(existing, follows, "99")
    assert [r["uid"] for r in new_rows] == ["2", "3"]
    assert all(r["why"] == "following:99" for r in new_rows)

    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "accounts.yaml"
        p.write_text("# 注释要保留\naccounts:\n  - {uid: '1', name: '甲', why: seed}\n",
                     encoding="utf-8")
        assert NF.append_accounts(p, new_rows, "99") == 2
        text = p.read_text(encoding="utf-8")
        assert "# 注释要保留" in text
        raw = yaml.safe_load(text)
        assert [a["uid"] for a in raw["accounts"]] == ["1", "2", "3"]
        assert raw["accounts"][1]["why"] == "following:99"


def test_append_accounts_noop_and_wrong_shape():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "accounts.yaml"
        p.write_text("accounts:\n  - {uid: '1', name: x}\n", encoding="utf-8")
        assert NF.append_accounts(p, [], "99") == 0
        p.write_text("accounts: []\nother: 1\n", encoding="utf-8")
        try:
            NF.append_accounts(p, [{"uid": "2", "name": "y", "why": "z"}], "99")
        except ValueError as e:
            assert "accounts" in str(e)
        else:
            raise AssertionError("unexpected top-level keys must raise")
