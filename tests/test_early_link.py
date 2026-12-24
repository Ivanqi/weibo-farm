"""早期风险研究线：factlib 标签到帖子 mid 的严格链接测试（顶层函数）。"""
from __future__ import annotations

from types import SimpleNamespace

from src import early_link as EL


def _label(label_id="f1", outcome="refuted", patterns=None, term="甲"):
    return {
        "label_id": label_id, "_id": label_id, "claim_id": label_id,
        "source_type": "factlib", "outcome": outcome,
        "term": term, "patterns": patterns or ["断言X"],
        "label_at": 1000.0,
    }


class _FakeFB:
    def __init__(self, hits):
        self.hits = hits

    def check(self, text):
        return [SimpleNamespace(**x) for x in self.hits.get(text, [])]


class _Coll:
    def __init__(self):
        self.docs = {}

    def find_one(self, flt):
        for doc in self.docs.values():
            ok = True
            for key, val in (flt or {}).items():
                if doc.get(key) != val:
                    ok = False
                    break
            if ok:
                return doc
        return None

    def replace_one(self, flt, row, upsert=False):
        self.docs[row["_id"]] = dict(row)


class _DB:
    def __init__(self):
        self.colls = {}

    def __getitem__(self, name):
        return self.colls.setdefault(name, _Coll())


def test_strict_link_accepts_only_pre_label_and_non_soft_hits():
    labels = [
        _label(),
        _label("f2", outcome="unverified"),
        _label("f3", outcome="confirmed"),
    ]
    posts = [
        {"mid": "m1", "text": "严格帖", "when_ts": 100.0, "fetched_at": 200.0},
        {"mid": "m2", "text": "软帖", "when_ts": 100.0, "fetched_at": 210.0},
        {"mid": "m3", "text": "严格帖晚抓", "when_ts": 100.0, "fetched_at": 1100.0},
        {"mid": "m4", "text": "严格帖发布晚", "when_ts": 300.0, "fetched_at": 200.0},
    ]
    fb = _FakeFB({
        "严格帖": [{"fact_id": "f1", "matched": "断言X"}],
        "软帖": [{"fact_id": "f1", "matched": "甲（软匹配 70%）"}],
        "严格帖晚抓": [{"fact_id": "f1", "matched": "断言X"}],
        "严格帖发布晚": [{"fact_id": "f1", "matched": "断言X"}],
    })
    doc = EL.link_labels(labels, candidate_posts=posts, factbase=fb, log=None)
    assert [x["mid"] for x in doc["links"]] == ["m1"]
    assert doc["links"][0]["accepted"] is True
    assert doc["links"][0]["method"] == "factlib_strict_regex"
    assert len(doc["soft_candidates"]) == 1
    assert doc["soft_candidates"][0]["accepted"] is False
    st = doc["stats"]
    assert st["factlib_labels"] == 3 and st["target_labels"] == 2
    assert st["accepted"] == 1 and st["soft_hits"] == 1
    assert st["rejected"]["fetch_after_label"] == 1
    assert st["rejected"]["pub_after_fetch"] == 1


def test_earliest_accepted_mid_wins_when_multiple_posts_match():
    labels = [_label()]
    posts = [
        {"mid": "later", "text": "严格帖", "when_ts": 100.0, "fetched_at": 300.0},
        {"mid": "earlier", "text": "严格帖", "when_ts": 100.0, "fetched_at": 200.0},
    ]
    fb = _FakeFB({"严格帖": [{"fact_id": "f1", "matched": "断言X"}]})
    doc = EL.link_labels(labels, candidate_posts=posts, factbase=fb, log=None)
    assert len(doc["links"]) == 1
    assert doc["links"][0]["mid"] == "earlier"
    assert doc["stats"]["strict_hits"] == 2


def test_save_and_read_accepted_link_round_trip():
    db = _DB()
    link = {"label_id": "f1", "mid": "m1", "accepted": True}
    assert EL.save_links(db, [link]) == 1
    assert EL.linked_mid(db, "f1") == "m1"
    assert EL.linked_mid(db, "f2") == ""
    db["early_label_links"].replace_one({"_id": "f1"}, {
        "_id": "f1", "mid": "m1", "accepted": False})
    assert EL.linked_mid(db, "f1") == ""


def test_patterns_include_cross_language_aliases_and_invalid_are_counted():
    lab = _label(term="贝索斯", patterns=["贝索斯.{0,6}植发"])
    pats = EL._patterns_for(lab)
    assert any("bezos" in p for p in pats)
    good, bad = EL._valid_patterns(["abc", "[", "abc"])
    assert good == ["abc"] and bad == 1
