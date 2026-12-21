"""早期待核雷达测试（顶层函数，tests._runner 发现）。"""
from __future__ import annotations

import tempfile
from pathlib import Path

import yaml

from scripts import early_watch as EW


def _match(doc, flt):
    for k, v in (flt or {}).items():
        x = doc.get(k)
        if isinstance(v, dict):
            if "$in" in v and x not in v["$in"]:
                return False
            if "$gte" in v:
                if x is None or x < v["$gte"]:
                    return False
            if "$lte" in v:
                if x is None or x > v["$lte"]:
                    return False
            if "$ne" in v and x == v["$ne"]:
                return False
        elif x != v:
            return False
    return True


class _Coll:
    def __init__(self, docs=None):
        self.docs = list(docs or [])
        self.filters = []

    def find(self, flt, projection=None):
        self.filters.append(flt)
        return [dict(d) for d in self.docs if _match(d, flt)]

    def distinct(self, key, flt=None):
        return list({d.get(key) for d in self.docs
                     if _match(d, flt or {}) and d.get(key) is not None})

    def find_one(self, flt):
        for d in self.docs:
            if _match(d, flt):
                return dict(d)
        return None

    def replace_one(self, flt, doc, upsert=False):
        for i, d in enumerate(self.docs):
            if _match(d, flt):
                self.docs[i] = dict(doc)
                return
        self.docs.append(dict(doc))


class _DB:
    def __init__(self, colls):
        self.colls = {k: _Coll(v) for k, v in colls.items()}

    def __getitem__(self, name):
        return self.colls.setdefault(name, _Coll())


def _doc(mid, uid, text, ts, src="nonhot_word", topic="量子"):
    return {"_id": mid, "mid": mid, "uid": uid, "name": "u" + uid,
            "text": text, "fetched_at": ts, "src": src, "topic": topic}


def _cfg():
    cfg = EW.load_config()
    cfg.update({"window_s": 3600.0, "background_s": 21600.0,
                "min_uids": 2, "min_posts": 2, "novelty": 0.5,
                "max_posts": 100, "max_candidates": 10,
                "daily_k": 1, "alert_score_min": 1.0,
                "mode": "shadow", "write": True})
    return cfg


def _term_fn(text):
    hits = set()
    for t in ("量子手机", "旧闻"):
        if t in text:
            hits.add(t)
    return hits


def test_load_default_config_valid():
    cfg = EW.load_config()
    assert cfg["window_s"] == 3600.0
    assert cfg["mode"] == "shadow"
    assert cfg["write"] is True
    assert cfg["alert_score_min"] == 8.0


def test_load_config_rejects_bad_mode():
    raw = yaml.safe_load(EW.CFG_PATH.read_text(encoding="utf-8"))
    raw["mode"] = "live"
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "bad.yaml"
        p.write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")
        try:
            EW.load_config(p)
        except ValueError as e:
            assert "mode" in str(e)
        else:
            raise AssertionError("未知 mode 应报错")


def test_load_docs_dedupes_mid_and_keeps_first_seen():
    db = _DB({"posts": [
        _doc("m1", "u1", "量子手机", 1000.0),
        _doc("m1", "u1", "量子手机 重复抓取", 9000.0),
        _doc("m2", "u2", "旧闻", 9001.0),
    ]})
    docs = EW._load_docs(db, 0.0, 10000.0)
    by = {d["mid"]: d for d in docs}
    assert by["m1"]["ts"] == 1000.0
    assert by["m1"]["text"] == "量子手机"


def test_discover_writes_shadow_candidate_and_excludes_board():
    db = _DB({"posts": [
        _doc("m1", "u1", "量子手机 新消息", 9000.0),
        _doc("m2", "u2", "量子手机 另一个号", 9001.0),
        _doc("m3", "u3", "量子手机 第三个号", 9002.0),
    ]})
    cfg = _cfg()
    logs = []
    out = EW.run(db, cfg, now=10000.0, write=True, mode="shadow",
                 term_fn=_term_fn, log=logs.append)
    assert out["stats"]["alerts"] == 0
    assert out["stats"]["clusters"] == 1
    term = out["clusters"][0]["term"]
    assert term == "量子手机"
    assert out["clusters"][0]["n"] == 3 and out["clusters"][0]["uids"] == 3
    c = {d["_id"]: d for d in db["early_candidates"].docs}
    assert term in c and c[term]["status"] == "watch" and c[term]["rounds"] == 1
    assert db["early_alerts"].docs == []
    assert len(db["early_runs"].docs) == 1
    assert any("早期雷达" in s for s in logs)

    db2 = _DB({"posts": [
        _doc("n1", "v1", "量子手机", 9000.0),
        _doc("n2", "v2", "量子手机", 9001.0),
        _doc("n3", "v3", "量子手机", 9002.0),
    ], "hot_items": [{"word": "量子手机", "ts": 9900.0}]})
    out2 = EW.discover(db2, now=10000.0, since=6400.0, bg_since=-15200.0,
                       min_uids=2, min_posts=2, novelty=0.5,
                       term_fn=_term_fn, log=lambda s: None)
    assert out2[0] == []
    assert out2[1]["dropped"].get("on_board") == 1


