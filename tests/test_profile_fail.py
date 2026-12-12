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


def test_terminal_uid_never_comes_due_again():
    """账号已注销 = 终态：留在台账里好解释「为什么这个号补不上」，但永不重试。"""
    p = _tmp()
    PF.record(["2001"], reason="这里还没有内容", terminal=True, now=0.0)
    assert PF.load()["2001"]["terminal"] is True
    assert PF.due(now=100 * DAY) == []
    assert "已注销 1 个" in PF.line(now=0.0)
    # 还留在文件里（不是被删掉），这样卡上能说出原因
    assert p.read_text(encoding="utf-8").count("2001") == 1


def test_queue_file_is_compacted_to_one_row_per_uid():
    """曾经 append-only：132 行只有 115 个 uid，靠「最后一条」语义猜状态。"""
    p = _tmp()
    PF.record(["3001"], now=0.0)
    PF.record(["3001"], now=0.1 * DAY)
    PF.record(["3002"], now=0.2 * DAY)
    lines = [x for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]
    assert len(lines) == 2
    assert PF.load()["3001"]["tries"] == 2
    PF.resolve(["3001"])
    lines2 = [x for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]
    assert len(lines2) == 1 and "3001" not in p.read_text(encoding="utf-8")


def test_reason_is_kept_verbatim():
    """原因必须是接口原话 —— 写死一句「没返回」会掩盖我们自己的判据错误。"""
    _tmp()
    PF.record(["4001"], reason="这里还没有内容")
    assert PF.load()["4001"]["reason"] == "这里还没有内容"
