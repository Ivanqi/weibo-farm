"""独立早期风险预测研究线测试（顶层函数）。"""
from __future__ import annotations

import datetime as dt

from src import early_research as ER
from src import times as T


def _get_path(doc, key):
    cur = doc
    for part in str(key).split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


def _match(doc, flt):
    for key, want in (flt or {}).items():
        got = _get_path(doc, key)
        if isinstance(want, dict):
            g = T.ts_of(got)
            for op, val in want.items():
                if op == "$gte" and g < T.ts_of(val):
                    return False
                if op == "$lte" and g > T.ts_of(val):
                    return False
                if op == "$gt" and g <= T.ts_of(val):
                    return False
                if op == "$lt" and g >= T.ts_of(val):
                    return False
        elif got != want:
            return False
    return True


class _Coll:
    def __init__(self, docs=None):
        self.docs = [dict(x) for x in (docs or [])]

    def find(self, flt=None, *args, **kwargs):
        return [dict(x) for x in self.docs if _match(x, flt or {})]

    def find_one(self, flt=None):
        for x in self.docs:
            if _match(x, flt or {}):
                return x
        return None

    def replace_one(self, flt, doc, upsert=False):
        for i, x in enumerate(self.docs):
            if _match(x, flt or {}):
                self.docs[i] = dict(doc)
                return None
        if upsert:
            self.docs.append(dict(doc))
        return None

    def count_documents(self, flt=None):
        return len(self.find(flt or {}))


class _DB:
    def __init__(self, colls=None):
        self.colls = {k: _Coll(v) for k, v in (colls or {}).items()}

    def __getitem__(self, name):
        return self.colls.setdefault(name, _Coll())


def _dt(ts: float):
    # 模拟 MongoClient 没开 tz_aware 时读回来的 naive UTC BSON datetime
    return dt.datetime.fromtimestamp(float(ts), dt.timezone.utc).replace(tzinfo=None)


def test_ontology_keeps_unknown_out_of_binary_classes():
    assert ER.normalize_outcome("refuted") == "refuted"
    assert ER.normalize_outcome("谣言") == "refuted"
    assert ER.normalize_outcome("unresolved") == "unverified"
    assert ER.normalize_outcome("随便什么词") == "unknown"
    assert ER.decision_class("refuted") == "positive"
    assert ER.decision_class("misleading") == "positive"
    assert ER.decision_class("confirmed") == "negative"
    assert ER.decision_class("unverified") == "unknown"
    assert ER.decision_class("uncheckable") == "unknown"
    assert ER.decision_class("未登记") == "unknown"


def test_readiness_blocks_without_true_negatives_and_passes_when_all_gates_met():
    labels = [
        {"outcome": "refuted", "term": "甲", "label_at": 10.0,
         "claim_id": "c1", "source_url": "https://e/1"},
        {"outcome": "misleading", "term": "乙", "label_at": 100000.0,
         "claim_id": "c2", "source_url": "https://e/2"},
        {"outcome": "unverified", "term": "丙", "label_at": 200000.0,
         "claim_id": "c3", "source_url": "https://e/3"},
    ]
    cfg = ER.load_config()
    cfg["gates"].update({
        "min_positive": 1, "min_negative": 1, "min_distinct_terms": 2,
        "min_time_span_days": 1, "min_label_at_coverage": 1.0,
        "min_claim_id_coverage": 1.0, "min_source_url_coverage": 1.0,
        "min_audit_labeled": 1,
    })
    doc = ER.readiness(labels, [], cfg)
    assert not doc["ready"]
    assert any(x["name"] == "negative_labels" for x in doc["blockers"])
    assert doc["labels"]["n_positive"] == 2
    assert doc["labels"]["n_negative"] == 0
    assert doc["labels"]["n_uncertain"] == 1

    labels.append({"outcome": "confirmed", "term": "丁", "label_at": 300000.0,
                   "claim_id": "c4", "source_url": "https://e/4"})
    samples = [{"status": "labeled", "label_id": "audit:1"}]
    doc2 = ER.readiness(labels, samples, cfg)
    assert doc2["ready"]
    assert doc2["stage"] == "ready_for_baseline"
    assert doc2["labels"]["n_negative"] == 1


