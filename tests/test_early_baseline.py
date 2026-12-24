"""早期风险预测研究线：首轮简单基线测试（顶层函数）。"""
from __future__ import annotations

import numpy as np

from src import early_baseline as EB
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

    def count_documents(self, flt=None):
        return len(self.find(flt or {}))


class _DB:
    def __init__(self, colls=None):
        self.colls = {k: _Coll(v) for k, v in (colls or {}).items()}

    def __getitem__(self, name):
        return self.colls.setdefault(name, _Coll())


def test_build_dataset_uses_only_decidable_labels_and_pre_label_fetch():
    db = _DB({
        "posts": [
            {"mid": "m1", "uid": "u1", "text": "突发紧急叫停", "when_ts": 100.0,
             "fetched_at": 110.0, "likes": 1, "comments": 0, "reposts": 0},
            {"mid": "m2", "uid": "u2", "text": "正常照常进行", "when_ts": 100.0,
             "fetched_at": 110.0, "likes": 2, "comments": 1, "reposts": 2},
            {"mid": "m4", "uid": "u4", "text": "已晚于标签才抓取", "when_ts": 100.0,
             "fetched_at": 150.0},
        ],
    })
    labels = [
        {"label_id": "a", "outcome": "refuted", "mid": "m1",
         "claim_id": "post:m1", "label_at": 200.0, "source_type": "audit",
         "term": "甲", "harm_level": "2", "review_cost": "2.5"},
        {"label_id": "b", "outcome": "confirmed", "mid": "m2",
         "claim_id": "post:m2", "label_at": 200.0, "source_type": "audit", "term": "乙"},
        {"label_id": "c", "outcome": "unverified", "mid": "m1",
         "claim_id": "post:m1", "label_at": 200.0, "source_type": "audit"},
        {"label_id": "d", "outcome": "refuted", "claim_id": "missing",
         "label_at": 200.0, "source_type": "factlib"},
        {"label_id": "e", "outcome": "confirmed", "mid": "m4",
         "claim_id": "post:m4", "label_at": 100.0, "source_type": "audit"},
    ]
    doc = EB.build_dataset(db, labels, cfg=ER.load_config(), log=None)
    rows = doc["rows"]
    assert [r["mid"] for r in rows] == ["m1", "m2"]
    assert [r["y"] for r in rows] == [1, 0]
    assert doc["stats"]["decision_labels"] == 4
    assert doc["stats"]["unknown_excluded"] == 1
    assert doc["stats"]["with_mid"] == 3
    assert doc["stats"]["skipped"]["no_mid"] == 1
    assert doc["stats"]["skipped"]["fetch_after_label"] == 1
    assert "source_url" not in rows[0]
    assert "claim" not in rows[0]
    assert rows[0]["at_ts"] == 110.0
    assert rows[0]["harm_level"] == 2
    assert rows[0]["harm_weight"] == 3.0
    assert rows[0]["harm_weight_source"] == "level"
    assert rows[0]["review_cost"] == 2.5
    assert rows[0]["review_cost_defaulted"] is False
    assert rows[1]["harm_level"] is None and rows[1]["harm_weight"] is None
    assert rows[1]["review_cost"] == 1.0
    assert rows[1]["review_cost_defaulted"] is True
    assert doc["stats"]["labels_with_harm_level"] == 1
    assert doc["stats"]["positive_with_harm_weight"] == 1
    assert doc["stats"]["rows_review_cost_defaulted"] == 1


def test_metrics_handle_ties_and_no_positive_cases():
    m = EB.metrics([0, 0, 1, 1], [0.1, 0.4, 0.8, 0.9])
    assert m["ap"] == 1.0
    assert m["precision_at_5"] == 0.5
    assert m["recall_at_10"] == 1.0
    assert 0.0 <= m["brier"] <= 1.0
    tied = EB.metrics([1, 0], [0.5, 0.5])
    assert tied["ap"] == 0.5
    assert tied["roc_auc"] == 0.5
    assert tied["brier"] == 0.25
    none_pos = EB.metrics([0, 0], [0.2, 0.4])
    assert none_pos["ap"] is None
    assert none_pos["roc_auc"] is None


