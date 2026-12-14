"""事件族「帖级共现」口径的回归测试（不连数据库：直接喂索引）。

这几条用例都来自 2026-12-13 的真实事故：四个霍家婚礼词条全部「族未建立」，
因为族键用的是「主实体」（一条属性字符串），而动宾式标题的 entity_norm 返回原文。
新口径用「一条帖同时带多个 hashtag」当证据（文献耦合），这里钉住四件事：
同事件能连上、平台活动标签不能连、蹭热搜的双标签帖不能连、没标签时退回实体。
"""
from src import eventfamily as EF


def _rows(words):
    return [{"word": w, "n": 5, "first": 1.0, "last": 2.0} for w in words]


def _index(tagmap):
    """tagmap: {word: {tag: count}} → (per, df, n)"""
    from collections import Counter, defaultdict

    per = {w: Counter(c) for w, c in tagmap.items()}
    df = defaultdict(set)
    for w, c in per.items():
        for t in c:
            df[t].add(w)
    return per, df, {w: 5 for w in tagmap}


def _fams(tagmap):
    words = list(tagmap)
    per, df, n = _index(tagmap)
    fams, _why = EF._families_from_index(_rows(words), per, df, n)
    return {k: sorted(r["word"] for r in v) for k, v in fams.items()}


def test_same_event_words_link_by_co_tag():
    """同事件：词形共享（霍启山/娜然）+ 帖里互相带标签 → 一族。"""
    fams = _fams({
        "霍启山亲吻娜然": {"霍启山娜然婚礼誓词": 7},
        "霍启山娜然婚礼誓词": {"霍启山亲吻娜然": 4},
        "何猷君妈妈现身霍启山娜然婚礼": {"霍启山亲吻娜然": 3},
    })
    assert len(fams) == 1, fams
    fam = list(fams.values())[0]
    assert len(fam) == 3, fam


def test_platform_tag_does_not_link():
    """平台活动标签出现在几百个词条里 → 不许当证据（实测「微博视频号续航计划」df=455）。

    这里直接断言**边**（而不是族）：族还有「退回主实体」的保底路径会接管，
    测族会把两件事混在一起。构造：同一个平台标签挂到 200 个无关词条上，
    再看两条只共享这个标签的词条之间有没有边。
    """
    tagmap = {}
    for i in range(200):
        tagmap["甲乙丙丁%03d" % i] = {"微博视频号续航计划": 3}
    tagmap["小米18首销销量远超上代"] = {"微博视频号续航计划": 3}
    tagmap["小米18首发评测"] = {"微博视频号续航计划": 2}
    per, df, n = _index(tagmap)
    edges = EF._tag_edges(per, df, set(tagmap))
    assert df["微博视频号续航计划"] and len(df["微博视频号续航计划"]) > EF.PLATFORM_TAG_DF
    assert "小米18首发评测" not in (edges.get("小米18首销销量远超上代") or {}), edges


def test_tag_spam_without_name_overlap_rejected():
    """蹭热搜：两条词条互相带对方标签（杨颖↔婚礼实测 8/5 次），共用标签全是空话 → 不许连。"""
    fams = _fams({
        "霍启山娜然接吻霍启刚郭晶晶表情": {"杨颖一块手表500万": 8, "练就有效": 7, "风格大赏": 3},
        "杨颖一块手表500万": {"霍启山娜然接吻霍启刚郭晶晶表情": 5, "练就有效": 6, "风格大赏": 4},
    })
    assert fams == {}, fams


def test_shared_participant_tags_link_without_name_overlap():
    """何超琼那条与婚礼其他词条一个双字都不共享，但共用标签里有两个提到了娜然/霍启山 → 连。"""
    fams = _fams({
        "霍启山娜然接吻霍启刚郭晶晶表情": {
            "郭晶晶接受娜然敬茶": 8, "霍启山娜然听到霍启刚催生的反应": 6},
        "何超琼陪着霍家站在酒店门口迎接宾客": {
            "郭晶晶接受娜然敬茶": 6, "霍启山娜然听到霍启刚催生的反应": 4},
    })
    assert len(fams) == 1, fams


