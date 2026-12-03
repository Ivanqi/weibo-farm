"""为什么候选按「对抗性」排而不是按体积排（2026-12-02 用户：claim 卡太过于平淡）。"""

from src import claims as CL


def _c(texts):
    return {"posts": [{"text": t, "uid": str(i), "name": n} for i, (t, n) in enumerate(texts)],
            "n_posts": len(texts), "n_uids": len(texts)}


def test_news_boilerplate_scores_low():
    """通稿：同一句话被多家媒体逐字转，没有可争的东西。"""
    t = ("当地时间12月1日，据美国消费者新闻与商业频道报道，"
         "美国贸易代表办公室宣布对部分商品加征关税，涉及金额约1000亿美元。")
    m = CL.contested(_c([(t, "央视新闻"), (t, "中国日报"), (t, "新华社")]))
    assert m["score"] < 6, m


def test_debunk_beats_boilerplate():
    """「不实」「辟谣」这类带反驳的说法，对抗性要高于纯通稿。"""
    boiler = ("当地时间12月1日，据美国消费者新闻与商业频道报道，"
              "美国贸易代表办公室宣布对部分商品加征关税，涉及金额约1000亿美元。")
    debunk = ("网传湖南常德石门桔子含致癌物，经核实不实：检测报告里根本没有这项指标，"
              "当地农业局已辟谣。")
    a = CL.contested(_c([(boiler, "央视新闻"), (boiler, "中国日报")]))
    b = CL.contested(_c([(debunk, "某网友"), (debunk.replace("不实", "是假的"), "另一网友")]))
    assert b["score"] > a["score"], (a, b)


def test_rank_key_prefers_contested():
    c1 = {"n_posts": 300, "n_uids": 200}
    c2 = {"n_posts": 20, "n_uids": 18}
    assert CL.rank_key(c2, {"score": 8.0}) < CL.rank_key(c1, {"score": 1.0})
