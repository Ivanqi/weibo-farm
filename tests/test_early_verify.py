"""早期线索 L2 核验单测试（顶层函数，tests._runner 发现）。"""
from __future__ import annotations

from types import SimpleNamespace

from src.early import Referent
from scripts import early_verify as EV


class _Coll:
    def __init__(self, docs=None):
        self.docs = list(docs or [])

    def find(self, flt):
        out = []
        for d in self.docs:
            ok = True
            for k, v in flt.items():
                if isinstance(v, dict) and "$in" in v and d.get(k) not in v["$in"]:
                    ok = False
                elif not isinstance(v, dict) and d.get(k) != v:
                    ok = False
            if ok:
                out.append(dict(d))
        return out


class _DB:
    def __init__(self, posts=None):
        self.posts = _Coll(posts or [])

    def __getitem__(self, name):
        if name == "posts":
            return self.posts
        return _Coll([])


def _post(mid, text, pub=100.0):
    return {"mid": mid, "uid": "u1", "name": "测试号", "text": text,
            "when_ts": pub, "fetched_at": pub + 1, "reposts": 1,
            "comments": 2, "likes": 3, "followers": 10}


def _cand(text="", samples=None):
    return {"_id": "测试候选", "term": "测试候选", "samples": samples or
            [{"mid": "m1", "uid": "u1", "name": "测试号", "text": text,
              "src": "nonhot_word", "topic": "测试", "fetched_at": 100.0,
              "pub_ts": 99.0}]}


def _stub_verdict(stance="unverified", referents=None, facts=None, evidence=None):
    return SimpleNamespace(stance=stance, verify_todo=["查官方原文"],
                           fact_hits=facts or [], evidence=evidence or [],
                           referents=referents or [])


class _Det:
    def __init__(self, v):
        self.v = v

    def scan(self, *args, **kwargs):
        return self.v


def test_pick_claim_prefers_factual_statement():
    from src.rumor import Post
    from src.claimspot import spot_one
    posts = [
        Post(mid="m1", uid="u1", name="甲", verified_type=-1,
             text="我觉得今天的心情很好，所有的相遇都是久别重逢。",
             raw_time="", ts=100.0),
        Post(mid="m2", uid="u2", name="乙", verified_type=-1,
             text="某公司被列为失信被执行人，涉案金额 100 万元。",
             raw_time="", ts=101.0),
    ]
    c = EV.pick_claim(posts)
    assert c.mid == "m2"
    assert c.predicates
    assert c.score >= spot_one(posts[0]).score


def test_candidate_posts_uses_full_text_and_pub_ts():
    cand = _cand("截断...")
    db = _DB([_post("m1", "这是完整正文，包含被截断之前没有的内容。", pub=1700000000.0)])
    posts = EV.candidate_posts(db, cand)
    assert len(posts) == 1
    assert "完整正文" in posts[0].text
    assert posts[0].ts == 1700000000.0
    assert posts[0].mid == "m1"


def test_assess_marks_marketing_text_uncheckable():
    db = _DB([_post("m1", "所有的相遇都是久别重逢，所有的别离都是未来可期。")])
    c = _cand("所有的相遇都是久别重逢，所有的别离都是未来可期。")
    doc = EV.assess(db, c, det=_Det(_stub_verdict("unverified")), log=lambda *a: None)
    assert doc["status"] == "uncheckable"
    assert doc["checkable"] is False
    assert "具体可检验" in doc["status_label"]
    assert any("没有可检验" in x for x in doc["todo"])


def test_assess_marks_dated_news_unverified_with_referent():
    text = "2026年12月20日，某机构发布了一份通报，称测试结果属实。"
    db = _DB([_post("m1", text, pub=1700000100.0)])
    c = _cand(text)
    v = _stub_verdict("unverified", referents=[Referent("日期", "12月20日", "查当日通报")])
    doc = EV.assess(db, c, det=_Det(v), log=lambda *a: None)
    assert doc["status"] == "unverified"
    assert doc["checkable"] is True
    assert doc["referents"][0]["kind"] == "日期"
    assert "未定" in doc["status_label"] or "未获证据" in doc["status_label"]


def test_assess_preserves_strong_fact_refuted_status():
    text = "某公司被列为失信被执行人，成老赖。"
    db = _DB([_post("m1", text)])
    c = _cand(text)
    from src.early import FactHit
    v = _stub_verdict("refuted", referents=[Referent("机构", "某公司", "查执行信息")],
                      facts=[FactHit("f1", "法律层级", "被执行人不等同于失信被执行人",
                                     "某规定", "成老赖")])
    doc = EV.assess(db, c, det=_Det(v), log=lambda *a: None)
    assert doc["status"] == "refuted"
    assert doc["fact_hits"][0]["fact_id"] == "f1"
    assert "已证伪" in doc["status_label"]


