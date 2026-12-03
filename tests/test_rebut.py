"""对抗性：同事件辟谣帖计数（2026-12-02）。"""

from src import rebut as RB


def _p(t, name="网友", likes=0):
    return {"text": t, "name": name, "uid": "1", "likes": likes, "reposts": 0, "comments": 0}


def test_debunk_of_counts_only_same_event():
    rep = "网传湖南常德石门桔子含致癌物，记者走访当地果园与检测机构"
    cl = {"rep": rep, "n_posts": 20}
    rows = [
        _p(rep + "，实测第三方检测报告里没有这项指标"),          # 同事件，无否定词 → 不数
        _p("湖南常德石门桔子含致癌物 经核实为不实信息 检测报告无此项"),  # 同事件 + 否定 → 数
        _p("今天天气不错适合去爬山，顺便买点桔子"),               # 无关 → 不数
        _p("某明星辟谣恋情传闻，工作室发声明称并不属实"),          # 有否定但不同事件 → 不数
    ]
    d = RB.debunk_of(cl, rows)
    assert d["n"] == 1, d
    assert d["ratio"] == 20.0


def test_debunk_of_empty_when_no_denial():
    d = RB.debunk_of({"rep": "网传某地桔子含致癌物，记者走访当地果园", "n_posts": 5},
                     [_p("网传某地桔子含致癌物，记者走访当地果园，果农称今年销量下滑")])
    assert d["n"] == 0 and d["ratio"] is None


def test_strict_pairs_need_anchor_and_proximity():
    a = {"rep": "网传涉案金额200万元，已有多人被带走调查", "n_posts": 30, "n_uids": 28,
         "posts": [{"text": "x", "name": "某网友", "uid": "1"}]}
    b = {"rep": "经核实涉案金额200万元的说法不实，警方未通报此案", "n_posts": 2, "n_uids": 2,
         "posts": [{"text": "x", "name": "某发布", "uid": "2"}]}
    ps = RB.pairs([a, b])
    assert len(ps) == 1, ps
    assert ps[0]["pos"]["n_posts"] == 30      # 未否认的一边当 A