def test_tfidf_and_logistic_use_training_only_and_rank_signal():
    texts = ["紧急叫停消息", "紧急叫停公告", "正常天气", "正常上课", "正常生活"]
    tf = EB.TfidfChar(min_df=1, max_features=100).fit(texts[:2])
    X_train = tf.transform(texts[:2])
    X_all = tf.transform(texts)
    assert X_train.shape[1] == X_all.shape[1]
    assert np.allclose(np.linalg.norm(X_train, axis=1), 1.0)
    assert np.allclose(np.linalg.norm(X_all[2:], axis=1), 0.0)
    X = np.array([[0.0], [0.0], [1.0], [1.0]])
    y = np.array([0, 0, 1, 1])
    w, b = EB.fit_logistic(X, y, l2=0.01, steps=2000, lr=0.5)
    p = EB.predict_logistic(X, w, b)
    assert p[0] < 0.5 < p[2]


def test_build_dataset_uses_accepted_link_when_label_has_no_mid():
    db = _DB({
        "posts": [
            {"mid": "m1", "uid": "u1", "text": "事实断言正文", "when_ts": 100.0,
             "fetched_at": 110.0, "src": "nonhot_word"},
        ],
        "early_label_links": [
            {"_id": "fact1", "label_id": "fact1", "mid": "m1", "accepted": True},
        ],
    })
    labels = [{
        "label_id": "fact1", "claim_id": "fact1",
        "outcome": "refuted", "source_type": "factlib", "label_at": 200.0,
        "term": "甲", "text": "x",
    }]
    doc = EB.build_dataset(db, labels, cfg=ER.load_config(), log=None)
    assert doc["stats"]["linked_mid"] == 1
    assert [r["mid"] for r in doc["rows"]] == ["m1"]
    assert doc["rows"][0]["post_src"] == "nonhot_word"


def test_evaluate_reports_rolling_splits_and_block_bootstrap():
    rows = []
    for i in range(20):
        rows.append({
            "id": "b%02d" % i, "mid": "bm%d" % i, "claim_id": "post:bm%d" % i,
            "y": 1 if i % 3 == 0 else 0, "outcome": "refuted" if i % 3 == 0 else "confirmed",
            "source_type": "audit", "term": "t", "at_ts": 1000.0 + i * 100.0,
            "pub_ts": 900.0 + i * 100.0, "label_at": 5000.0,
            "text": ("突发紧急叫停" if i % 3 == 0 else "正常发布") + str(i),
            "features": {"age_s": 100.0, "post_likes": i, "followers": 1000},
            "post_src": "nonhot_word",
        })
    cfg = ER.load_config()
    cfg["baseline"].update({
        "steps": 40, "text_min_df": 1, "text_max_features": 30,
        "rolling_train_fracs": [0.5, 0.6, 0.8],
        "bootstrap_reps": 60, "bootstrap_blocks": 5, "bootstrap_seed": 7,
    })
    doc = EB.evaluate(rows, cfg=cfg, dataset_stats={"snapshots_ok": len(rows)}, log=None)
    splits = doc["rolling"]["splits"]
    assert [x.get("train_frac") for x in splits] == [0.5, 0.6, 0.8]
    assert all(x.get("status") == "ok" for x in splits)
    assert all(x["train_n"] > 0 and x["test_n"] > 0 for x in splits)
    for x in splits:
        assert set(x["models"]) == {"prevalence", "numeric_logreg",
                                    "text_char_ngram_logreg", "combined_logreg"}
    boot = doc["bootstrap"]
    assert boot["blocks"] == 5 and boot["reps"] == 60
    assert "ap" in boot["fields"] and "ci_low" in boot["fields"]["ap"]
    md = EB.render_report(doc)
    assert "替代时间切点" in md and "时间块 bootstrap" in md


def test_compare_early_watch_coverage_and_alerts():
    rows = [
        {"id": "a", "mid": "m1", "y": 1, "at_ts": 100.0, "post_src": "nonhot_word"},
        {"id": "b", "mid": "m2", "y": 0, "at_ts": 110.0, "post_src": "seed"},
        {"id": "c", "mid": "m3", "y": 0, "at_ts": 110.0, "post_src": "nonhot_word"},
    ]

    def fake_discover(db, **kwargs):
        return ([
            {"term": "甲", "score": 9.0, "mids": ["m1"]},
            {"term": "乙", "score": 3.0, "mids": ["m3"]},
        ], {})

    doc = EB.compare_early_watch(db=None, rows=rows, discover_fn=fake_discover,
                                 log=None)
    assert doc["n"] == 3
    assert doc["alerts_n"] == 2
    assert doc["coverage"]["covered"] == 2
    assert doc["positive_coverage"]["covered"] == 1
    assert doc["negative_coverage"]["covered"] == 1
    assert doc["by_source"]["seed"]["covered"] == 0
    assert doc["top_alerts"]["5"]["n"] == 2
    assert doc["top_alerts"]["5"]["true_positive"] == 1
    assert doc["top_alerts"]["5"]["false_positive"] == 1
    assert doc["ranking"]["ap"] is not None
    md = EB.render_report({"stage": "exploratory_baseline", "radar": doc})
    assert "early_watch 同口径对照" in md


