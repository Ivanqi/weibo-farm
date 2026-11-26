"""跨词条同文号判据（P1）：只测纯函数，不连库、不打网络。"""

from scripts import spam_uids as SU


def _row(uid="1", name="某人", n=60, words=None, topics=None, repeat=0.9,
         likes=60, media=False):
    return {"uid": uid, "name": name, "n": n,
            "words": sorted(words if words is not None else ["w%d" % i for i in range(10)]),
            "topics": sorted(topics or []), "n_days": 4, "likes": likes,
            "span_h": 72.0, "t_min": 1.0, "t_max": 72.0, "media": media,
            "repeat_text": repeat, "n_where": 10}


def test_high_signal_scores_high():
    s = SU.score(_row())
    assert s["total"] >= SU.ALARM, s
    assert SU.verdict_of(s["total"]) == "跨词条同文号"


def test_media_is_discounted():
    a = SU.score(_row())["total"]
    b = SU.score(_row(media=True))["total"]
    assert b < a, "媒体名要打折，否则县级融媒永远是第一屏"
    assert abs(b - a * SU.MEDIA_FACTOR) < 0.002, "四舍五入到 3 位，容差取 0.002"


def test_low_variety_scores_low():
    # 只在一个词条里发、自重复低、互动正常 → 不该被点出来
    s = SU.score(_row(words=["w1"], repeat=0.1, likes=2000, n=25))
    assert s["total"] < SU.HIT, s
    assert SU.verdict_of(s["total"]) == "无"


def test_zero_likes_component():
    hi = SU.score(_row(likes=0))["total"]
    lo = SU.score(_row(likes=600))["total"]
    assert hi > lo, "帖均赞越低越像空转"


def test_dup_pairs_finds_shared_text():
    rows = [{"uid": "1", "name": "甲", "texts": ["这是同一段通稿文字内容重复发布的原文", "别的话"]},
            {"uid": "2", "name": "乙", "texts": ["这是同一段通稿文字内容重复发布的原文"]},
            {"uid": "3", "name": "丙", "texts": ["短"]}]
    pairs = SU.dup_pairs(rows, top=3)
    assert pairs and pairs[0][0] == 2
    assert pairs[0][1].startswith("这是同一段")


def test_verdict_thresholds():
    assert SU.verdict_of(0.0) == "无"
    assert SU.verdict_of(SU.HIT) == "疑似跨词条同文"
    assert SU.verdict_of(SU.ALARM) == "跨词条同文号"
