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
         "claim_id": "post:m1", "label_at": 200.0, "source_type": "audit", "term": "甲"},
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
