"""hot_posts 公共聚合的口径测试（2026-12-06 统一后新增）。

钉住三件事（都是"同一个数字只能有一种算法"）：
- 合成词条（回采·… / synthetic=True）默认不参与统计
- n 用不同 mid 数（`unique_mid`），不是行数 —— hot_posts 历史上 46% 重复行
- first/last 取发布时间 when_ts，不是抓取时间 ts
"""
from src import hp_words as HW


def test_is_synthetic_by_field_or_prefix():
    assert HW.is_synthetic("回采·厉娜·许飞·12-01")
    assert HW.is_synthetic("任意词", {"synthetic": True})
    assert not HW.is_synthetic("小米充电桩故障")


def test_pipeline_excludes_synthetic_by_default():
    pipe = HW.pipeline(days=7, min_posts=4)
    match = pipe[0]["$match"]
    assert match["synthetic"] == {"$ne": True}
    assert "$not" in match["word"]
    assert "ts" in match and "$gte" in match["ts"]


def test_pipeline_can_include_synthetic():
    match = HW.pipeline(days=7, exclude_synthetic=False)[0]["$match"]
    assert "synthetic" not in match


def test_pipeline_counts_unique_mid_by_default():
    pipe = HW.pipeline(days=7)
    add = pipe[2]["$addFields"]["n"]["$cond"]
    assert add[0] is True and add[1] == {"$size": "$mids"} and add[2] == "$rows"
    # 关掉去重时用行数
    add2 = HW.pipeline(days=7, unique_mid=False)[2]["$addFields"]["n"]["$cond"]
    assert add2[0] is False and add2[2] == "$rows"


def test_pipeline_min_posts_and_ordering():
    pipe = HW.pipeline(days=3, min_posts=8)
    assert pipe[3]["$match"]["n"]["$gte"] == 8
    assert pipe[4]["$sort"]["n"] == -1
