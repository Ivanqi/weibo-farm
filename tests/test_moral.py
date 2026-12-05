"""`src/moral.py` 的判定用例（道德资产叙事，高精度规则）。

四个用例本身就是这批规则的设计依据：
1. 你给的截图文本 → 必须判「是」（三件齐 + 第一人称 + 无自救）
2. 新闻通稿（别人被骗）→ 必须判「不是」（没有第一人称索取）
3. 有自救动作 → 必须降级为「形似」（不是道德资产，是困境记录）
4. 普通陈述 → 必须判「不是」
"""

from src import moral as M


SCREENSHOT = (
    "被诈骗+损失200w。我老公问我，如果放他身上，我能不能一起扛。"
    "他把债都背在身上，对自己真的更抠了。但是还会和我说，熬过这两年就好了。"
    "他真的把自己所有的正能量给了我。有时候想想，他应该上辈子欠我的。"
)
NEWS = ("女子被骗花1400万囤300件低价水晶，据上海电视台案件聚焦报道，"
        "一名女子参加课程后累计花费1400余万元。")
RESCUED = "老公替我还了30万欠款，我现在每天跑外卖还他，我不想要这种心安理得。"
NEUTRAL = "今天天气不错，去公园走了走，看到有人在放风筝。"


def test_moral_credit_on_screenshot():
    r = M.judge(SCREENSHOT)
    assert r["label"] == "moral_credit", r
    assert r["n"] == 3
    assert "第一人称" in r["tags"]
    assert r["score"] >= 0.9


def test_news_is_not_moral_credit():
    r = M.judge(NEWS)
    assert r["label"] == "none", r
    assert "索取正当化" not in r["ev"]


def test_self_rescue_downgrades():
    r = M.judge(RESCUED)
    assert r["label"] == "victim_narrative", r
    assert "索取正当化" not in r["ev"]


def test_neutral_is_none():
    r = M.judge(NEUTRAL)
    assert r["label"] == "none"
    assert r["n"] == 0


def test_line_mentions_evidence():
    s = M.line(M.judge(SCREENSHOT))
    assert "道德资产" in s and "证据" in s and "被诈骗" in s
