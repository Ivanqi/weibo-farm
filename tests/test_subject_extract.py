"""标签主体剥离（src/subject_extract.py）。"""

from __future__ import annotations

from src import subject_extract as SE


def test_long_tag_keeps_head():
    assert SE.subject_of("拼豆熨斗不到10秒升温") == "拼豆"
    assert SE.subject_of("女主内核 我的人生我做主") == "女主内核"
    assert SE.subject_of("长期猛补维生素可能中毒") == "长期猛补维生素"
    # 同一主体的两种说法要能合并成同一个候选
    assert SE.subject_of("拼豆玩具") == "拼豆"
    assert SE.subject_of("拼豆熨斗不到10秒升温") == "拼豆"


def test_punctuation_and_brackets():
    # 【…】是栏目前缀，剥掉；「中毒」是事件标记，在那里切（宁可切短，后面靠人判）
    assert SE.subject_of("【现场】宠物中毒案当事人已与物业和解") == "宠物"
    assert SE.subject_of("宠物中毒案当事人已与物业和解") == "宠物"
    assert SE.subject_of("#拼豆#") == "拼豆"


def test_generic_words_rejected():
    for w in ("官方通报", "网友热议", "最新进展", "重要提醒", "上热搜了"):
        assert SE.subject_of(w) == "", w


def test_length_bounds():
    assert SE.subject_of("AI") == "AI"          # 英文两字可当主体
    assert SE.subject_of("一") == ""
    assert SE.subject_of("这是一个特别特别长的名字超过八个字") == ""


def test_subjects_of_dedup_and_order():
    text = "#拼豆熨斗不到10秒升温# 还有 #拼豆玩具# 和 #宠物中毒案# 以及 #拼豆#"
    assert SE.subjects_of(text) == ["拼豆", "宠物"]


def test_no_tag_returns_empty():
    assert SE.subjects_of("就是一段没标签的正文") == []
    assert SE.subjects_of("") == []


def test_event_suffix_cuts_to_brand_entity():
    assert SE.subject_of("SpaceX星舰第16次试飞") == "SpaceX星舰"
    assert SE.subject_of("SpaceX星舰发射前紧急叫停") == "SpaceX星舰"
    got = SE.subjects_of("#SpaceX星舰第16次试飞# #星舰第16次试飞紧急叫停#")
    assert got[0] == "SpaceX星舰"
    assert "星舰" in got
