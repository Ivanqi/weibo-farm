"""外部检索适配的纯逻辑测试（不访问网络）。"""
from __future__ import annotations

from src import websearch as W


def test_suggest_queries_has_predicate_alias_and_judicial_site():
    plan = W.suggest_queries("某公司", "某公司被判刑 100 万元", ["判刑"], max_queries=10)
    qs = [p["query"] for p in plan]
    assert any("某公司 判刑" in q for q in qs), qs
    assert any("court.gov.cn" in q for q in qs), qs
    assert all("why" in p and p["query"] for p in plan)
    assert len(qs) == len(set(qs))


def test_parse_bing_extracts_results_and_authority():
    html = (
        '<li class="b_algo"><h2><a href="https://www.gov.cn/a">官方通报</a></h2>'
        '<p>这是摘要 &amp; 说明</p></li>'
        '<li class="b_algo"><h2><a href="https://example.com/b">普通页面</a></h2>'
        '<p>另一个结果</p></li>'
    )
    rows = W._parse_bing(html)
    assert [r["url"] for r in rows] == ["https://www.gov.cn/a", "https://example.com/b"]
    assert rows[0]["authority"] == "official"
    assert "摘要 & 说明" in rows[0]["snippet"]


def test_queries_use_short_core_english_aliases_and_event_number():
    claim = "SpaceX星舰第16次试飞前紧急叫停，因故障和泄漏取消发射。"
    plan = W.suggest_queries(
        "SpaceX星舰发射前紧急叫停", claim, ["取消", "故障", "泄漏"], max_queries=4)
    qs = [p["query"] for p in plan]
    assert any(q.startswith("SpaceX星舰 取消") for q in qs), qs
    assert any(all(x in q for x in ("SpaceX", "Starship", "Flight 16", "leak",
                                    "scrub")) for q in qs), qs
    assert all("SpaceX星舰发射前紧急叫停" not in q for q in qs), qs


def test_relevance_requires_entity_and_event_terms():
    claim = "SpaceX星舰第16次试飞前紧急叫停，因故障和泄漏取消发射。"
    terms = W.relevance_terms(
        "SpaceX星舰发射前紧急叫停", claim, ["取消", "故障", "泄漏"])
    assert "SpaceX" in terms["entities"] or "Starship" in terms["entities"]
    assert "leak" in terms["events"] and "flight 16" in terms["events"]
    good, _ = W._is_relevant({
        "title": "SpaceX Starship Flight 16 launch scrubbed over fuel leak",
        "snippet": "", "url": "https://space.com/a"}, terms)
    bad, _ = W._is_relevant({
        "title": "SpaceX Stock Information - Investor Relations",
        "snippet": "SpaceX investor information",
        "url": "https://ir.spacex.com/investors/default.aspx"}, terms)
    baike, _ = W._is_relevant({
        "title": "SpaceX - 百度百科",
        "snippet": "太空探索技术公司（SpaceX）是美国一家公司", "url": "https://baike.baidu.com/a"},
        terms)
    assert good is True
    assert bad is False
    assert baike is False


def test_run_search_filters_irrelevant_results_and_records_counts():
    class _Resp:
        status_code = 200
        text = (
            '<li class="b_algo"><h2><a href="https://space.com/a">'
            'SpaceX Starship Flight 16 scrubbed over fuel leak</a></h2>'
            '<p>SpaceX called off Flight 16 after a leak</p></li>'
            '<li class="b_algo"><h2><a href="https://example.com/ir">'
            'SpaceX Investor Relations</a></h2>'
            '<p>SpaceX stock information</p></li>'
        )

    class _Session:
        def get(self, *a, **k):
            return _Resp()

    out = W.run_search(
        "SpaceX星舰发射前紧急叫停",
        "SpaceX星舰第16次试飞前紧急叫停，因故障和泄漏取消发射。",
        ["取消", "故障", "泄漏"], max_queries=2, max_results=5,
        session=_Session(), pace=0, log=lambda *a, **k: None)
    assert out["status"] == "ok"
    assert len(out["hits"]) == 1
    assert out["hits"][0]["engine"] == "bing"
    assert out["hits"][0]["relevance"] >= 1
    assert "leak" in out["hits"][0]["matched_terms"]
    assert out["raw_count"] == 4
    assert out["dropped"] == 2
    assert out["deduped"] == 1
    assert len(out["queries"]) == 2
    assert out["queries"][0]["kept"] == 1
    assert out["queries"][0]["dropped"] == 1


def test_run_search_dedupes_and_records_query():
    class _Resp:
        status_code = 200
        text = ('<li class="b_algo"><h2><a href="https://example.com/1">某公司被查</a></h2>'
                '<p>某公司被查 摘要</p></li>')

    class _Session:
        def __init__(self):
            self.n = 0

        def get(self, *a, **k):
            self.n += 1
            return _Resp()

    out = W.run_search("某公司", "某公司被查", ["被查"], max_queries=2,
                       max_results=5, session=_Session(), pace=0,
                       log=lambda *a, **k: None)
    assert out["status"] == "ok"
    assert len(out["hits"]) == 1
    assert out["hits"][0]["engine"] == "bing"
    assert len(out["queries"]) == 2


def test_translate_titles_uses_non_llm_fallback():
    old_m, old_g = W._translate_mymemory, W._translate_google
    seen = []

    def fake_m(title, **kw):
        return "" if "fallback" in title else "星舰因泄漏取消发射"

    def fake_g(title, **kw):
        seen.append(title)
        return "兜底中文标题"

    W._translate_mymemory, W._translate_google = fake_m, fake_g
    try:
        out = W.translate_titles(
            ["Starship launch scrubbed due to leak", "已有中文", "fallback title"])
    finally:
        W._translate_mymemory, W._translate_google = old_m, old_g
    assert out["Starship launch scrubbed due to leak"] == "星舰因泄漏取消发射"
    assert out["fallback title"] == "兜底中文标题"
    assert "已有中文" not in out
    assert seen == ["fallback title"]


def test_run_search_translates_titles_when_requested():
    class _Resp:
        status_code = 200
        text = (
            '<li class="b_algo"><h2><a href="https://space.com/a">'
            'SpaceX Starship Flight 16 scrubbed due to leak</a></h2>'
            '<p>SpaceX called off Flight 16 after a leak</p></li>'
        )

    class _Session:
        def get(self, *a, **k):
            return _Resp()

    old = W.translate_titles
    W.translate_titles = lambda titles, **kw: {
        t: "SpaceX星舰第16次因泄漏取消发射" for t in titles
        if W._is_english_title(t)}
    try:
        out = W.run_search(
            "SpaceX星舰发射前紧急叫停",
            "SpaceX星舰第16次试飞前紧急叫停，因故障和泄漏取消发射。",
            ["取消", "故障", "泄漏"], max_queries=1, max_results=5,
            session=_Session(), pace=0, log=lambda *a, **k: None,
            translate=True)
    finally:
        W.translate_titles = old
    assert out["status"] == "ok"
    assert out["translate_status"] == "ok"
    assert out["hits"][0]["title_zh"] == "SpaceX星舰第16次因泄漏取消发射"


def test_run_search_failure_is_not_zero_results():
    class _Bad:
        def get(self, *a, **k):
            return type("R", (), {"status_code": 500, "text": ""})()

    out = W.run_search("某公司", "某公司被查", ["被查"], max_queries=1,
                       max_results=3, session=_Bad(), pace=0,
                       log=lambda *a, **k: None)
    assert out["status"] == "failed"
    assert out["error"]
    assert out["hits"] == []