def test_render_has_verification_actions_and_decision_thresholds():
    doc = {
        "term": "测试候选", "status": "unverified", "status_label": "未获证据",
        "checkable": True, "claim_text": "某公司被列为失信被执行人",
        "claim_subject": "某公司", "claim_predicates": ["被执行"],
        "claim_score": 0.7, "samples": [], "evidence": [], "fact_hits": [],
        "live_status": "ok", "live_hits": [], "notes_status": "not_run",
        "note_count": 0, "todo": ["查官方原文"], "referents": [],
        "queries": ["某公司 辟谣"], "verdict": "", "verdict_label": "",
    }
    md = EV.render(doc)
    assert "下一步具体查什么" in md
    assert "什么证据才够下什么结论" in md
    assert "不实/证伪" in md
    assert "未定" in md
    assert "未获证据" in md
    assert "某公司 辟谣" in md


def test_set_verdict_requires_evidence_link_for_factual_verdict():
    doc = {"_id": "x", "term": "x", "status": "unverified"}
    try:
        EV.set_verdict(None, doc, "refuted", evidence_url="", note="口头判断")
    except ValueError as e:
        assert "evidence-url" in str(e)
    else:
        raise AssertionError("refuted 没有证据链接应被拒绝")
    out = EV.set_verdict(None, doc, "refuted", evidence_url="https://example.invalid/a",
                         note="官方通报")
    assert out["verdict_label"] == "不实"
    assert out["evidence_url"] == "https://example.invalid/a"
    out2 = EV.set_verdict(None, doc, "unresolved", note="等官方回应")
    assert out2["verdict_label"] == "未定"
    assert out["status"] == "refuted"
    assert out["status_source"] == "human"
    assert "停止继续搜索" in out["stop_reason"]


def test_apply_status_keeps_auto_status_without_human_verdict():
    doc = {"status": "unverified", "auto_status": "conflicting",
           "status_source": "local", "verdict": ""}
    out = EV.apply_status(doc)
    assert out["status"] == "conflicting"
    assert out["status_source"] == "local"


def test_claim_subject_prefers_brand_event_over_geography():
    from src.rumor import Post
    from src.claimspot import spot_one
    p = Post(mid="m1", uid="u1", name="测试", verified_type=-1,
             text="美国得克萨斯州南部的星舰基地 SpaceX 星舰第16次试飞取消，发射前叫停。",
             raw_time="", ts=1.0)
    c = spot_one(p)
    assert "SpaceX" in c.subject
    assert "星舰" in c.subject
    assert "得克萨斯州" != c.subject
    assert "取消" in c.predicates or "叫停" in c.predicates


def test_claim_subject_keeps_complete_event_hashtag():
    from src.rumor import Post
    from src.claimspot import spot_one
    p = Post(mid="m2", uid="u2", name="测试", verified_type=-1,
             text="#SpaceX星舰发射前紧急叫停# 美国得克萨斯州星舰基地消息。",
             raw_time="", ts=1.0)
    c = spot_one(p)
    assert c.subject == "SpaceX星舰发射前紧急叫停"
    assert "叫停" in c.subject


def test_render_card_sections_and_web_ledger():
    doc = {
        "term": "美国得克萨斯州", "claim_id": "a37b83a9",
        "claim_title": "SpaceX星舰发射前紧急叫停",
        "status": "unverified", "status_label": "未获证据",
        "status_source": "local", "checkable": True,
        "claim_text": "SpaceX 星舰试飞取消", "claim_subject": "SpaceX星舰",
        "claim_predicates": ["取消"], "claim_score": 0.7,
        "samples": [], "evidence": [], "fact_hits": [],
        "live_status": "not_run", "live_hits": [], "notes_status": "not_run",
        "web_status": "ok", "web_hits": [{
            "authority": "media", "title": "报道", "url": "https://example.com/a",
            "snippet": "摘要", "query": "SpaceX星舰 取消"}],
        "web_plan": ["SpaceX星舰 取消"], "web_queries": [],
        "todo": ["查官方原文"], "referents": [], "queries": ["SpaceX星舰 辟谣"],
        "verdict": "", "verdict_label": "", "stop_reason": "未完成检索",
    }
    md = EV.render(doc)
    for heading in ("## 0. 结论", "## 2. 首发时序", "## 8. 怎么复核",
                    "下一步具体查什么", "什么证据才够下什么结论",
                    "### 外部搜索引擎线索", "报道", "https://example.com/a"):
        assert heading in md, heading
    assert "美国得克萨斯州" not in EV.card_subject(doc)
    assert EV.card_rel(doc, "20261221").startswith(
        "article/evidence/20261221/claim/claim-早期线索-SpaceX星舰")
    out = EV.build_and_write_early(None, doc, write=False, day="20261221")
    assert out["ok"] is True
    assert out["verdict"] == "claim_early"
    assert out["card"] == EV.card_rel(doc, "20261221")
    assert "## 4. 什么证据才够下什么结论" in out["body"]