def test_discover_excludes_watchwords():
    db = _DB({"posts": [
        _doc("m1", "u1", "量子手机", 9000.0),
        _doc("m2", "u2", "量子手机", 9001.0),
        _doc("m3", "u3", "量子手机", 9002.0),
    ], "watchwords": [{"_id": "量子手机", "state": "active"}]})
    got = EW.discover(db, now=10000.0, since=6400.0, bg_since=-15200.0,
                      min_uids=2, min_posts=2, novelty=0.5,
                      term_fn=_term_fn, log=lambda s: None)
    assert got[0] == []


def test_alert_plan_respects_daily_cap_and_already():
    clusters = [
        {"term": "a", "score": 10.0, "uids": 5, "n": 5},
        {"term": "b", "score": 9.0, "uids": 4, "n": 4},
        {"term": "c", "score": 8.0, "uids": 4, "n": 4},
        {"term": "d", "score": 2.0, "uids": 4, "n": 4},
    ]
    sel, defer = EW._alert_plan(clusters, already={"b"}, alerted_today=0,
                                daily_k=1, score_min=5.0)
    assert [d["term"] for d in sel] == ["a"]
    assert [d["term"] for d in defer] == ["c"]
    sel0, defer0 = EW._alert_plan(clusters, already=set(), alerted_today=1,
                                  daily_k=1, score_min=5.0)
    assert sel0 == [] and len(defer0) == 3


def test_render_report_is_lead_not_rumor_verdict():
    md = EW.render_report({"term": "量子手机", "members": ["量子手机", "量子"],
                           "n": 3, "uids": 3, "bg": 0, "novelty": 1.0,
                           "score": 3.45, "first_seen": 9000.0, "first_pub": 8000.0,
                           "sources": {"nonhot_word": 3},
                           "topics": {"量子": 3},
                           "samples": [{"mid": "m1", "uid": "u1", "name": "甲",
                                        "text": "这是样本", "src": "nonhot_word",
                                        "topic": "量子", "fetched_at": 9000.0,
                                        "pub_ts": 8000.0}]}, "20261221")
    assert "不是谣言判定" in md
    assert "量子手机" in md
    assert "怎么把这条线索核成结论" in md
    assert "early_verify" in md
    assert "m1" in md


def test_early_reports_are_not_card_scan_targets():
    from src.evidence.card import is_claim_lead_report
    d = EW.claim_dir("20261221")
    assert is_claim_lead_report(d / "early-量子手机.md")
    assert is_claim_lead_report(d / "lead-量子手机.md")
    assert not is_claim_lead_report(d / "claim-说法扩散-打拳.md")


def test_hot_terms_do_not_see_future_entries():
    db = _DB({"hot_items": [
        {"word": "旧热点", "ts": 9000.0},
        {"word": "未来热点", "ts": 12000.0},
    ]})
    got = EW._hot_terms(db, 10000.0)
    assert "旧热点" in got
    assert "未来热点" not in got


def test_cluster_representative_prefers_tagged_entity_over_geography():
    mids = {"m1", "m2", "m3"}
    rows = [
        {"term": "美国得克萨斯州", "n": 3, "uids": 3, "bg": 0,
         "novelty": 1.0, "score": 15.0, "first_seen": 1.0,
         "last_seen": 4.0, "first_pub": 1.0, "sources": {}, "topics": {},
         "samples": [], "tag_n": 0},
        {"term": "SpaceX星舰", "n": 3, "uids": 3, "bg": 0,
         "novelty": 1.0, "score": 15.0, "first_seen": 1.0,
         "last_seen": 4.0, "first_pub": 1.0, "sources": {}, "topics": {},
         "samples": [], "tag_n": 3},
    ]
    win = {"美国得克萨斯州": {"mids": mids}, "SpaceX星舰": {"mids": mids}}
    out = EW._cluster(rows, win)
    assert out[0]["term"] == "SpaceX星舰"
    assert out[0]["term_quality"] > 0
    assert "hashtag" in out[0]["representative_reason"]


def test_context_of_long_hot_entity_drops_residual_geography_cluster():
    def _fn(text):
        out = set()
        if "美国得克萨斯州" in text:
            out.add("美国得克萨斯州")
        if "#SpaceX星舰迎第16次试飞#" in text:
            out.add("SpaceX星舰迎第16次试飞")
        return out

    db = _DB({
        "posts": [
            _doc("m1", "u1", "#SpaceX星舰迎第16次试飞# 美国得克萨斯州", 9000.0),
            _doc("m2", "u2", "#SpaceX星舰迎第16次试飞# 美国得克萨斯州 现场", 9001.0),
            _doc("m3", "u3", "#SpaceX星舰迎第16次试飞# 美国得克萨斯州 发射台", 9002.0),
        ],
        "hot_items": [{"word": "SpaceX星舰迎第16次试飞", "ts": 9900.0}],
    })
    out, stats = EW.discover(
        db, now=10000.0, since=6400.0, bg_since=-15200.0,
        min_uids=2, min_posts=2, novelty=0.5,
        term_fn=_fn, log=lambda *a: None)
    assert out == []
    assert stats["dropped"].get("on_board_context") == 1
