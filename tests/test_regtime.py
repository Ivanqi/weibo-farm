"""注册时间秒级判据的回归"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from datetime import datetime

from src import regtime as RT


def _ts(s: str) -> float:
    return datetime.strptime(s, "%Y-%m-%d %H:%M:%S").timestamp()


# 2026-11-08 那天的真实形状（截了 5 个同秒批次里的一批 + 几个零散）
REAL = [(f"u{i}", _ts("2026-11-08 23:30:57"), f"名字{i}") for i in range(14)]
REAL += [(f"v{i}", _ts("2026-11-08 23:31:00"), f"散{i}") for i in range(12)]
REAL += [(f"w{i}", _ts(f"2026-11-08 23:5{i}:0{i}"), "") for i in range(5)]


def test_same_second_basic():
    rows = [(f"u{i}", 1000.0, "") for i in range(4)]
    gs = RT.same_second(rows)
    assert len(gs) == 1, gs
    assert gs[0].n == 4
    assert gs[0].exact


def test_same_second_splits():
    rows = [(f"a{i}", 1000.0, "") for i in range(3)]
    rows += [(f"b{i}", 2000.0, "") for i in range(3)]
    gs = RT.same_second(rows)
    assert len(gs) == 2, gs
    assert {g.n for g in gs} == {3}


def test_same_second_gap_param():
    rows = [("a", 1000.0, ""), ("b", 1002.0, ""), ("c", 1004.0, "")]
    assert len(RT.same_second(rows, gap=3.0)) == 1
    assert len(RT.same_second(rows, gap=1.0)) == 0


def test_same_second_min_sample():
    rows = [("a", 1000.0, ""), ("b", 1001.0, "")]
    assert RT.same_second(rows) == []


def test_same_second_drops_zero_ts():
    rows = [("a", 0, ""), ("b", -5, ""), ("c", 1000.0, ""), ("d", 1000.0, ""), ("e", 1000.0, "")]
    gs = RT.same_second(rows)
    assert len(gs) == 1 and gs[0].n == 3, gs


def test_same_second_two_tuple_rows():
    rows = [("a", 1000.0), ("b", 1000.0), ("c", 1000.0)]
    gs = RT.same_second(rows)
    assert len(gs) == 1 and gs[0].names == ["", "", ""]


def test_shape_real_day():
    sh = RT.shape(REAL)
    assert sh.n == 31, sh.n
    assert sh.n_days == 1
    assert sh.batched, sh.detail()
    assert sh.biggest == 14, sh.biggest
    assert sh.same_sec_n == 26, sh.same_sec_n     # 14 + 12
    assert abs(sh.same_sec_ratio - 26 / 31) < 1e-6


def test_shape_ratio_too_low():
    # 43 个号里只有 3 个同秒 = 7%，够得上「数量」够不上「比例」
    rows = [(f"x{i}", 1000.0, "") for i in range(3)]
    rows += [(f"y{i}", 1000.0 + 500 * (i + 1), "") for i in range(40)]
    sh = RT.shape(rows)
    assert sh.same_sec_n == 3, sh.same_sec_n
    assert not sh.batched, sh.detail()


def test_shape_spread_day_not_batched():
    # 同一天但每 300 秒一个 —— 人工填表，不该判
    rows = [(f"u{i}", 1000.0 + 300 * i, "") for i in range(10)]
    sh = RT.shape(rows)
    assert sh.same_sec_n == 0
    assert not sh.batched
    assert not sh.manual_like, sh.detail()      # 2,700 秒还没到一小时

    rows = [(f"u{i}", 1000.0 + 3700 * i, "") for i in range(10)]
    sh = RT.shape(rows)
    assert sh.manual_like, sh.detail()


def test_shape_script_like():
    rows = [(f"u{i}", 1000.0 + 5 * i, "") for i in range(6)]
    sh = RT.shape(rows)
    assert sh.script_like, sh.detail()
    assert not sh.manual_like


def test_shape_empty():
    sh = RT.shape([])
    assert sh.n == 0 and sh.headline() == ""
    assert not sh.batched and not sh.script_like and not sh.manual_like
    assert RT.note([]) == ""


def test_shape_ignores_bad_ts():
    sh = RT.shape([("a", "x", ""), ("b", None, ""), ("c", 1000.0, "")])
    assert sh.n == 1


def test_headline_contains_time():
    g = RT.SecGroup(_ts("2026-11-08 23:30:57"), _ts("2026-11-08 23:30:57"),
                    [f"u{i}" for i in range(14)], ["吻缘", "相悬", "绒谕", "清笛渺"] + [""] * 10)
    h = g.headline()
    assert "23:30:57" in h and "14 个号" in h and "同一秒" in h, h


def test_note_hit():
    n = RT.note(REAL)
    assert n.startswith("同批注册"), n
    assert "26/31" in n, n
    # 文案必须说「同源」不说「水军」—— 判据只证明同批造出来，不证明在刷量
    assert "同源" in n, n
    assert "水军" not in n, n


def test_note_miss():
    rows = [(f"u{i}", 1000.0 + 500 * i, "") for i in range(10)]
    assert RT.note(rows) == ""


if __name__ == "__main__":
    fns = [(k, v) for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    ok = bad = 0
    for name, fn in fns:
        try:
            fn()
            ok += 1
        except Exception as e:
            bad += 1
            print(f"FAIL {name}: {type(e).__name__}: {e}")
    print(f"{ok} passed / {bad} failed")
    sys.exit(1 if bad else 0)
