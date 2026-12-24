"""独立早期风险预测研究线测试（顶层函数）。"""
from __future__ import annotations

import datetime as dt
import tempfile
from pathlib import Path

from src import early_eval as EE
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


def test_unknown_labels_do_not_dilute_decision_coverage():
    labels = [
        {"outcome": "refuted", "term": "甲", "label_at": 10.0,
         "claim_id": "c1", "source_url": "https://e/1"},
        {"outcome": "confirmed", "term": "乙", "label_at": 20.0,
         "claim_id": "c2", "source_url": "https://e/2"},
        {"outcome": "unverified", "term": "丙", "label_at": 30.0},
        {"outcome": "uncheckable", "term": "丁", "label_at": 40.0},
    ]
    lab = ER.label_summary(labels)
    assert lab["decision_total"] == 2
    assert lab["decision_claim_id_coverage"] == 1.0
    assert lab["decision_source_url_coverage"] == 1.0
    assert lab["claim_id_coverage"] == 0.5
    assert lab["source_url_coverage"] == 0.5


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


def test_audit_template_lists_pending_and_optional_labeled():
    samples = [
        {"_id": "s1", "mid": "m1", "text": "第一条待标注正文", "kw": "甲",
         "topic": "T", "src": "nonhot_word", "pub_ts": 100.0,
         "fetched_at": 101.0, "status": "pending"},
        {"_id": "s2", "mid": "m2", "text": "第二条已经标过", "status": "labeled",
         "outcome": "refuted"},
    ]
    rows = ER.audit_template(samples)
    assert [x["sample_id"] for x in rows] == ["s1"]
    assert rows[0]["mid"] == "m1"
    assert rows[0]["text"] == "第一条待标注正文"
    assert rows[0]["outcome"] == ""
    assert rows[0]["label_at"] == 0.0
    assert "annotator" in rows[0] and "source_url" in rows[0]
    assert rows[0]["harm_level"] == "" and rows[0]["review_cost"] == ""
    all_rows = ER.audit_template(samples, include_labeled=True)
    assert [x["sample_id"] for x in all_rows] == ["s1", "s2"]
    assert all_rows[1]["outcome"] == "refuted"


def test_audit_label_requires_evidence_and_writes_all_or_nothing():
    samples = [
        {"_id": "s1", "mid": "m1", "text": "样本一条足够长正文", "kw": "甲",
         "topic": "T", "pub_ts": 100.0, "fetched_at": 101.0, "status": "pending",
         "selection_prob": 0.1, "frame_n": 10, "sample_n": 1},
        {"_id": "s2", "mid": "m2", "text": "样本二条足够长正文", "kw": "乙",
         "topic": "T", "pub_ts": 102.0, "fetched_at": 103.0, "status": "pending",
         "selection_prob": 0.1, "frame_n": 10, "sample_n": 1},
    ]
    db = _DB({"early_audit_samples": samples})
    bad = [
        {"sample_id": "s1", "outcome": "refuted", "annotator": "甲",
         "source_url": "", "label_at": 200.0},
        {"sample_id": "s2", "outcome": "confirmed", "annotator": "乙",
         "source_url": "https://e/2", "label_at": 201.0},
    ]
    failed = ER.apply_audit_labels(db, bad, now=300.0, write=True, log=None)
    assert failed["status"] == "invalid"
    assert len(failed["errors"]) == 1
    assert failed["written_labels"] == 0
    assert db["early_labels"].docs == []
    assert db["early_audit_samples"].find_one({"_id": "s1"})["status"] == "pending"

    good = [
        {"sample_id": "s1", "outcome": "refuted", "annotator": "甲",
         "source_url": "https://e/1", "label_at": 200.0, "note": "一手回应",
         "harm_level": "2", "review_cost": "1.5"},
        {"sample_id": "s2", "outcome": "confirmed", "annotator": "乙",
         "source_url": "https://e/2", "label_at": 201.0,
         "harm_weight": "4.5"},
    ]
    preview = ER.apply_audit_labels(db, good, now=300.0, write=False, log=None)
    assert preview["status"] == "ok"
    assert preview["written_labels"] == 0
    assert db["early_labels"].docs == []

    ok = ER.apply_audit_labels(db, good, now=300.0, write=True, log=None)
    assert ok["status"] == "ok"
    assert ok["written_labels"] == 2
    assert ok["written_samples"] == 2
    lab = db["early_labels"].find_one({"_id": "s1"})
    assert lab["source_type"] == "audit"
    assert lab["claim_id"] == "post:m1"
    assert lab["mid"] == "m1"
    assert lab["annotator"] == "甲"
    assert lab["label_at"] == 200.0
    assert lab["selection_prob"] == 0.1
    assert lab["harm_level"] == 2
    assert lab["harm_weight"] == 3.0
    assert lab["harm_weight_source"] == "level"
    assert lab["review_cost"] == 1.5
    lab2 = db["early_labels"].find_one({"_id": "s2"})
    assert lab2["harm_level"] is None
    assert lab2["harm_weight"] == 4.5
    assert lab2["harm_weight_source"] == "input"
    sample = db["early_audit_samples"].find_one({"_id": "s1"})
    assert sample["status"] == "labeled"
    assert sample["label_id"] == "s1"
    assert sample["outcome"] == "refuted"
    assert sample["annotator"] == "甲"


