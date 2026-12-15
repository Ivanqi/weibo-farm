"""非热搜故事入口 + 跨月同文指纹 测试。"""
from __future__ import annotations

from datetime import datetime

from src.mongo_store import CST

_LONG = ("日本小女孩偷偷塞给中国游客1000日元，中国游客决定永远不花掉这张钱！\n\n"
         "今年3月，一名中国女游客在日本冲绳乘坐公交车。由于不熟悉当地下车才付费的规则，"
         "她上车时没能付钱，下车时一位小女孩追上她，塞给她一张1000日元纸币。"
         "游客说不能收，小女孩说没关系，还祝她旅途愉快。游客决定把这张纸币留作纪念。\n\n"
         "转自巡夜人david")

_SHORT = "日本小女孩偷偷塞给中国游客1000日元，中国游客决定永远不花掉这张钱！"


def _ts(y, m, d):
    return datetime(y, m, d, tzinfo=CST).timestamp()


def test_parse_mid_forms():
    from scripts import story_scan as SS

    assert SS.parse_mid("https://weibo.com/2125646901/5376288842057928") == "5376288842057928"
    assert SS.parse_mid("https://m.weibo.cn/detail/5375871057920049") == "5375871057920049"
    assert SS.parse_mid("5375871057920049") == "5375871057920049"
    assert SS.parse_mid("这不是链接") == ""


def test_derive_topic_and_status_to_row():
    from scripts import story_scan as SS

    assert SS.derive_topic(_LONG) == "日本小女孩偷偷塞给中国游客1000日元"
    d = {"mid": "1", "text": "<a>日本</a> &amp; 小女孩", "created_at": "x",
         "reposts_count": 3, "comments_count": 4, "attitudes_count": 5,
         "user": {"id": "9", "screen_name": "张超洋会长观点",
                  "verified_type": 0, "followers_count": "37.8万"}}
    r = SS.status_to_row(d, "t")
    assert r["text"] == "日本 & 小女孩", r
    assert r["followers"] == 378000, r
    assert r["verified_type"] == 0, r
    assert "text_raw" in r
    # 缺失的 followers 不写成 0（R7）
    r2 = SS.status_to_row({"mid": "2", "text": "x", "user": {"id": "1"}}, "t")
    assert "followers" not in r2 and "verified_type" not in r2, r2


def test_collect_rows_uses_story_chain_and_fetches_full_text():
    from scripts import story_scan as SS

    outer = {"mid": "outer", "text": "吐槽一句", "user": {"id": "u0", "screen_name": "一领淡鹅黄"},
             "retweeted_status": {"mid": "story", "text": _SHORT,
                                  "user": {"id": "u1", "screen_name": "张超洋会长观点"}}}
    full = {"mid": "story2", "text": "<p>" + _LONG + "</p>",
            "user": {"id": "u2", "screen_name": "一枝独秀SJ"}}
    search_item = {"mid": "story2", "text": _SHORT + " 全文", "isLongText": True}

    class FakeClient:
        def status_show(self, mid):
            return {"outer": outer, "story2": full}.get(mid, {})

        def search(self, kw, page=1, sort="hot"):
            return [search_item] if (sort == "hot" and page == 1) else []

    rows = SS.collect_rows(FakeClient(), "outer", "日本小女孩偷偷塞给中国游客1000日元",
                           ["日本小女孩偷偷塞给中国游客1000日元"],
                           sorts=("hot",), pages=1, sleep=0)
    by = {r["mid"]: r for r in rows}
    assert "story" in by and "outer" in by, by.keys()
    assert "story2" in by, by.keys()
    assert len(by["story2"]["text"]) == len(_LONG), len(by["story2"]["text"])


def _big_rows():
    return [
        {"uid": "7558262123", "name": "张超洋会长观点", "text": _LONG,
         "followers": 378000, "verified_type": 0, "mid": "m1",
         "when_ts": _ts(2026, 3, 15)},
        {"uid": "1651209077", "name": "一枝独秀SJ", "text": _LONG,
         "followers": 1221000, "verified_type": 0, "mid": "m2",
         "when_ts": _ts(2026, 12, 14)},
    ]


def test_cross_month_fingerprint_and_claim_soft():
    from src import cohort as C
    from src import claim_soft as CS
    from src import det_spam as DS

    rows = _big_rows()
    groups = C._dup_text_groups(rows, min_chars=60, full=True)
    assert groups, "两篇长文同稿应成组"
    g = groups[0]
    assert g.get("cross_month") is True, g
    assert g.get("span_h", 0) > 24 * 30, g
    assert g.get("n_months") == 2, g

    # 判据现在只在 claim_soft（claim 卡）；spam 不再判软水军
    sf = CS.soft_groups(rows)
    assert sf["hit"], sf
    assert sf["n_cross_month"] == 1, sf
    assert sf["groups"][0]["cross_month"] is True, sf["groups"]
    v = DS.judge(rows)
    assert "soft" not in v.signals, v.signals
    assert "软水军" not in v.verdict, v.verdict


def test_claim_soft_body_shows_cross_month():
    from src import claim_soft as CS
    from scripts import claim_watch as CW

    res = CS.soft_groups(_big_rows())
    body, scale = CW.soft_body("日本小女孩", _big_rows(), res["groups"][0], day="20261215")
    assert "跨月" in body, body[:400]
    assert "跨月" in scale, scale
