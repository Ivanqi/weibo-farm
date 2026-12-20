"""热词说法线索模块测试（顶层函数，tests._runner 发现）。"""
from __future__ import annotations

from src import hot_claims as HC


def _rows():
    return [
        {
            "mid": "m1", "uid": "u1", "name": "甲",
            "text": "2009年陕西文科状元，668分，西北工业大学附属中学毕业，36岁，"
                    "后来去北大读法学，现在是文化产业硕士",
            "pub_ts": 100.0, "likes": 12, "word": "36岁文科状元被妈妈催婚",
        },
        {
            "mid": "m2", "uid": "u2", "name": "乙",
            "text": "刚看完了完整的采访，首先澄清一下，这并不是网传北大的文科状元，"
                    "只是同名同姓。她说高考考了550分，上的是江西师范大学教育技术专业，"
                    "江西人，年龄也不是36岁",
            "pub_ts": 200.0, "likes": 30, "word": "36岁文科状元被妈妈催婚",
        },
        {
            "mid": "m3", "uid": "u3", "name": "丙",
            "text": "文科状元被妈妈催婚，评论区都在讨论同名同姓的事",
            "pub_ts": 300.0, "likes": 2, "word": "36岁文科状元被妈妈催婚",
        },
    ]


def test_neighbor_words_finds_shared_long_segment():
    all_words = [
        "36岁文科状元被妈妈催婚",
        "36岁文科状元无房无车靠贷款",
        "女子被妈妈催婚",
        "文科状元",
        "别人家的孩子",
    ]
    got = HC.neighbor_words("36岁文科状元被妈妈催婚", all_words, k=3)
    assert "36岁文科状元无房无车靠贷款" in got
    assert "36岁文科状元被妈妈催婚" not in got
    assert "别人家的孩子" not in got
    assert len(got) <= 3


def test_extract_facets_splits_school_province_score_year_age():
    f = HC.extract_facets(
        "2009年陕西文科状元，668分，西北工业大学附属中学，36岁；"
        "另一种说法是2009年陕西高考550分，江西人，上的是江西师范大学"
    )
    assert "2009" in f["year"]
    assert "668" in f["score"] and "550" in f["score"]
    assert "36" in f["age"]
    assert "陕西" in f["province"] and "江西" in f["province"]
    assert "西北工业大学附属中学" in f["school"]
    assert "江西师范大学" in f["school"]
    assert "江西师范大学" not in f.get("province", [])


def test_is_correction_recognizes_targeted_denial_and_skips_plain_negation():
    assert HC.is_correction("并不是网传的文科状元，只是同名同姓")
    # 没有身份/学历语境的「假的/辟谣」可能是别的事（例如食品谣言），不算本线索
    assert not HC.is_correction("刚刚查了一下，这是假的，已经辟谣")
    assert not HC.is_correction("是不是文科状元不重要")
    assert not HC.is_correction("并不是所有人都关心这个")
    assert not HC.is_correction("她不是脱离人群，是2009年陕西文科状元、北大法学毕业")
    assert not HC.is_correction("别把健康焦虑当流量密码，造谣不行")
    assert not HC.is_correction("所以她是文科状元不是理科状元")
    assert HC.is_correction("刚看完了完整的采访，首先澄清一下，这并不是网传北大的“文科状元王欣怡”，只是同名同姓。")
    assert not HC.is_correction("")


def test_facet_divergence_finds_conflicting_values():
    div = HC.facet_divergence(_rows(), keep_mids={"m2"})
    by = {d["facet"]: d for d in div}
    assert "score" in by
    assert {v["value"] for v in by["score"]["values"]} >= {"668", "550"}
    assert "school" in by
    assert {v["value"] for v in by["school"]["values"]} >= {"江西师范大学"}
    assert by["score"]["n_values"] >= 2


def test_analyze_word_returns_lead_for_corrections_and_divergence():
    item = {"query": "36岁文科状元被妈妈催婚", "word": "36岁文科状元被妈妈催婚",
            "best_rank": 1, "snapshots": 3, "hot_first_ts": 100,
            "hot_last_ts": 200, "boards": ["热搜"]}
    doc = HC.analyze_word(item, ["36岁文科状元无房无车靠贷款"], _rows(),
                          min_posts=2, min_uids=2)
    assert doc["status"] == "lead"
    assert doc["lead"] is True
    assert "correction_posts" in doc["lead_reasons"]
    assert "multi_facet_divergence" in doc["lead_reasons"]
    assert doc["n_posts"] == 3 and doc["n_uids"] == 3
    assert doc["n_corrections"] >= 1
    report = HC.render_lead(doc)
    assert "热词说法线索" in report
    assert "事实字段对照" in report
    assert "纠正 / 异议原帖" in report
    assert "待核清单" in report
    assert "江西师范大学" in report
    assert "https://" not in report or "weibo.com" in report


