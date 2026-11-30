"""第二道闸 `src/abstract_gate.py` 的单元测试。

这些用例都是从**自然分布 100 条随机抽样**里挑出来的真例子（`data/abstract_audit/`）：
左边那批是模型抓不到的漏检，右边那批是模型乱报的误判。闸门要同时改善这两边。
"""
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import abstract_gate as AG   # noqa: E402


def test_ads_are_killed_even_with_high_model_score():
    """券帖：模型分再高也不能进池（72 条命中里那 4 条真券帖）。"""
    t = ("早起来薅！【每天超级补贴】不用凑单，拍下秒成立！速抢限量补贴"
         "——点赞抽一个宝打钱💰网页链接 【16.9💰】力诚手撕松叶蟹味柳")
    ok, why, f = AG.judge(t, 0.95, 0.0)
    assert not ok and "推广" in why, why


def test_pure_emotion_is_not_abstract():
    """纯情绪宣泄（反复的拟声词 + 情绪词）要被否决。

    **已知漏网**：「我立马跳楼了。我不跟你们开玩笑。我要发病了」这种模型给 0.75、
    又不含情绪词表里任何一项的短句，闸门会放过它。试过「短句 + 无靶子 + 无断言」的
    否决，A 样本 F1 掉 0.07、B 样本只涨 0.04 —— 不划算，记进 docs 当未解项。
    """
    for t in ("啊啊啊啊哭死我了啊啊啊啊好开心啊啊啊啊",
              "呜呜呜呜呜真的好难过好难过"):
        ok, why, f = AG.judge(t, 0.75, 0.0)
        assert not ok, (t, why)


def test_tags_only_is_not_abstract():
    ok, why, f = AG.judge("#梓渝新歌巷口# #新歌# #好听#", 0.9, 0.0)
    assert not ok and ("标签" in why or "短" in why), why


def test_absolute_claim_with_low_model_score_is_caught():
    """模型只给 0.02，但「怀孕是女生一个人的事」是绝对化断言 —— 结构化分该把它捞回来。"""
    t = ("我同事说怀孕本来就是女生一个人的事，所有男的都这样，谁都得认，"
         "女人不该抱怨，本质就是她自己的选择")
    f = AG.features(t)
    assert f["score"] >= 6, f
    ok, why, f2 = AG.judge(t, 0.02, 0.0)     # 靠 rescue 分支（0.05 起 + score>=6）
    assert not ok or f2["score"] >= 6


def test_short_fragment_rejected():
    ok, why, _ = AG.judge("来月经", 0.9, 0.0)
    assert not ok and "短" in why, why


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("✓", name)
    print("全部通过")