def test_audit_sample_is_deterministic_records_frame_and_marks_pending():
    posts = [
        {"mid": "m1", "fetched_at": 105.0, "text": "第一条足够长的候选正文", "uid": "u1"},
        {"mid": "m2", "fetched_at": 106.0, "text": "第二条足够长的候选正文", "uid": "u2"},
        {"mid": "m3", "fetched_at": 107.0, "text": "第三条足够长的候选正文", "uid": "u3"},
        {"mid": "m4", "fetched_at": 107.0, "text": "短", "uid": "u4"},
        {"mid": "m2", "fetched_at": 108.0, "text": "重复的正文也够长", "uid": "u2"},
        {"mid": "outside", "fetched_at": 99.0, "text": "窗外但正文足够长", "uid": "u5"},
    ]
    db = _DB({"posts": posts})
    a = ER.audit_sample(db, start=100.0, end=110.0, n=2, seed=7,
                        min_text_chars=5, log=None)
    b = ER.audit_sample(db, start=100.0, end=110.0, n=2, seed=7,
                        min_text_chars=5, log=None)
    assert a["status"] == "ok"
    assert a["frame_n"] == 3
    assert a["sample_n"] == 2
    assert a["selection_prob"] == round(2 / 3, 6)
    assert [x["mid"] for x in a["samples"]] == [x["mid"] for x in b["samples"]]
    assert a["dropped"]["short_text"] == 1
    assert a["dropped"]["duplicate_mid"] == 1
    assert all(x["status"] == "pending" and x["label_id"] == "" for x in a["samples"])
    assert all(x["frame_n"] == 3 and x["selection_prob"] == a["selection_prob"]
               for x in a["samples"])

    truncated = ER.audit_sample(db, start=100.0, end=110.0, n=2, seed=7,
                                min_text_chars=5, max_scan=2, log=None)
    assert truncated["scan_truncated"]
    assert truncated["scanned"] == 2
    assert ER.save_samples(db, a["samples"]) == 2
    assert len(db["early_audit_samples"].docs) == 2


def test_snapshot_strict_asof_excludes_future_data_and_resolves_claim_id():
    posts = [
        {"mid": "m1", "uid": "u1", "name": "甲", "text": "正文", "when_ts": 100.0,
         "fetched_at": 110.0, "src": "nonhot_word", "kw": "甲", "topic": "T",
         "followers": 100, "verified_type": 0, "likes": 2, "comments": 3,
         "reposts": 4, "when": "x", "when_iso": "x"},
    ]
    comments = [
        {"mid": "m1", "cid": "c1", "uid": "u2", "name": "乙", "text": "可见评论",
         "at": _dt(120.0), "fetched_at": _dt(125.0), "likes": 5, "fans": 30},
        {"mid": "m1", "cid": "c2", "uid": "u3", "name": "丙", "text": "未来评论",
         "at": _dt(135.0), "fetched_at": _dt(136.0), "likes": 1, "fans": 20},
        {"mid": "m1", "cid": "c3", "uid": "u4", "name": "丁", "text": "未来才抓到",
         "at": _dt(120.0), "fetched_at": _dt(140.0), "likes": 1, "fans": 20},
    ]
    edges = [
        {"seed_mid": "m1", "uid": "u2", "at": 115.0, "first_seen": 116.0,
         "fans": 30, "text": "可见转发"},
        {"seed_mid": "m1", "uid": "u3", "at": 135.0, "first_seen": 136.0,
         "fans": 20, "text": "未来转发"},
        {"seed_mid": "m1", "uid": "u4", "at": 115.0, "first_seen": 140.0,
         "fans": 20, "text": "未来才看见"},
    ]
    users = [{"uid": "u1", "fetched_at": 140.0,
              "profile": {"name": "未来画像", "followers": 9999}}]
    stats = [
        {"meta": {"mid": "m1"}, "at": _dt(125.0), "reposts": 4, "comments": 3,
         "likes": 2, "n_reposters": 1},
        {"meta": {"mid": "m1"}, "at": _dt(135.0), "reposts": 400, "comments": 300,
         "likes": 200, "n_reposters": 100},
    ]
    verifs = [{"claim_id": "claim-1", "samples": [{"mid": "m1"}]}]
    db = _DB({"posts": posts, "comments": comments, "diffusion_edges": edges,
              "users": users, "post_stats": stats,
              "early_verifications": verifs})
    doc = ER.snapshot_claim(db, mid="m1", at_ts=130.0, log=None)
    assert doc["status"] == "ok"
    assert doc["post"]["mid"] == "m1"
    assert doc["comments"]["visible"] == 1
    assert doc["comments"]["dropped_future"] == 2
    assert doc["diffusion"]["visible"] == 1
    assert doc["diffusion"]["dropped_future"] == 2
    assert doc["profile"]["status"] == "not_yet_fetched"
    assert doc["latest_stats"]["reposts"] == 4
    assert doc["features"]["comments_n"] == 1
    assert doc["features"]["profile_followers"] is None
    assert doc["features"]["age_s"] == 30.0

    early = ER.snapshot_claim(db, mid="m1", at_ts=105.0, log=None)
    assert early["status"] == "unavailable"
    assert "尚未抓取" in early["reason"]
    assert early["post"] is None

    via_id = ER.snapshot_claim(db, claim_id="claim-1", at_ts=130.0, log=None)
    assert via_id["status"] == "ok"
    assert via_id["mid"] == "m1"
    assert ER.save_snapshot(db, doc) == 1
    assert len(db["early_research_snapshots"].docs) == 1


def test_label_summary_unknown_outcome_is_not_double_counted():
    s = ER.label_summary([{"outcome": "unverified"}, {"outcome": "weird"}])
    assert s["n_uncertain"] == 1
    assert s["n_unknown_outcome"] == 1


def test_render_readiness_names_blockers_and_caveats():
    doc = ER.readiness([], [], ER.load_config())
    md = ER.render_readiness(doc)
    assert "未就绪" in md
    assert "negative_labels" in md or "属实" in md
    assert "不是生产阈值" in md
    assert "未核实" in md
    assert "不训练分类器" in md
    assert "PNG" not in md
