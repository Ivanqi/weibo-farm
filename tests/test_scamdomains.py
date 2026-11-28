"""三个水军活跃领域的分域与读数（`src/scamdomains.py`）。

守住的是三条纪律，不是数字：
1. 命中不足 2 个动作词就不归类（否则「牧民偶遇雪豹」会被判成电商带货）；
2. 反证词是「真实参与者会写、模板不会写」的那一类（退货/难看/逼氪），
   它进卡片是为了给读者一条自己推翻的路；
3. 价格数字比例只是形态描述，不参与任何 hit 判定。
"""

from src import scamdomains as SD


def test_domain_needs_two_markers():
    assert SD.domain_of("领券拍下立减，到手价很低") == "电商带货"
    # 只中一个泛词不许归类（历史事故：通稿里的「口碑」把影视新闻判成控评）
    assert SD.domain_of("这条新闻口碑不错") == ""
    assert SD.domain_of("今天天气不错") == ""


def test_three_domains_recognized():
    assert SD.domain_of("豆瓣评分散了，短评区全是刷分") == "影视控评"
    assert SD.domain_of("开服首充双倍，预约礼包领一下") == "游戏营销"


def test_counter_share_separates_template_from_real():
    rows = [
        {"text": "领券拍下立减 好价 冲"},
        {"text": "领券拍下立减 好价 冲"},
        {"text": "这东西退货还被客服拖着，别买"},
    ]
    sig = SD.signals(rows, "电商带货")
    assert sig["marker_share"] == round(2 / 3, 3)
    assert sig["counter_share"] == round(1 / 3, 3)


def test_playbook_exists_for_every_domain():
    for d in ("电商带货", "影视控评", "游戏营销"):
        assert SD.playbook(d) and len(SD.playbook(d)) == 3
    assert SD.playbook("别的领域") == ()
