"""注册时间集中度：纯逻辑自测（不打接口）。"""
from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import batch as B            # noqa: E402


class FakeProfile:
    """只带 batch 用到的字段。"""

    def __init__(self, uid: str, created: str, ok: bool = True):
        self.uid = uid
        self.ok = ok
        if created:
            ts = dt.datetime.strptime(created, "%Y-%m-%d").timestamp()
            self.created_ts = ts
            self.days = (dt.datetime.now().timestamp() - ts) / 86400
        else:
            self.created_ts = 0.0
            self.days = 0.0


def _p(uid: str, d: str, ok: bool = True) -> FakeProfile:
    return FakeProfile(uid, d, ok)


def test_batched_true() -> bool:
    """11/26 同一天 = 实测那个商单矩阵（真实数据 7 个日期）。"""
    ps = [_p(str(i), "2012-12-14") for i in range(11)]
    ps += [_p(str(100 + i), "2017-08-30") for i in range(5)]
    ps += [_p(str(200 + i), "2018-08-24") for i in range(3)]
    ps += [_p(str(300 + i), "2016-11-22") for i in range(2)]
    ps += [_p(str(400 + i), "2017-04-27") for i in range(2)]
    ps += [_p(str(500 + i), "2018-10-31") for i in range(2)]
    ps += [_p("600", "2018-09-11")]
    c = B.cluster_of(ps)
    assert c.n == 26, c.n
    assert c.top_day == "2012-12-14", c.top_day
    assert c.top_day_n == 11, c.top_day_n
    assert abs(c.top_day_ratio - 11 / 26) < 1e-6
    assert c.n_days == 7, c.n_days
    assert c.batched, "26 个号 7 个日期 42% 同一天，应该判同批"
    assert "同批注册" in c.headline()
    return True


def test_scattered_false() -> bool:
    """26 个号 26 个不同日期 = 随机对照。"""
    ps = [_p(str(i), f"20{10 + i % 15}-0{1 + i % 9}-1{ i % 9}") for i in range(26)]
    c = B.cluster_of(ps)
    assert c.n_days >= 20, c.n_days
    assert not c.batched, "散号不该判同批"
    assert "分散" in c.headline()
    return True


def test_min_sample() -> bool:
    """4 个号全同一天：占比 100% 但样本太小。"""
    ps = [_p(str(i), "2015-06-01") for i in range(4)]
    c = B.cluster_of(ps)
    assert c.n == 4
    assert c.top_day_ratio == 1.0
    assert not c.batched, "只有 4 个号，不该判同批（BATCH_MIN=5）"
    return True


def test_ratio_too_low() -> bool:
    """10 个号里 2 个同一天 = 20%，低于阈值。"""
    ps = [_p("a", "2015-06-01"), _p("b", "2015-06-01")]
    ps += [_p(f"x{i}", f"2019-0{1 + i}-01") for i in range(8)]
    c = B.cluster_of(ps)
    assert c.top_day_n == 2
    assert abs(c.top_day_ratio - 0.2) < 1e-6
    assert not c.batched, "20% < 25%"
    return True


def test_spread_too_high() -> bool:
    """6 个号里 3 个同一天（50%），但剩 3 个各不相同的日期 → spread 4/6=0.67。"""
    ps = [_p("a", "2015-06-01"), _p("b", "2015-06-01"), _p("c", "2015-06-01"),
          _p("d", "2016-01-01"), _p("e", "2017-01-01"), _p("f", "2018-01-01")]
    c = B.cluster_of(ps)
    assert c.top_day_n == 3
    assert abs(c.top_day_ratio - 0.5) < 1e-6
    assert c.n_days == 4
    assert abs(c.spread - 4 / 6) < 1e-6
    assert not c.batched, "日期太散（spread 0.67 > 0.5），不判同批"
    return True


def test_empty_and_missing() -> bool:
    """没有画像 / 画像全失败 / 没 created_ts —— 都返回 n=0 不炸。"""
    assert B.cluster_of([]).n == 0
    assert not B.cluster_of([]).batched
    assert "没有可用画像" in B.cluster_of([]).headline()

    bad = [_p("a", "2015-06-01", ok=False)]
    assert B.cluster_of(bad).n == 0

    no_ts = [FakeProfile("a", "")]
    assert B.cluster_of(no_ts).n == 0
    assert B.check(None, []) == B.Cluster() or B.check(None, []).n == 0
    return True


def test_evidence() -> bool:
    """同批才给证据句，散号返回空串。"""
    batched = B.cluster_of([_p(str(i), "2012-12-14") for i in range(11)]
                           + [_p(f"z{i}", f"2017-0{1 + i}-01") for i in range(5)])
    ev = B.evidence(batched)
    assert ev, "同批应该有证据句"
    assert "注册于同一天" in ev
    assert "2012-12-14" in ev

    scattered = B.cluster_of([_p(str(i), f"20{10 + i}-01-01") for i in range(20)])
    assert B.evidence(scattered) == ""
    return True


def test_month_rollup() -> bool:
    """同一个月不同日子也要能看出来。"""
    ps = [_p(str(i), f"2013-03-{10 + i}") for i in range(15)]
    c = B.cluster_of(ps)
    assert c.top_month == "2013-03"
    assert c.top_month_n == 15
    assert c.n_days == 15
    # 15 个号 15 个日期 → spread 1.0，不判同批（BATCH_SPREAD=0.5）
    assert not c.batched, "同月但不同日，按现有判据不判同批"
    return True


if __name__ == "__main__":
    tests = [(k, v) for k, v in sorted(globals().items()) if k.startswith("test_")]
    ok = fail = 0
    for name, fn in tests:
        try:
            fn()
            print(f"  ✓ {name}")
            ok += 1
        except AssertionError as e:
            print(f"  ✗ {name}: {e}")
            fail += 1
        except Exception as e:  # noqa: BLE001
            print(f"  ✗ {name}: {type(e).__name__}: {e}")
            fail += 1
    print(f"\n通过 {ok}，失败 {fail}")
    raise SystemExit(1 if fail else 0)