def test_audit_label_rejects_invalid_harm_fields_without_writing():
    sample = {"_id": "s1", "mid": "m1", "text": "样本足够长正文内容",
              "kw": "甲", "topic": "T", "pub_ts": 100.0,
              "fetched_at": 101.0, "status": "pending"}
    db = _DB({"early_audit_samples": [sample]})
    bad = [{
        "sample_id": "s1", "outcome": "refuted", "annotator": "甲",
        "source_url": "https://e/1", "label_at": 200.0,
        "harm_level": "9", "review_cost": "1",
    }]
    failed = ER.apply_audit_labels(db, bad, now=300.0, write=True, log=None)
    assert failed["status"] == "invalid"
    assert failed["written_labels"] == 0
    assert any("harm_level" in str(e) for e in failed["errors"])
    assert db["early_labels"].docs == []
    assert ER.parse_harm_level("高") == 3
    assert ER.parse_harm_level("2") == 2
    assert ER.parse_harm_level("") is None
    assert ER.parse_review_cost("") is None
    assert ER.parse_review_cost("2.5") == 2.5
    assert ER.harm_weight_from_level(2) == 3.0


def test_stored_audit_labels_enter_research_labels_and_resolve_claim_mid():
    db = _DB({"early_labels": [
        {"_id": "s1", "label_id": "s1", "term": "甲", "claim": "甲被查",
         "outcome": "refuted", "label_at": 200.0, "claim_id": "post:m1",
         "mid": "m1", "source_type": "audit", "source_url": "https://e/1",
         "match_terms": ["甲"], "patterns": [], "annotator": "甲"},
    ]})
    stored = EE.from_stored(db)
    assert len(stored) == 1
    assert stored[0]["outcome"] == "refuted"
    assert stored[0]["claim_id"] == "post:m1"

    with tempfile.TemporaryDirectory() as td:
        cfg = Path(td) / "early_labels.yaml"
        cfg.write_text("sources:\n  stored: true\nmanual: []\n", encoding="utf-8")
        rows = EE.build_labels(db=db, cfg_path=cfg, now=300.0)
    assert [x["_id"] for x in rows] == ["s1"]
    assert rows[0]["outcome"] == "refuted"
    assert rows[0]["imported_at"] == 300.0
    assert ER._resolve_mid(db, "post:m1") == "m1"

    posts = [{"mid": "m1", "uid": "u1", "text": "正文", "when_ts": 100.0,
              "fetched_at": 110.0, "src": "nonhot_word", "kw": "甲",
              "topic": "T", "followers": 100, "verified_type": 0,
              "likes": 2, "comments": 3, "reposts": 4}]
    snap = ER.snapshot_claim(_DB({"early_labels": db["early_labels"].docs,
                                  "posts": posts}),
                             claim_id="post:m1", at_ts=120.0, log=None)
    assert snap["status"] == "ok"
    assert snap["mid"] == "m1"