def test_analyze_word_drops_without_posts_and_keeps_reason():
    item = {"query": "一个没人发的热词", "word": "一个没人发的热词"}
    doc = HC.analyze_word(item, [], [], min_posts=3, min_uids=2)
    assert doc["status"] == "dropped"
    assert doc["drop_reason"] == "no_posts"
    assert doc["lead"] is False
    cov = HC.render_coverage("20261221", [doc], {
        "hot_total": 1, "selected": 1, "leads": 0, "dropped": 1,
        "drop_reasons": {"no_posts": 1}})
    assert "no_posts" in cov
    assert "一个没人发的热词" in cov


def test_analyze_word_requires_enough_posts_for_non_correction_lead():
    rows = [{
        "mid": "x1", "uid": "x", "name": "x",
        "text": "2009年陕西文科状元，668分，36岁，西北工业大学附属中学毕业",
        "pub_ts": 1.0, "likes": 0,
    }, {
        "mid": "x2", "uid": "y", "name": "y",
        "text": "2009年陕西文科状元，668分，36岁，西北工业大学附属中学毕业",
        "pub_ts": 2.0, "likes": 0,
    }]
    doc = HC.analyze_word({"query": "x", "word": "x"}, [], rows,
                          min_posts=3, min_uids=2)
    assert doc["status"] == "dropped"
    assert doc["drop_reason"] == "few_posts"


def test_identity_conflict_ignores_unrelated_year_province_pairs():
    rows = [{
        "mid": "y1", "uid": "u1", "name": "甲",
        "text": "2027年1月2日斯诺克大师挑战赛将在四川省体育馆开杆，六人出战",
        "pub_ts": 1.0, "likes": 0,
    }, {
        "mid": "y2", "uid": "u2", "name": "乙",
        "text": "2027年养老金调整，第18届中国经济年会在北京举办",
        "pub_ts": 2.0, "likes": 0,
    }]
    doc = HC.identity_conflict(rows)
    assert doc["ambiguous"] is False
    assert HC.facet_divergence(rows) == []


def test_assemble_coverage_marks_gaps_and_lead_status():
    hot = [
        {"query": "已进posts", "best_rank": 1, "snapshots": 3, "boards": []},
        {"query": "只在热帖", "best_rank": 2, "snapshots": 2, "boards": []},
        {"query": "已有线索", "best_rank": 3, "snapshots": 2, "boards": []},
        {"query": "没有热帖", "best_rank": 4, "snapshots": 1, "boards": []},
    ]
    cov = HC.assemble_coverage(
        hot,
        {"已进posts": 5, "只在热帖": 4, "已有线索": 2, "没有热帖": 0},
        {"已进posts": 1}, {"已进posts": 2}, {"已有线索"},
        selected={"只在热帖"})
    by = {r["query"]: r for r in cov}
    assert by["已进posts"]["status"] == "covered"
    assert by["只在热帖"]["status"] == "uncovered" and by["只在热帖"]["selected"]
    assert by["已有线索"]["status"] == "claim_lead"
    assert by["没有热帖"]["status"] == "no_hot_posts"


class _LeadCursor:
    def __init__(self, docs, flt):
        if "generated_at" in flt:
            floor = flt["generated_at"]["$gte"]
            docs = [d for d in docs if d.get("generated_at", 0) >= floor]
        self.docs = docs

    def limit(self, n):
        self.docs = self.docs[:n]
        return self

    def __iter__(self):
        return iter(self.docs)


class _LeadColl:
    def __init__(self, docs):
        self.docs = docs
        self.filters = []

    def find(self, flt, projection=None):
        self.filters.append(flt)
        return _LeadCursor(self.docs, flt)

    def aggregate(self, pipeline):
        return iter(())


class _LeadDB:
    def __init__(self, leads):
        self.colls = {
            "hot_posts": _LeadColl([]),
            "posts": _LeadColl([]),
            "verdicts": _LeadColl([]),
            "hot_claim_leads": _LeadColl(leads),
        }

    def __getitem__(self, name):
        return self.colls[name]


def test_coverage_of_db_ignores_stale_stored_leads():
    db = _LeadDB([
        {"query": "旧线索", "lead": True, "generated_at": 1.0},
        {"query": "窗口内", "lead": True, "generated_at": 9000.0},
    ])
    hot = [{"query": "旧线索"}, {"query": "窗口内"}, {"query": "新词"}]
    cov = HC.coverage_of_db(db, hot, set(), set(), since_hours=1, now=10000.0)
    by = {r["query"]: r for r in cov}
    assert by["旧线索"]["status"] == "no_hot_posts"
    assert by["窗口内"]["status"] == "claim_lead"
    assert "generated_at" in db.colls["hot_claim_leads"].filters[0]
