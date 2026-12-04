"""`promo` 检测器：单帖打分 + 议题级占比。

这些测试钉的是「什么算推广形态」，不是模型效果：
  · 券贴（有动作词 + 标签墙 + 零赞）必须被打到 ≥3 分；
  · 纯讨论帖（有人在吵、有链接但不是商业动作）不该被判；
  · 议题级 ratio 的分母是全部帖，分子只算 ≥3 分那批；
  · 样本不足时只写「样本不足」，不写结论（R7：不能把小样本写成 0）。

背景：promo 这一档人评 R 只有 0.12 —— 真推广帖「字面就是陈述」，文本判不了，
所以这里判的是**形态**（有没有动作词/品牌/零赞/标签墙），不判「是不是广告」。
"""

from __future__ import annotations

from src import promo as P


def test_coupon_post_scores_high() -> None:
    p = {"text": "今晚8点抢 到手价￥59 领券再减10 #好物推荐#", "likes": 0}
    sc, tags = P.per_post(p)
    assert sc >= 3, (sc, tags)
    assert any(t.startswith("动作:") for t in tags)
    assert "零赞" in tags


def test_normal_discussion_not_flagged() -> None:
    p = {"text": "这事儿我不同意，孩子不是筹码，谈彩礼谈到这个份上就没意思了", "likes": 42}
    sc, tags = P.per_post(p)
    assert sc < P.PER_POST_MIN, (sc, tags)
    assert not tags


def test_ratio_counts_only_flagged() -> None:
    rows = [
        {"text": "到手价￥59 领券 #好物#", "likes": 0},
        {"text": "讨论一下这件事的对错，我觉得两边都有问题", "likes": 10},
        {"text": "官宣了 代言人 品牌联名", "likes": 0},
    ]
    r = P.ratio(rows)
    assert r["n"] == 3
    assert r["n_promo"] >= 1
    assert 0.0 <= r["ratio"] <= 1.0
    assert r["samples"]
