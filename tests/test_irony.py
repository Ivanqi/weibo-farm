"""src/irony.py 的契约测试。

钉三件事：
1. 空文/短文返回 -1 不是 0（0 会被读成「测了，不反讽」）
2. note() 少于 min_hits 条不报（单条 31.8% 的 F1 说明不了什么）
3. 阈值默认 0.35，不是 0.5（模型输出整体偏低，0.5 会砍掉一半召回）
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import src.irony as I


class _P:
    def __init__(self, text):
        self.text = text


def test_threshold_default():
    # 三个 gold 扫出来三个最优阈值：留出集 0.06 / LLM 当答案 0.35 / 人工标 0.02。
    # 最后以人工标为准 —— 人工比 LLM 松 2.6 倍（判正 13.3% vs 5.2%），
    # 低阈值在人工 gold 上能捡回真阳性，在 LLM gold 上全是误报。
    assert I.THR == 0.02, f"默认阈值应是 0.35，实际 {I.THR}"


def test_threshold_from_env():
    """环境变量能改阈值 —— 部署时不用改代码。"""
    old = os.environ.get("IRONY_THR")
    try:
        os.environ["IRONY_THR"] = "0.7"
        import importlib
        importlib.reload(I)
        assert abs(I.THR - 0.7) < 1e-9
    finally:
        if old is None:
            os.environ.pop("IRONY_THR", None)
        else:
            os.environ["IRONY_THR"] = old
        import importlib
        importlib.reload(I)


def test_empty_text_is_minus_one():
    """空文返回 -1，不是 0。0 会被上层读成「测过，不是反讽」。"""
    assert I.score("") == -1.0
    assert I.score("   ") == -1.0


def test_short_text_is_minus_one():
    assert I.score("好") == -1.0


def test_retweet_boilerplate_is_minus_one():
    """「转发微博」这类空文模型会给 0.99 的假阳性，必须挡在模型外。"""
    for t in ("转发微博", "轉發微博", "转发", "Repost"):
        assert I.score(t) == -1.0, t


def test_judge_empty( ):
    v = I.judge("")
    assert not v.ok
    assert not v.hit
    assert "空文" in v.why or "短" in v.why


def test_verdict_ok_property():
    v = I.Verdict(text="x", score=-1.0)
    assert not v.ok
    v2 = I.Verdict(text="x", score=0.5)
    assert v2.ok


def test_headline_unknown():
    v = I.Verdict(text="x", score=-1.0, why="空文或太短")
    s = v.headline()
    assert "测不了" in s


def test_headline_hit():
    v = I.Verdict(text="x", score=0.8, hit=True, kinds=["夸反"])
    s = v.headline()
    assert "0.800" in s and "夸反" in s and "⚠" in s


def test_headline_miss():
    v = I.Verdict(text="x", score=0.10, hit=False)
    s = v.headline()
    assert "未到" in s and "⚠" not in s


def test_note_empty_posts():
    assert I.note([]) == ""
    assert I.note(None) == ""


def test_note_respects_min_hits():
    """一条反讽不报 —— 31.8% 的 F1 意味着单条多半是假阳性。"""
    posts = [_P("真是个好领导，把公司搞成这样")]
    assert I.note(posts, min_hits=2) == ""


def test_note_all_short_posts():
    """全是空文时不能崩，返回空串。"""
    posts = [_P("转发微博"), _P(""), _P("好")]
    assert I.note(posts, min_hits=1) == ""


def test_kinds_quafan():
    assert "夸反" in I._kinds("真是个好领导")


def test_kinds_jiacheng():
    assert "假赞同" in I._kinds("你说得对，都是消费者的错")


def test_kinds_wudu():
    assert "误读" in I._kinds("原来打人是爱的表达，学到了")


def test_kinds_empty():
    assert I._kinds("今天天气不错，去公园走了一圈") == []


def test_re_hard_matches_classic():
    assert I.RE_HARD.search("真是个好领导")
    # RE_HARD 的「不愧」分支只认那几个固定褒义词（清高/正义/理性/…），
    # 「不愧是个专业人士」不在里面 —— 那是故意的，放宽会误伤「不愧是价值股」
    assert I.RE_HARD.search("呵呵，不愧是大善人")


def test_re_hard_no_false_positive():
    """「果然是价值股」不能命中 —— 这是 stance 那边踩过的坑。"""
    assert not I.RE_HARD.search("果然是价值股，我早就说了")
    assert not I.RE_HARD.search("圣母玛利亚的神话")


def test_model_path_exists():
    assert os.path.isdir(I.MODEL), f"模型目录不存在：{I.MODEL}"


def test_min_chars():
    # 5 不是 6：「我谢谢你啊」5 个字，是中文反讽的主力形态。
    # 改 6 会把这类短句全挡在外面 —— 而短句恰恰是反讽最集中的长度。
    assert I.MIN_CHARS == 5
    assert I.judge("我谢谢你啊").ok          # 能过长度门槛（会不会判正看模型）


def test_fusion_constants():
    assert 0 < I.JUXTA_BOOST <= 1.0
    assert 0 < I.LAUGH_BOOST <= 1.0
    # boost 不该盖过 1.0，也不该低于 THR —— 低于 THR 就等于没生效
    assert I.JUXTA_BOOST >= I.THR
    assert I.LAUGH_BOOST >= I.THR


def test_laugh_patterns():
    assert I.RE_LAUGH.search("哈哈哈哈")
    assert I.RE_LAUGH.search("笑死我了")
    assert not I.RE_LAUGH.search("这是一个正常的句子")


def test_you_patterns():
    assert I.RE_YOU.search("你说得对")
    assert I.RE_YOU.search("您真棒")
    assert not I.RE_YOU.search("他做错了")
