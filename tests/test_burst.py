"""tests/test_burst.py — 单人连转判据"""

from src import burst as B


def _ts(gaps):
    """从间隔序列造时间戳"""
    out = [0.0]
    for g in gaps:
        out.append(out[-1] + g)
    return out


def test_chain_basic():
    # 间隔 1 秒，5 个间隔 → 6 条全在 60 秒内
    assert B.chain(_ts([1] * 5)) == 6


def test_chain_window_boundary():
    # 0,30,60 三条都在 60 秒窗口内；61 不在
    assert B.chain([0, 30, 60, 61]) == 3


def test_chain_spread_out():
    # 每 5 分钟一条，60 秒窗口只能装 1 条
    assert B.chain(_ts([300, 300, 300])) == 1


def test_chain_empty_and_single():
    assert B.chain([]) == 0
    assert B.chain([123.0]) == 1


def test_chain_unsorted_input():
    assert B.chain([20, 0, 50, 100]) == 3


def test_chain_picks_best_window():
    # 前面稀，后面密（2000~2004 五条）
    ts = [0, 1000, 2000, 2001, 2002, 2003, 2004]
    assert B.chain(ts) == 5


def test_chain_auto_tightening():
    """间隔 7 秒 × 20 条 → 跨度 133 秒，60 秒窗口只装得下 9 条

    这条钉的是「peak 不是 n」—— 最容易写错的地方。
    """
    n = B.from_series("x", _ts([7] * 19))
    assert n.n == 20
    assert n.peak == 9
    assert not n.burst


def test_gap_median():
    assert B.gap_median([0, 10, 30]) == 15.0
    assert B.gap_median([5]) == 0.0
    assert B.gap_median([]) == 0.0


def test_hit_machine():
    # 间隔 2 秒 × 20 条 → 跨度 38 秒，全在窗口内
    b = B.from_series("1", _ts([2] * 19), zero_inter=0.92, name="爱搞事视频")
    assert b.peak == 20
    assert b.burst and b.sustained and b.silent and not b.org
    assert b.hit


def test_hit_needs_silence():
    b = B.from_series("2", _ts([2] * 19), zero_inter=0.10)
    assert b.burst and not b.silent
    assert not b.hit


def test_hit_needs_sustained():
    """偶发一次爆发 + 平时很慢 → 不算（王一博的小美人形态）

    构造：先造一次 12 条密集爆发，再散落几百条慢的，整体间隔中位被拉高。
    """
    ts = list(_ts([2] * 11))                       # 12 条密集
    tail = ts[-1]
    for i in range(200):                           # 200 条，每 900 秒一条
        tail += 900
        ts.append(tail)
    b = B.from_series("3", ts, zero_inter=0.95)
    assert b.peak == 12
    assert b.burst
    assert not b.sustained
    assert not b.hit
    assert "不是持续快" in b.detail()


def test_hit_excludes_org():
    b = B.from_series("4", _ts([2] * 11), zero_inter=0.90, verified="1", name="灞桥区法院")
    assert b.burst and b.sustained and b.silent and b.org
    assert not b.hit
    assert "机构号" in b.detail()


def test_hit_unknown_interaction_not_counted():
    # zero_inter 未知（-1）时不判
    b = B.from_series("5", _ts([2] * 19))
    assert not b.silent
    assert not b.hit


def test_burst_below_min():
    # 间隔 2 秒 × 8 → 9 条，不够 10
    b = B.from_series("6", _ts([2] * 8), zero_inter=0.99)
    assert b.peak == 9
    assert not b.burst


def test_note_empty_when_no_hit():
    items = [B.from_series("7", _ts([2] * 19), zero_inter=0.10)]
    assert B.note(items) == ""


def test_note_headline():
    items = [
        B.from_series("8", _ts([2] * 19), zero_inter=0.92, name="爱搞事视频"),
        B.from_series("9", _ts([3] * 12), zero_inter=0.89, name="yangjimmy"),
    ]
    s = B.note(items)
    assert "单人连转" in s
    assert "爱搞事视频" in s
    assert "20 条" in s
    assert "另有 1 个号" in s


def test_headline_fields():
    b = B.from_series("10", _ts([2] * 19), zero_inter=0.923, name="X")
    h = b.headline()
    assert "60 秒内连转 20 条" in h
    assert "间隔中位 2 秒" in h
    assert "零互动 92%" in h


def test_org_types_cover_gov_and_media():
    assert B.ORG_TYPES == {"1", "2", "3", "7"}
