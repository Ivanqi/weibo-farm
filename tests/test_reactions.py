from src.evidence import reactions as R


def test_noise_and_short_are_dropped():
    rows = [{"text": "转发微博"}, {"text": "好"}, {"text": "@某某 这判决太离谱了吧"}]
    assert [r["label"] for r in R.pick(rows)] == ["反对"]


def test_similar_lines_collapse_into_one_cluster():
    rows = [{"text": "这判决太离谱了吧", "likes": 1},
            {"text": "这判决真的太离谱了吧", "likes": 0},
            {"text": "支持法院判决没错", "likes": 5}]
    picks = R.pick(rows, 3)
    # 2026-12-07 排序改成「赞优先、簇大小只做平票」→ 赞 5 的赞成句排第一，
    # 合成一簇的两句（同簇 2 条）排第二。
    assert len(picks) == 2                      # 相似两句合成一簇
    assert picks[0]["likes"] == 5
    assert picks[1]["same"] == 2 and picks[1]["likes"] == 1


def test_same_label_capped_at_two():
    rows = [{"text": "太离谱了", "likes": 1}, {"text": "真是荒唐", "likes": 2},
            {"text": "凭什么这么判", "likes": 3}, {"text": "活该倒霉", "likes": 4},
            {"text": "看不懂这判决", "likes": 5}]
    picks = R.pick(rows, 3)
    assert sum(1 for p in picks if p["label"] == "反对") <= 2


def test_section_is_honest_when_few():
    md = R.section([{"text": "全收藏饿死宝宝了"}], "转发")
    assert "可引用的独立说法只有 1 条" in md
    assert "%" not in md                        # 绝不输出百分比