def test_no_tag_evidence_falls_back_to_entity():
    """没有任何共现证据时退回「主实体」保底（梁杰财 7 条本来就该是一族）。"""
    fams = _fams({
        "梁杰财案13岁嫌疑人首次发声": {},
        "梁杰财案捐款超7500万元": {},
        "梁杰财儿子赴美前仍不知父亲死讯": {},
    })
    fam = [v for v in fams.values() if len(v) == 3]
    assert fam, fams


def test_link_rule_thresholds():
    """_link_ok 的两条通路各自独立成立（词形共享 / 相关标签数）。"""
    assert EF._link_ok([3, ["x"], 2, 0])          # 词形共享 2 + 共现 3
    assert EF._link_ok([4, ["a", "b"], 0, 2])     # 无词形共享，但 2 个相关标签
    assert not EF._link_ok([1, ["x"], 2, 0])      # 共现只有 1 次
    assert not EF._link_ok([9, ["a"], 0, 1])      # 无词形、相关标签只有 1 个


def test_generic_word_bridge_does_not_link():
    """2026-12-15 事故：泛词词条「发布会」靠共享片段「发布/布会」把
    vivo S70 族与甘肃会宁 5.8 级地震族焊成一个 60 条巨族（索引里
    「事件族【vivo S70】」下挂着「会宁5.8级地震61遇难121伤」）。
    泛词不是名字 → 这条边不许成立；两端的同事件边（vivo↔vivo发布会）仍成立。"""
    tagmap = {
        "发布会": {"vivo发布会": 5},
        "vivo发布会": {"发布会": 5, "vivo S70": 5},
        "vivo S70": {"vivo发布会": 5},
        "甘肃发布会为地震遇难者默哀": {"会宁5.8级地震发布会": 5},
        "会宁5.8级地震61遇难121伤": {"会宁5.8级地震发布会": 5},
    }
    per, df, n = _index(tagmap)
    edges = EF._tag_edges(per, df, set(tagmap))
    for b in ("vivo发布会", "甘肃发布会为地震遇难者默哀"):
        v = (edges.get("发布会") or {}).get(b)
        assert not (v and EF._link_ok(v)), (b, v)
    v = (edges.get("vivo S70") or {}).get("vivo发布会")
    assert v and EF._link_ok(v), v


def test_digit_bigram_does_not_link():
    """纯数字片段不是名字：vivo S70 ↔ 花370万… 只共享「70」，共现 5 次 → 不放行。"""
    tagmap = {
        "vivo S70": {"大熊猫展示竹子的专业吃法": 5},
        "花370万买机器人裁掉工人系假新闻": {"大熊猫展示竹子的专业吃法": 5},
    }
    per, df, n = _index(tagmap)
    edges = EF._tag_edges(per, df, set(tagmap))
    v = (edges.get("vivo S70") or {}).get("花370万买机器人裁掉工人系假新闻")
    assert not (v and EF._link_ok(v)), v


def test_event_type_word_does_not_link():
    """事件类型词「地震」不是参与者：山东地震与会宁 5.8 级地震只共享「地震」→ 不放行。"""
    tagmap = {
        "山东地震": {"地震应急响应": 5},
        "会宁5.8级地震61遇难121伤": {"地震应急响应": 5},
    }
    per, df, n = _index(tagmap)
    edges = EF._tag_edges(per, df, set(tagmap))
    v = (edges.get("山东地震") or {}).get("会宁5.8级地震61遇难121伤")
    assert v and not EF._link_ok(v), v
    assert EF._bigram_set_content("发布会") == set()
    assert "地震" not in EF._bigram_set_content("山东地震")
    assert "70" not in EF._bigram_set_content("vivo S70")
