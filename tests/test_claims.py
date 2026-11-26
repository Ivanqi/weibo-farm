"""说法（claim）合并与扩散统计的测试。

两个常被写错的点，各钉一个用例：
1. 同一说法的不同写法必须并起来（去话题/@/标点后 4-gram 相似）；
2. 「首发」要按**相对原帖发布时刻**算，不能按绝对时间——多个种子帖发布时间不同。
"""
import time

from src import claims as CL
from src import diffusion as DF


def _p(text, uid="1", ts=0.0, mid="m1", word="w"):
    return {"text": text, "uid": uid, "ts": ts, "mid": mid, "word": word}


def test_cluster_merges_variants():
    posts = [
        _p("这家店的酸菜是土坑里踩出来的，还敢卖给学生吃", uid="1"),
        _p("这家店的酸菜是土坑里踩出来的，还敢卖给学生吃！", uid="2"),
        _p("#话题# 这家店的酸菜是土坑里踩出来的 还敢卖给学生吃", uid="3"),
        _p("今天天气不错适合出门散步顺便买点水果回家", uid="4"),
    ]
    cl = CL.cluster(posts)
    assert len(cl) == 2, [c["rep"][:20] for c in cl]
    top = cl[0]
    assert top["n_posts"] == 3 and top["n_uids"] == 3
    assert len(top["cid"]) == 12


def test_cluster_skips_short_text():
    posts = [_p("+1"), _p("支持"), _p("转发微博")]
    assert CL.cluster(posts) == []


def test_cid_stable_across_days():
    a = CL.cluster([_p("同一段话说两遍就会变成两个簇吗不会的", uid="1")])[0]["cid"]
    b = CL.cluster([_p("同一段话说两遍就会变成两个簇吗不会的", uid="9")])[0]["cid"]
    assert a == b


def test_stats_first_is_relative_to_origin():
    origin = 1_000_000.0
    edges = [
        {"uid": "1", "name": "a", "fans": 10, "at": origin + 60, "delay_s": 60},
        {"uid": "2", "name": "b", "fans": 50000, "at": origin + 10, "delay_s": 10},
        {"uid": "3", "name": "c", "fans": 20, "at": origin + 100, "delay_s": 100},
    ]
    st = DF.stats(edges, origin, delay_key="delay_s")
    assert st["first3"][0]["uid"] == "2"          # 距离原帖最近的那条
    assert st["delay_min"] == 10 / 60.0
    assert st["tiers"]["<100"] == 2 and st["tiers"]["≥50k"] == 1


def test_stats_amplifiers_count_repeats():
    origin = time.time() - 3600
    edges = [{"uid": "9", "name": "x", "fans": 5, "at": origin + i, "delay_s": i}
             for i in range(3)]
    edges += [{"uid": "8", "name": "y", "fans": 5, "at": origin + 10, "delay_s": 10}]
    st = DF.stats(edges, origin, delay_key="delay_s")
    assert st["amplifiers"][0]["uid"] == "9" and st["amplifiers"][0]["n"] == 3
    assert st["repeat_share"] == 0.75


def test_layers_use_t_field():
    origin = 1_000_000.0
    edges = [{"uid": str(i), "fans": 10, "at": origin + 30 * i, "delay_s": 30 * i}
             for i in range(1, 5)]
    st = DF.stats(edges, origin, delay_key="delay_s")
    assert st["layers"] and st["layers"][0]["label"] == "0~10 分钟"
    assert st["layers"][0]["n"] == 4


def test_burst_of_finds_the_step():
    """起量 = 第一个「速率 ≥ max(0.5, 4×基线)」且之后占到 20% 的点。"""
    t = 1_700_000_000.0
    # 前 6 个点每 5 分钟 +0（基线 0），第 7 个点 5 分钟内 +40 条
    series = [(t + i * 300, 0) for i in range(6)]
    series += [(t + 6 * 300, 40), (t + 7 * 300, 90)]
    b = DF.burst_of(series)
    assert b["burst"] is not None
    assert b["burst"]["at"] == t + 6 * 300
    assert b["burst"]["inc"] == 40
    assert b["gap_med_min"] == 5.0 and b["thin"] is False


def test_burst_of_ignores_late_single_spike():
    """末尾才蹦一下（且总量占比不足 20%）不算起量：那多半是补采/接口抖动。"""
    t = 1_700_000_000.0
    series = [(t + i * 300, 100 + i) for i in range(10)]      # 全程 100→109
    series.append((t + 10 * 300, 111))                        # 尾巴 +2
    b = DF.burst_of(series)
    assert b["burst"] is None


def test_burst_of_needs_three_points():
    assert DF.burst_of([(1.0, 0), (2.0, 5)])["n"] == 2
    assert "burst" not in DF.burst_of([(1.0, 0), (2.0, 5)])
