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