def test_evaluate_reports_calibration_abstention_and_budget_curve():
    rows = []
    for i in range(40):
        y = 1 if i % 4 == 0 else 0
        rows.append({
            "id": "t%02d" % i, "mid": "tm%d" % i, "claim_id": "post:tm%d" % i,
            "outcome": "refuted" if y else "confirmed", "y": y,
            "source_type": "audit", "term": "t", "at_ts": 1000.0 + i * 100.0,
            "pub_ts": 900.0 + i * 100.0, "label_at": 9000.0,
            "text": ("突发紧急叫停" if y else "正常发布") + str(i),
            "features": {"age_s": 100.0, "post_likes": i * (2 if y else 1)},
            "harm_weight": 3.0 if y else 0.0,
            "post_src": "nonhot_word",
        })
    cfg = ER.load_config()
    cfg["baseline"].update({
        "steps": 80, "text_min_df": 1, "text_max_features": 50,
        "rolling_train_fracs": [], "bootstrap_reps": 0,
    })
    cfg["triage"].update({
        "calibration_folds": 3, "calibration_steps": 150,
        "review_threshold": 0.5, "review_budget": 8,
        "abstain_thresholds": [0.3, 0.5, 0.7], "budgets": [5, 10],
    })
    doc = EB.evaluate(rows, cfg=cfg, dataset_stats={"snapshots_ok": len(rows)}, log=None)
    cal = doc["calibration"]
    assert cal["validation_n"] > 0
    assert "raw" in cal["test_metrics"] and "calibrated" in cal["test_metrics"]
    tri = doc["triage"]
    assert tri["harm_measured"] is True
    assert tri["n"] == doc["split"]["test_n"]
    assert [x["threshold"] for x in tri["thresholds"]] == [0.3, 0.5, 0.7]
    assert [x["budget"] for x in tri["budgets"]] == [5, 10]
    assert "coverage" in tri["thresholds"][0]
    assert "abstention_rate" in tri["policy"]
    assert "precision" in tri["budgets"][0]
    assert tri["budgets"][0]["false_positive_per_true_positive"] is not None or \
        tri["budgets"][0]["true_positive"] == 0
    md = EB.render_report(doc)
    assert "校准（仅组合模型）" in md
    assert "弃权与有限核查预算" in md
    assert "FP/TP" in md
    assert "成本预算曲线" in md
    assert tri["cost_note"] and tri["harm_measured"] is True


def test_triage_harm_requires_positive_weights_and_cost_budget():
    rows = [
        {"id": "a", "y": 1, "harm_weight": 2.0, "review_cost": 2.0},
        {"id": "b", "y": 0, "harm_weight": None},
        {"id": "c", "y": 1, "harm_weight": 1.0},
    ]
    tcfg = {
        "abstain_thresholds": [0.5], "budgets": [2],
        "cost_budgets": [2.0], "review_threshold": 0.5,
        "review_budget": 2, "default_review_cost": 1.0,
    }
    out = EB._triage_eval(rows, [1, 0, 1], [0.9, 0.8, 0.2], tcfg)
    assert out["harm_measured"] is True
    assert out["thresholds"][0]["harm_capture_rate"] == 2.0 / 3.0
    cb = out["cost_budgets"][0]
    assert cb["reviewed"] == 1 and cb["reviewed_cost"] == 2.0
    assert cb["true_positive"] == 1 and cb["false_positive"] == 0

    rows[2]["harm_weight"] = None
    out2 = EB._triage_eval(rows, [1, 0, 1], [0.9, 0.8, 0.2], tcfg)
    assert out2["harm_measured"] is False
    assert out2["harm_missing_positive"] == 1
    assert out2["thresholds"][0]["harm_capture_rate"] is None


