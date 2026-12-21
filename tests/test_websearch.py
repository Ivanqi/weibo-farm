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


def test_run_search_dedupes_and_records_query():
    class _Resp:
        status_code = 200
        text = ('<li class="b_algo"><h2><a href="https://example.com/1">标题</a></h2>'
                '<p>摘要</p></li>')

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
