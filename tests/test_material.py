"""二创素材排序的测试。

这个模块的用处全在「别把资料汇总当成可吐槽」上：第一版把一条《花木兰》播出记录
（14 图 + 一堆年份数字）排到第 2 名，它 roast 0.78 却没有一句判断 —— 推广/汇总型
文本天然满是锚点。所以下面每条都是踩过的那种。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import material as M                                  # noqa: E402


def test_stance_gate_kills_archive_posts():
    """资料汇总（有数字、有机构、无态度）不该排到前面。"""
    archive = ("刘亦菲迪士尼大女主电影《花木兰》萨尔瓦多播出和新闻报道记录，"
               "2020年9月4日上线流媒体，票房 7000 万美元")
    stance = "这案子离谱的地方在于，男方都被判了，女方还去找家属谈彩礼"
    a, _ = M.roast(archive)
    b, _ = M.roast(stance)
    assert a < 0.2, ("汇总贴不该有可吐槽分", a)
    assert b > 0.5, ("有判断的帖该拿高分", b)


def test_promo_post_is_penalised():
    """推广贴：满是「官宣/同款/预售」，接话就成免费广告。"""
    promo = "官宣！XX品牌新品发布会，今晚8点直播间同款预售，点击链接领优惠"
    s, tags = M.roast(promo)
    assert s < 0.35, (s, tags)
    assert "推广/汇总" in tags or "无态度" in tags, tags


def test_group_attribution_is_the_strongest_signal():
    """群体归因（「男的都…」）是二创最常打的点，要明显高于只提到群体。"""
    strong, _ = M.roast("男的都是这样，就该让他们也试试")
    weak, _ = M.roast("今天见到一个男的，挺客气的")
    assert strong > weak, (strong, weak)


def test_material_penalises_truncated_text():
    """原文被截断要扣分 —— 拿半句话去吐槽是二创最容易翻车的地方。"""
    full = {"text": "这是一段足够长的正文，用来测试素材完整度的打分口径",
            "pic_num": 3}
    trunc = dict(full, text_truncated=True)
    a, _ = M.material(full)
    b, tb = M.material(trunc)
    assert a > b, (a, b)
    assert "原文被截断" in tb, tb


def test_rank_puts_actionable_post_first():
    """排序：有对象、有态度、有图的那条要在纯情绪帖前面。"""
    posts = [
        {"mid": "a", "text": "哈哈哈哈哈是坏狗", "likes": 300, "comments": 10},
        {"mid": "b", "likes": 300, "comments": 80, "pic_num": 2,
         "text": "学校安排全天体测赶上生理期，我觉得这安排就不合理，凭什么不能改期？"},
    ]
    rows = M.rank(posts, top=2)
    assert rows[0]["mid"] == "b", rows
    assert rows[0]["roast"] > rows[1]["roast"], rows


def test_ad_like_veto() -> None:
    """券文案一票否决：不是分低，是被剔出池子（2026-11-30）。"""
    from src import material as M
    promo = "早起来薅‼️【每天超级补贴🚗精选】不用凑单，拍下秒成立！速抢限量补贴❗——点赞抽一个宝打钱💰网页链接"
    real = "我认识一个大姨，47了，跳广场舞认识一个霸总，可疼她，彩礼给了99万，现在天天晒狗晒花园洋房。要等，一定能等到。"
    assert M.ad_like(promo)[0] >= 2, "券文案应判广告"
    assert M.ad_like(real)[0] < 2, "整活帖不该被判广告"
    assert M.score({"text": promo, "likes": 300})["total"] == 0.0
    assert M.score({"text": real, "likes": 300})["total"] > 0.0
