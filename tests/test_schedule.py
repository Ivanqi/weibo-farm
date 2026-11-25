"""证据卡时间窗（src/evidence/schedule.py）的边界测试。

窗口是用户指定的：00:00–08:58、12:01–13:58、18:01–24:00。
左闭右开，所以 08:58 那一分钟已经有卡就不出了 —— 这正是要钉住的边界。
"""

import os
import time

from src.evidence import schedule as ES


def _ts(h: int, m: int) -> float:
    t = time.localtime()
    return time.mktime((t.tm_year, t.tm_mon, t.tm_mday, h, m, 0, 0, 0, -1))


def test_windows_by_boundary():
    cases = [
        ((0, 0), True), ((8, 57), True), ((8, 58), False),
        ((12, 0), False), ((12, 1), True), ((13, 57), True), ((13, 58), False),
        ((17, 30), False), ((18, 1), True), ((23, 59), True),
    ]
    for (h, m), want in cases:
        got = ES.in_window(_ts(h, m))
        assert got == want, f"{h:02d}:{m:02d} 应为 {want}，实际 {got}"


def test_next_window_points_forward():
    for h, m in ((0, 0), (9, 30), (12, 1), (14, 30), (18, 1), (23, 59)):
        now = _ts(h, m)
        nxt = ES.next_window(now)
        assert nxt > now, f"{h:02d}:{m:02d} 的下一窗口没往前走"
        assert ES.in_window(nxt), f"{h:02d}:{m:02d} 算出的下一窗口起点不在窗口内"


def test_label_readable():
    lab = ES.label()
    assert "00:00" in lab and "08:58" in lab and "12:01" in lab and "18:01" in lab


def test_env_override():
    old = os.environ.get("EVIDENCE_HOURS")
    try:
        os.environ["EVIDENCE_HOURS"] = "9-17"
        allowed = ES._parse("9-17")
        assert allowed == ((540, 1020),)
        assert ES.minute_of_day(_ts(10, 0)) == 600
    finally:
        if old is None:
            os.environ.pop("EVIDENCE_HOURS", None)
        else:
            os.environ["EVIDENCE_HOURS"] = old
