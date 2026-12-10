"""解释框架表（src/framework.py）与份额（src/evidence/frameworks.py）契约测试。

这组测试守的是 200 条人工验收集里最容易回退的三条边界：
1. 通稿式转述不能算框架（`none` = 「作者没把因果接上」）；
2. 交换隐喻（吃干抹净 / 两头吃）必须判 deal，不能因为没出现否定词就漏；
3. 话题标签里的词不算作者写的框架（`#…亚裔…#` 曾把 8 条误判成 identity）。
"""

from src import framework as FW
from src.evidence import frameworks as FWS


def test_predict_deal():
    p = FW.predict("她拿的都是中国市场的代言费，这不就是雇佣兵吗")
    assert p["label"] in ("deal", "commerce"), p


def test_predict_double_std():
    p = FW.predict("她对 BLM 那么积极，轮到华人就沉默，这就是双标")
    assert p["label"] == "double_std", p


def test_predict_none_for_plain_fact():
    """纯事实/纯情绪不含框架 —— 这一格量的是「用什么解释」，不是「有没有情绪」。"""
    assert FW.predict("今天下午她发了一条微博")["label"] == "none"
    assert FW.predict("气死我了")["label"] == "none"


def test_news_repost_is_none():
    """纯转述的通报：有数、有事、没有作者判断 → none。"""
    assert FW.predict("更新谷爱凌给梁杰才捐款111111美元，直接空降第二")["label"] == "none"


def test_exchange_metaphor_is_deal():
    """「两头吃 / 吃干抹净」本身就把关系说成交易，不需要再带否定词。"""
    assert FW.predict("这有啥奇怪的，本来就是两头吃")["label"] == "deal"
    assert FW.predict("果然是美国人吃干抹净就一脚踢开的性格")["label"] == "deal"


def test_hashtag_words_do_not_count():
    """话题标签里的「亚裔」是平台给的议题名，不是作者写的框架。"""
    t = "#谷爱凌为亚裔群体发声# 还好吧，反正她也没说啥"
    assert "identity" not in (FW.predict(t)["hits"].get("feat") or [])


def test_liberty_requires_no_obligation_phrase():
    """「没有…的义务」中间隔着词也要认（曾因写成 `没(有)?义务` 漏掉）。"""
    assert FW.predict("没有为果南发声的义务哈，闹钟骂人倒是挺快")["label"] == "liberty"


def test_share_ignores_unlabeled():
    rows = [{"label": "deal"}, {"label": "deal"}, {"label": ""}, {"label": "none"}]
    s = FW.share(rows)
    assert s["n"] == 3, s          # 空标签不进分母（R7：缺失≠0）
    assert s["share"]["deal"] == 0.667, s   # share() 保留三位小数


def test_share_sums_to_one():
    """份额是比例必须归一；`none` 也进分母（否则份额会被系统性放大）。"""
    posts = [{"text": "这有啥奇怪的呢本来就是两头吃"}] * 6 + \
            [{"text": "算了不看了真是离谱到极点"}] * 6
    fr = FWS.analyze(posts)
    assert fr["n"] == 12
    assert abs(sum(fr["share"].values()) - 1.0) < 0.01


def test_section_refuses_small_sample():
    """样本不足时不许给份额——空着读者会以为「没有框架」。"""
    md = FWS.section({"n": 3, "share": {}, "top": []})
    assert "样本不足" in md


def test_section_keeps_rule_caveat():
    """卡面必须写清「规则判定 · 未经人工核验」（R8：结论要指得回原始数据）。"""
    posts = [{"text": "吃干抹净就该被骂"}] * 12
    md = FWS.section(FWS.analyze(posts))
    assert "未经人工核验" in md and "71%" in md
