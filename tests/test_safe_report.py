"""R41 的落地：跳过必须能跨进程汇总（日报要能看见「谁在长期丢数据」）。"""
from __future__ import annotations

import json
from pathlib import Path

from src import safe


def _redirect(tmp_path: Path):
    safe.LOG = str(tmp_path / "skips.jsonl")
    # 自建 runner 可能复用同一个临时目录：先清掉上一轮遗留，否则计数会叠加。
    Path(safe.LOG).unlink(missing_ok=True)
    safe.SKIPS.clear()
    safe.LAST.clear()


def test_skip_lands_in_file_and_aggregates(tmp_path):
    _redirect(tmp_path)
    safe.skip("a.py", ValueError("x"), "n")
    safe.skip("a.py", ValueError("x"), "n")
    safe.skip("b.py", KeyError("y"))
    mem = safe.report(10)
    disk = safe.report_file(7)
    assert mem == disk == {"a.py/ValueError:n": 2, "b.py/KeyError": 1}


def test_report_file_ignores_old_and_broken_lines(tmp_path):
    _redirect(tmp_path)
    Path(safe.LOG).write_text(
        '{"t": 1, "k": "old.py/skip"}\n'
        'not json\n'
        + json.dumps({"t": safe.time.time(), "k": "new.py/skip"}) + "\n",
        encoding="utf-8")
    assert safe.report_file(7) == {"new.py/skip": 1}


def test_file_lines_one_line_or_zero(tmp_path):
    _redirect(tmp_path)
    assert "0 次" in safe.file_lines(7)[0]
    safe.skip("c.py", RuntimeError("z"))
    line = safe.file_lines(7)[0]
    assert line.startswith("跳过计数") and "c.py/RuntimeError 1" in line


def test_gc_drops_only_old_lines(tmp_path):
    """30 天 TTL：只删旧行，不动新行；半行也一并丢（它本来就不可读）。"""
    _redirect(tmp_path)
    old = {"t": int(safe.time.time() - 40 * 86400), "k": "old.py/skip"}
    new = {"t": int(safe.time.time()), "k": "new.py/skip"}
    Path(safe.LOG).write_text(
        json.dumps(old) + chr(10) + "broken" + chr(10) + json.dumps(new) + chr(10),
        encoding="utf-8")
    assert safe.report_file(60) == {"old.py/skip": 1, "new.py/skip": 1}
    got = safe.gc(30)
    assert got == {"kept": 1, "dropped": 1}
    assert safe.report_file(60) == {"new.py/skip": 1}
