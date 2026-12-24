"""历史标签与无未来泄漏回放测试（顶层函数）。"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

import yaml

from src import early_eval as EE


class _Coll:
    def __init__(self, docs=None):
        self.docs = list(docs or [])

    def find(self, flt):
        return [dict(d) for d in self.docs]


class _DB:
    def __init__(self, colls=None):
        self.colls = {k: _Coll(v) for k, v in (colls or {}).items()}

    def __getitem__(self, name):
        return self.colls.setdefault(name, _Coll())


def test_build_labels_from_sources_and_counts():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        facts = [
            {"id": "f1", "subject": "某公司", "claim": "某公司被查",
             "verdict_kind": "refuted", "known_at": "2026-11-01",
             "url": "https://example.com/f1", "basis": "官方辟谣"},
        ]
        cases = [
            {"slug": "case1", "subject": "某地", "claim": "某地发生某事",
             "final": "谣言，四项不成立", "since": "2026-11-02",
             "until": "2026-11-03", "url": "https://example.com/c1"},
        ]
        verifs = [
            {"_id": "t1", "term": "测试候选", "claim_id": "c1",
             "claim_title": "测试断言", "status": "unverified",
             "checked_at": 1700000000.0, "stop_reason": "待查"},
        ]
        (root / "facts.json").write_text(json.dumps(facts, ensure_ascii=False),
                                         encoding="utf-8")
        (root / "cases.yaml").write_text(yaml.safe_dump(cases, allow_unicode=True),
                                         encoding="utf-8")
        (root / "config").mkdir()
        cfg = root / "config" / "labels.yaml"
        cfg.write_text(yaml.safe_dump({
            "sources": {"factlib": "facts.json",
                        "cases": ["cases.yaml"], "verifications": True},
            "manual": [],
        }, allow_unicode=True), encoding="utf-8")
        db = _DB({"early_verifications": verifs})
        labels = EE.build_labels(db=db, cfg_path=cfg, now=1700000001.0)
        counts = EE.label_counts(labels)
        assert counts["total"] == 3
        assert counts["by_source"] == {"factlib": 1, "case": 1, "verification": 1}
        assert counts["by_outcome"]["refuted"] == 2
        assert counts["by_outcome"]["unverified"] == 1
        assert all(x.get("label_at") for x in labels)
        by_source = {x["source_type"]: x for x in labels}
        assert by_source["factlib"]["claim_id"] == "f1"
        assert by_source["case"]["claim_id"] == "case1"


def test_match_labels_requires_relevant_terms():
    label = {"_id": "L1", "label_id": "L1", "term": "SpaceX星舰",
             "outcome": "refuted", "match_terms": ["SpaceX星舰"],
             "patterns": []}
    hit = EE.match_labels({
        "term": "美国得克萨斯州",
        "members": ["美国得克萨斯州"],
        "samples": [{"text": "SpaceX星舰第16次试飞因泄漏取消。"}],
    }, [label])
    assert hit and hit[0]["label_id"] == "L1"
    miss = EE.match_labels({
        "term": "TCL电视",
        "members": ["TCL电视"],
        "samples": [{"text": "电视促销"}],
    }, [label])
    assert miss == []


def test_evaluate_counts_lead_and_late_with_asof_window():
    from scripts import early_watch as EW

    labels = [
        {"_id": "L1", "label_id": "L1", "term": "量子手机",
         "outcome": "refuted", "match_terms": ["量子手机"],
         "patterns": [], "label_at": 2500.0},
        {"_id": "L2", "label_id": "L2", "term": "旧闻",
         "outcome": "refuted", "match_terms": ["旧闻"],
         "patterns": [], "label_at": -10.0},
    ]
    old = EW.discover

    def _fake(db, **kw):
        return ([{"term": "量子手机", "members": ["量子手机"],
                  "samples": [{"text": "量子手机 新消息"}], "score": 3.0}],
                {"dropped": {}})

    EW.discover = _fake
    try:
        doc = EE.evaluate(None, labels, start=0.0, end=3000.0, step_s=1000.0,
                          top_k=1, log=None)
    finally:
        EW.discover = old
    assert doc["windows"] == 3
    assert doc["labels_in_period"] == 1
    assert doc["labels_hit"] == 1
    assert doc["labels_early"] == 1
    assert doc["top_hits_early"] >= 1
    assert doc["lead_s"]["median"] == 1500.0
    assert doc["precision_at_k"] > 0


def test_render_report_names_limits_and_no_auto_false_positive():
    md = EE.render_report({
        "start": 0.0, "end": 3600.0, "step_s": 3600.0,
        "window_s": 3600.0, "background_s": 21600.0,
        "windows": 1, "empty_windows": 0,
        "labels_total": 2, "labels_in_period": 1, "labels_hit": 1,
        "labels_early": 1, "labels_late": 0, "labels_missed": 0,
        "top_k": 5, "precision_at_k": 0.2,
        "hits": [{"term": "某事件", "candidate_term": "某事件",
                  "rank": 1, "at": 0.0, "label_at": 3600.0, "lead_s": 3600.0}],
        "missed": [], "notes": ["未匹配标签不是自动误报"],
    })
    assert "Precision@5" in md
    assert "未匹配不是自动误报" in md
    assert "某事件" in md
