"""触达层画像与意愿指数（2026-11-24 加）。

要钉住的规矩：
- 粉丝「没测到」不能算低粉（`未知` 单列）——这条在 `followers` 那一轮已经踩过；
- 重叠度按 uid 集合算，三层全不重叠要说「三拨人」，不能合并成一个受众；
- 意愿指数只做横向比较，分母是先验上限，不能当绝对值。
"""

from src.evidence import demand as DM
from src.evidence import reach as RE


def test_bucket_unknown_is_not_low():
    assert RE.bucket(None) == "未知"
    assert RE.bucket(0) == "未知"
    assert RE.bucket(499) == "<500"
    assert RE.bucket(500) == "500~5k"
    assert RE.bucket(50_000) == "≥5万"


def test_tier_unknown_excluded_from_measured():
    rows = [{"uid": "1", "fans": None}, {"uid": "2", "fans": 0},
            {"uid": "3", "fans": 100}, {"uid": "4", "fans": 60_000}]
    t = RE.tier(rows)
    assert t["n_uids"] == 4
    assert t["buckets"]["未知"] == 2
    assert t["measured"] == 2
    assert RE.small_share(t) == 0.5          # 分母是测到的 2 个
    assert RE.bigv_share(t) == 0.5


def test_hour_of_is_cst():
    # 2026-11-24 13:00 UTC = 21:00 北京时间
    ts = 1795525200.0
    assert RE.hour_of(ts) == 21
    assert RE.hour_of(0) is None
    assert RE.hour_of(None) is None


def test_overlap_counts_same_uid():
    posters = [{"uid": "1", "fans": 100}, {"uid": "2", "fans": 200}]
    reps = [{"uid": "1", "fans": 100}]
    cmts = [{"uid": "3", "fans": 300}]
    r = RE.reach(posters, reps, cmts)
    assert r["inter"]["发帖∩转发"] == 1
    assert r["inter"]["三层都有"] == 0
    assert r["jaccard"]["发帖/转发"] == 0.5


def test_reach_verdict_three_crowds():
    r = RE.reach([{"uid": "a", "fans": 10}], [{"uid": "b", "fans": 20}],
                 [{"uid": "c", "fans": 30}])
    assert "三拨人" in r["verdict"]


def test_reach_verdict_insider():
    r = RE.reach([{"uid": "a", "fans": 10}], [{"uid": "a", "fans": 10}],
                 [{"uid": "a", "fans": 10}])
    assert "自家人" in r["verdict"]


def test_index_bands_and_cap():
    assert DM.index({"n": 0})["score"] is None
    low = DM.index({"n": 100, "transact_share": 0.0, "desire_share": 0.0})
    assert low["score"] == 0 and low["band"] == "几乎没有"
    # 交易词到上限一半（0.05/0.10）+ 意愿词到上限一半（0.15/0.30）= 30+20 = 50 分
    mid = DM.index({"n": 100, "transact_share": 0.05, "desire_share": 0.15})
    assert mid["score"] == 50 and mid["band"] == "中"
    top = DM.index({"n": 100, "transact_share": 0.9, "desire_share": 0.9})
    assert top["score"] == 100 and top["band"] == "极强"


def test_comment_time_parsing_month_day():
    t = DM._ts("11-24 21:05")
    assert t > 0
    import time as _t
    assert _t.strftime("%H:%M", _t.localtime(t)) == "21:05"
