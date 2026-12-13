"""`src/lexicon.py` 的判据：认品牌/场地实体、判「族内像两件事」。"""

from collections import Counter, defaultdict

from src import lexicon as LX


def _gram(tags):
    return LX.gram_counts(tags)


def test_entities_of_picks_longest_repeated_span():
    gram = _gram(["岚图汽车梦想家", "王一博的新选择岚图汽车"])
    got = LX.entities_of("王一博的新选择岚图汽车", gram)
    assert ("brand", "岚图汽车") in got, got


def test_entities_of_ignores_one_off_span():
    gram = _gram(["某某汽车"])
    assert LX.entities_of("某某汽车", gram) == [], "只出现一次的片段不是实体"


def test_entities_of_skips_generic_suffix_word():
    gram = _gram(["新品发布会", "小米18发布会"])
    got = LX.entities_of("小米18发布会", gram)
    assert got == [], "「发布会」是事件类型，不是场地"


def test_facets_needs_two_blocks():
    # 只有一个实体（烟台科技学院 5/12）→ 不算两块：那一小块仍是同一件事
    per = defaultdict(Counter)
    gram = _gram(["烟台科技学院师生互扇", "烟台科技学院回应", "互扇巴掌后续"])
    tags = ["烟台科技学院回应", "互扇巴掌后续", "解聘老师"]
    for i in range(12):
        per["w%d" % i] = Counter(tags[i % 3:i % 3 + 1])
    r = LX.facets(["w%d" % i for i in range(12)], per, "互扇", gram)
    assert r["ok"] is False, r


def test_facets_accepts_brand_plus_venue():
    per = defaultdict(Counter)
    tags = ["岚图汽车代言", "12小时耐力赛排位", "12小时耐力赛正赛", "岚图汽车发布会",
            "12小时耐力赛完赛", "岚图汽车梦想家"]
    for i in range(8):
        t = tags[i % len(tags)]
        per["w%d" % i] = Counter([t, "王一博"])
    gram = _gram(tags + ["岚图汽车梦想家"])
    r = LX.facets(["w%d" % i for i in range(8)], per, "王一博", gram)
    assert r["ok"] is True, r
    kinds = {f["kind"] for f in r["facets"]}
    assert kinds == {"brand", "venue"}, r


def test_line_silent_when_not_two_blocks():
    per = defaultdict(Counter)
    gram = _gram(["某场演唱会"])
    for i in range(6):
        per["w%d" % i] = Counter(["某场演唱会"])
    assert LX.line(("k", 1, 6, []), ["w%d" % i for i in range(6)], per, "k", gram) == ""


def test_facets_accepts_plain_list_tags():
    """`per` 的两种形态都要收：list 与 Counter。

    2026-12-13：真建卡时 `per` 给的是 Counter，而 `facets` 只按 list 写，
    行 dict 被当键 → 抛异常被 `safe.skip` 吞掉，卡上那行长期不出现。
    """
    tags = ["岚图汽车代言", "12小时耐力赛排位", "12小时耐力赛完赛", "岚图汽车发布会"]
    gram = _gram(tags)
    ws = ["w%d" % i for i in range(8)]
    per_list = {w: [tags[i % len(tags)]] for i, w in enumerate(ws)}
    per_cnt = {w: Counter([tags[i % len(tags)]]) for i, w in enumerate(ws)}
    a = LX.facets(ws, per_list, "王一博", gram)
    b = LX.facets(ws, per_cnt, "王一博", gram)
    assert a["ok"] == b["ok"] is True, (a, b)
    assert a["cover"] == b["cover"], (a, b)


def test_facets_denominator_excludes_untagged_members():
    """没标签的词条不进覆盖率分母（拿「没拍到」当「不是」= R7）。"""
    tags = ["岚图汽车代言", "岚图汽车发布会", "12小时耐力赛排位", "12小时耐力赛完赛"]
    gram = _gram(tags)
    ws = ["w%d" % i for i in range(10)]
    per = {}
    for i in range(4):
        per["w%d" % i] = Counter(["岚图汽车代言"])
    for i in range(4, 8):
        per["w%d" % i] = Counter(["12小时耐力赛排位"])
    r = LX.facets(ws, per, "王一博", gram)
    assert r["base"] == 8, r          # w8/w9 没有标签，不进分母
    assert r["ok"] is True, r
    assert abs(r["cover"] - 1.0) < 1e-9, r