def test_group_and_window_holdout_do_not_leak_groups_or_time():
    rows = []
    for i, (term, y) in enumerate([
        ("A", 1), ("A", 0), ("B", 1), ("C", 0), ("D", 1), ("E", 0),
    ]):
        rows.append({
            "id": "g%d" % i, "y": y, "term": term, "at_ts": 100.0 + i,
            "claim_id": "post:g%d" % i, "text": "x" + str(i),
            "features": {"age_s": 1.0},
        })
    folds = EB._group_holdout_folds(rows, 2)
    assert len(folds) == 2
    all_groups = {EB._group_key(r) for r in rows}
    for held in folds:
        held_groups = {EB._group_key(r) for r in held}
        train_groups = all_groups - held_groups
        assert held_groups and train_groups
        assert not (held_groups & train_groups)
    wfolds, nb = EB._window_holdout_folds(rows, 4)
    assert nb == 4 and len(wfolds) >= 1
    for j, train, test, _blocks in wfolds:
        assert j >= 1
        assert max(r["at_ts"] for r in train) < min(r["at_ts"] for r in test)


def test_evaluate_reports_group_and_window_holdout_sections():
    rows = []
    for i in range(24):
        y = 1 if i % 4 == 0 else 0
        rows.append({
            "id": "h%02d" % i, "mid": "hm%d" % i,
            "claim_id": "post:hm%d" % i, "term": "group%d" % (i % 8),
            "outcome": "refuted" if y else "confirmed", "y": y,
            "source_type": "audit", "at_ts": 1000.0 + i * 10.0,
            "pub_ts": 900.0 + i * 10.0, "label_at": 9000.0,
            "text": ("突发紧急叫停" if y else "正常发布") + str(i),
            "features": {"age_s": 100.0, "post_likes": i},
            "review_cost": 1.0 if y else 2.0,
            "post_src": "nonhot_word",
        })
    cfg = ER.load_config()
    cfg["baseline"].update({
        "steps": 40, "text_min_df": 1, "text_max_features": 30,
        "rolling_train_fracs": [], "bootstrap_reps": 0,
        "group_holdout_folds": 2, "time_window_blocks": 3,
    })
    cfg["triage"].update({
        "calibration_folds": 2, "calibration_steps": 80,
        "budgets": [5], "cost_budgets": [3.0], "abstain_thresholds": [0.5],
    })
    doc = EB.evaluate(rows, cfg=cfg, dataset_stats={"snapshots_ok": len(rows)},
                      log=None)
    assert doc["group_holdout"]["folds"]
    assert doc["window_holdout"]["blocks"] == 3
    assert doc["window_holdout"]["folds"]
    assert doc["triage"]["harm_measured"] is False
    md = EB.render_report(doc)
    assert "分组 holdout" in md and "时间窗 holdout" in md
    assert "成本预算曲线" in md


def test_evaluate_time_split_and_report_shape():
    rows = []
    # 前 10 条较早、后 10 条较晚；正类在时间上有意分布在不同位置。
    for i in range(20):
        rows.append({
            "id": "r%02d" % i,
            "mid": "m%d" % i,
            "claim_id": "post:m%d" % i,
            "outcome": "refuted" if i % 3 == 0 else "confirmed",
            "y": 1 if i % 3 == 0 else 0,
            "source_type": "audit",
            "term": "t",
            "at_ts": 1000.0 + i * 100.0,
            "pub_ts": 900.0 + i * 100.0,
            "label_at": 5000.0,
            "text": ("突发紧急叫停" if i % 3 == 0 else "正常发布") + str(i),
            "features": {"age_s": 100.0, "post_likes": i, "followers": 1000},
        })
    cfg = ER.load_config()
    cfg["baseline"].update({"steps": 50, "text_min_df": 1, "text_max_features": 30})
    doc = EB.evaluate(rows, cfg=cfg, dataset_stats={"snapshots_ok": len(rows)}, log=None)
    assert doc["split"]["train_n"] + doc["split"]["test_n"] == 20
    assert doc["split"]["train_n"] > 0 and doc["split"]["test_n"] > 0
    assert set(doc["models"]) == {"prevalence", "numeric_logreg",
                                  "text_char_ngram_logreg", "combined_logreg"}
    assert doc["models"]["combined_logreg"]["test_metrics"]["n"] == doc["split"]["test_n"]
    train, test, _cut = EB._split_rows(rows, 0.7)
    assert max(r["at_ts"] for r in train) < min(r["at_ts"] for r in test)
    md = EB.render_report(doc)
    assert "模型结果（测试集）" in md
    assert "combined_logreg" not in md or "数值 + 文本 + logistic" in md
    assert "时间外切分" in md
