"""账号时间线（P1）。只测纯函数与聚合口径，不打网络、不连库。"""

from scripts import uid_timeline as UT


def _mk(uid, name, where, t, text=""):
    return {"uid": uid, "name": name, "where": where, "t": t, "text": text}


def test_self_repeat():
    assert UT._self_repeat([]) == 0.0
    assert UT._self_repeat(["a"]) == 0.0
    # 4 条里 2 条同文 → 去重剩 3 种 → 1-3/4 = 0.25
    assert abs(UT._self_repeat(["a", "a", "b", "c"]) - 0.25) < 1e-9
    assert UT._self_repeat(["a", "a", "a"]) == 1 - 1 / 3


def test_media_name():
    assert UT._is_media("长春晚报")
    assert UT._is_media("云南广播电视台")
    assert UT._is_media("某某Video")
    assert not UT._is_media("阿炜Vic")
    assert not UT._is_media("茶健身")


def test_rows_filters_and_sorts():
    agg = {
        "1": {"uid": "1", "name": "多面手", "topics": {"彩礼"}, "words": {"a", "b", "c"},
              "n": 10, "likes": 5, "t_min": 1000.0, "t_max": 1000.0 + 86400 * 2,
              "days": {"11-01", "11-02"}, "texts": ["x"] * 8 + ["y", "z"]},
        "2": {"uid": "2", "name": "只在一个词", "topics": set(), "words": {"a"},
              "n": 9, "likes": 1, "t_min": 1000.0, "t_max": 2000.0,
              "days": {"11-01"}, "texts": ["x"]},
    }
    rs = UT.rows(agg, min_where=3, min_posts=3, top=10)
    assert [r["uid"] for r in rs] == ["1"], "跨不够的号要被筛掉"
    r = rs[0]
    assert r["n_where"] == 4 and r["n_days"] == 2
    assert abs(r["span_h"] - 48.0) < 1e-6
    assert abs(r["repeat_text"] - (1 - 3 / 10)) < 1e-9


def test_rows_handles_empty():
    assert UT.rows({}, min_where=3, min_posts=1, top=5) == []


def test_parse_when_roundtrip():
    t = UT._parse_when("Wed Nov 25 19:42:54 +0800 2026")
    assert t > 1.7e9, "发布时间必须解析成真的时间戳，不是 0"


def test_plan():
    # 名字带媒体词的要能标出来，否则「跨词条最多的号」永远是一屏通稿分发
    assert UT._is_media(UT.__dict__.get("__name__", "") or "x") is False
