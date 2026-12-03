"""扩散分层「按转发数自适应翻页」的档位与预算。"""

from src.evidence import audience as AU


def test_pages_tiers():
    # 转发少的多翻页没意义（一页 10 条已经取空），转发多的只翻 1 页等于只看最新 10 条
    assert AU.pages_for(0) == 1
    assert AU.pages_for(49) == 1
    assert AU.pages_for(50) == 3
    assert AU.pages_for(499) == 3
    assert AU.pages_for(500) == 5
    assert AU.pages_for(9000) == 6


def test_explicit_pages_wins():
    # 显式 --layer-pages 更大时以它为准（人明确要多翻）
    assert AU.pages_for(10, base=4) == 4
    assert AU.pages_for(900, base=4) == 5


def test_collect_respects_request_budget():
    """总请求数超预算就停：card 车道 0.136 qps，抽干桶会拖死整条出卡链。"""
    calls = []

    class _S:
        def get_json(self, url, **kw):
            calls.append(url)
            return {"ok": 1, "data": []}

    class _C:
        s = _S()

    posts = [{"mid": str(1000 + i), "uid": str(i), "reposts": 9000,
              "when": "Sun Nov 24 12:00:00 +0800 2026"} for i in range(40)]
    AU.MAX_REQS = 20
    try:
        AU.collect(_C(), posts, pages=1, top=40, adaptive=True)
    finally:
        pass
    assert len(calls) <= 20, "请求数超了预算：%d" % len(calls)
