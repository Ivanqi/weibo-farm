"""补画像失败队列（`src/profile_fail.py`）。

写这些用例的原因：这条队列决定「哪些号明天还会再问一次」，错了会静默出两种后果 ——
①失败的号永远不进队列（隔天重试形同虚设）②已补上的号一直留在队列里（每次 fill 白问）。
两边都不会报错，只能靠断言看住。
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

from src import profile_fail as PF

DAY = PF.DAY


def _tmp() -> Path:
    d = tempfile.mkdtemp(prefix="pf_")
    p = Path(d) / "profile_fail.jsonl"
    os.environ["WF_PROFILE_FAIL"] = str(p)
    return p


def test_record_puts_uid_in_queue_and_delays_one_day():
    _tmp()
    n = PF.record(["1001"], reason="detail 空", now=0.0)
    assert n == 1
    assert PF.load()["1001"]["tries"] == 1
    # 当天不到期、隔天到期
    assert PF.due(now=0.5 * DAY) == []
    assert PF.due(now=1.5 * DAY) == ["1001"]


def test_second_failure_backs_off_three_days():
    _tmp()
    PF.record(["1001"], now=0.0)
    PF.record(["1001"], now=0.1 * DAY)
    r = PF.load()["1001"]
    assert r["tries"] == 2
    assert abs((r["next_at"] - 0.1 * DAY) / DAY - 3.0) < 0.01


def test_resolve_takes_uid_out_of_queue():
    _tmp()
    PF.record(["1001", "1002"], now=0.0)
    assert set(PF.due(now=2 * DAY)) == {"1001", "1002"}
    PF.resolve(["1001"], now=1.0 * DAY)
    assert PF.due(now=2 * DAY) == ["1002"]
    assert "1001" not in PF.load()


def test_empty_queue_says_so_instead_of_silence():
    _tmp()
    line = PF.line()
    assert "空" in line
    PF.record(["1001"], now=0.0)
    line2 = PF.line(now=0.0)
    assert "1 个号待重试" in line2


def test_duplicate_uid_in_one_call_recorded_once():
    _tmp()
    n = PF.record(["1001", "1001", ""], now=0.0)
    assert n == 1
    assert PF.load()["1001"]["tries"] == 1
