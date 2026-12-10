"""转化痕迹（`src/convert.py`）测试。模块级函数（R10）。"""

from src import convert as CV


def test_coupon_and_card():
    j = CV.judge_text("复制这条信息￥AbC12345￥打开手淘，领券后 9.9 元")
    assert j["coupon"] is True
    j2 = CV.judge_text("39.2 猫超好价 毕生之研厚脸皮水 item.taobao.com/xx")
    assert j2["card"] is True


def test_bought_requires_first_person_completion():
    assert CV.judge_text("我已经下单了，等发货")["bought"] is True
    assert CV.judge_text("已到货，包装很好")["bought"] is True


def test_negation_wins():
    """「买不起/没抢到」里也含「买」，不能算买家（R7 类错误）。"""
    assert CV.judge_text("买不起，210 也太贵了")["bought"] is False
    assert CV.judge_text("没抢到，秒没")["bought"] is False
    assert CV.judge_text("想买但还在犹豫")["bought"] is False


def test_refund_counted_separately():
    j = CV.judge_text("买了但是货不对板，已经退了")
    assert j["bought"] is True
    assert j["refund"] is True


def test_empty_words_are_none_not_zero():
    """没有评论 → 自述比例是 None，不是 0%（「没观测到」≠「零转化」）。"""
    m = CV.metrics([{"text": "今天好价出画圈"}], [])
    assert m["n_comments"] == 0
    assert m["bought_share"] is None
    assert m["step"] == "none"


def test_step_progression():
    m = CV.metrics([{"text": "领券后 9.9 元"}], [])
    assert m["step"] == "coupon"
    m2 = CV.metrics([{"text": "领券后 9.9 元"}], [{"text": "我已经下单了"}])
    assert m2["step"] == "bought"


def test_line_says_it_is_not_conversion_rate():
    m = CV.metrics([{"text": "领券后 9.9 元"}], [])
    txt = CV.line(m)
    assert "不是转化率" in txt
    assert "券/口令" in txt


def test_question_is_not_self_report():
    assert CV.judge_text("收到了吗？她走鱼出")["bought"] is False
    assert CV.judge_text("已经下单了吗")["bought"] is False