def test_render_external_titles_translated_and_links_clickable():
    doc = {
        "term": "测试候选", "status": "unverified", "status_label": "未获证据",
        "status_source": "local", "checkable": True,
        "claim_text": "SpaceX星舰第16次试飞前紧急叫停",
        "claim_subject": "SpaceX星舰", "claim_predicates": [],
        "claim_score": 0.7, "samples": [], "evidence": [], "fact_hits": [],
        "web_status": "ok", "web_translate_status": "ok",
        "web_hits": [{
            "authority": "media",
            "title": "SpaceX Starship Flight 16 scrubbed due to leak",
            "title_zh": "SpaceX星舰第16次因泄漏取消发射",
            "url": "https://example.com/a", "snippet": "摘要"}],
        "web_plan": [], "web_queries": [], "todo": [],
        "referents": [], "queries": [], "verdict": "", "verdict_label": "",
    }
    md = EV.render(doc)
    assert "[SpaceX星舰第16次因泄漏取消发射](<https://example.com/a>)" in md
    assert "[media] SpaceX Starship Flight 16 scrubbed due to leak（https://" not in md


def test_assess_records_web_failure_explicitly():
    from src import websearch as W
    old = W.run_search

    def _boom(*a, **k):
        raise RuntimeError("network down")

    W.run_search = _boom
    try:
        text = "2026年12月20日，某机构发布了一份通报，称测试结果属实。"
        db = _DB([_post("m1", text, pub=1700000100.0)])
        c = _cand(text)
        v = _stub_verdict("unverified", referents=[Referent("日期", "12月20日", "查通报")])
        doc = EV.assess(db, c, web=True, det=_Det(v), log=lambda *a: None)
        assert doc["web_status"] == "failed"
        assert "network down" in doc["web_error"]
    finally:
        W.run_search = old


def test_render_shows_selection_reason_and_claim_features():
    doc = {
        "term": "美国得克萨斯州", "claim_id": "a37b83a9",
        "claim_title": "SpaceX星舰发射前紧急叫停",
        "status": "unverified", "status_label": "未获证据",
        "status_source": "local", "checkable": True,
        "claim_text": "SpaceX 星舰试飞取消", "claim_subject": "SpaceX星舰",
        "claim_predicates": ["取消"], "claim_score": 0.8,
        "selection": {
            "term": "SpaceX星舰", "status": "watch",
            "members": ["SpaceX星舰", "美国得克萨斯州"],
            "n": 10, "uids": 10, "bg": 0, "novelty": 1.0, "score": 15.0,
            "first_seen": 100.0, "first_pub": 99.0,
            "term_tag_hits": 10, "term_quality": 5,
            "representative_reason": "同簇按 hashtag命中数 > 实体质量选代表",
        },
        "features": {
            "claim_score": 0.8, "claim_predicates": ["取消"],
            "predicate_count": 1, "checkable": True,
            "sample_count": 10, "unique_uids": 10, "evidence_count": 0,
            "fact_hit_count": 0, "web_hit_count": 0,
        },
        "samples": [], "evidence": [], "fact_hits": [],
        "web_status": "not_run", "web_hits": [], "web_plan": [],
        "web_queries": [], "todo": [], "referents": [], "queries": [],
        "verdict": "", "verdict_label": "",
    }
    md = EV.render(doc)
    assert "为什么雷达选中这条线索" in md
    assert "不是谣言概率" in md
    assert "SpaceX星舰" in md
    assert "断言特征" in md
    assert "谓词 取消（1 个）" in md


def test_assess_marks_legacy_geographic_term_corrected_from_claim():
    text = "SpaceX星舰发射前紧急叫停，现场直播。"
    db = _DB([_post("m1", text, pub=1700000100.0)])
    cand = {"_id": "美国得克萨斯州", "term": "美国得克萨斯州",
            "samples": [{"mid": "m1", "uid": "u1", "name": "测试号",
                         "text": text, "src": "nonhot_word",
                         "topic": "Starbase", "fetched_at": 100.0,
                         "pub_ts": 99.0}]}
    v = _stub_verdict("unverified")
    doc = EV.assess(db, cand, det=_Det(v), log=lambda *a: None)
    sel = doc["selection"]
    assert sel["term_source"] == "claim_correction"
    assert sel["legacy_term"] == "美国得克萨斯州"
    assert sel["term"] == "SpaceX星舰"
    md = EV.render(doc)
    assert "旧口径" in md and "已弃用" in md
    assert "美国得克萨斯州" in md and "SpaceX星舰" in md
    assert "旧口径未记录 hashtag/词质分" in md
