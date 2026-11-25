"""证据卡体检（重复卡 / 索引 / 证据标记）。

这三个检查是被三次重复出卡逼出来的：
- 11-24 彩礼卡重复三次，分别是「身份含日期」「正文比对被漂移段落干扰」
  「常驻进程跑旧代码」，三次都不是同一个 bug，但都表现为「同一张卡两份」。
所以体检不查根因，只保证「出现了就能被一行命令抓到」。
"""

import tempfile
from pathlib import Path

from scripts import evidence_audit as AU

CARD = """<!-- ev:{ev} -->
# 议题判定 · 证据卡
对象 **彩礼（spam）** · 抓取时刻 **11-24 21:57:49**
"""

INDEX = """# 证据索引 · {day}

| 时刻 | 对象 | 结论 | 规模 | 卡片 |
|---|---|---|---|---|
{rows}
"""


def _mk(root: Path, day: str, name: str, ev: str = "abc123"):
    d = root / day
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(CARD.format(ev=ev), encoding="utf-8")
    return d / name


def test_duplicate_detected_across_days():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        _mk(root, "20261123", "subject-彩礼-spam.md", "abc123")
        _mk(root, "20261124", "subject-彩礼-spam.md", "abc123")
        rep = AU.scan(root)
        assert len(rep["dup"]) == 1
        assert rep["dup"][0]["keep"].startswith("20261123")
        assert AU.problems(rep) == 1


def test_same_path_different_ev_is_not_duplicate():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        _mk(root, "20261123", "subject-彩礼-spam.md", "aaa111")
        _mk(root, "20261124", "subject-彩礼-spam.md", "bbb222")
        rep = AU.scan(root)
        assert rep["dup"] == []


def test_missing_ev_flagged():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        d = root / "20261124"
        d.mkdir(parents=True)
        (d / "x.md").write_text("# 老卡\n没有标记\n", encoding="utf-8")
        rep = AU.scan(root)
        assert rep["no_ev"] == ["20261124\\x.md"] or rep["no_ev"] == ["20261124/x.md"]


def test_index_mismatch_flagged():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        d = _mk(root, "20261124", "subject-彩礼-spam.md").parent
        (d / "index.md").write_text(INDEX.format(
            day="20261124",
            rows="| 21:57 | 彩礼 | 自动化搬运矩阵 | 3 号 | [x](gone.md) |"), encoding="utf-8")
        rep = AU.scan(root)
        assert any("gone.md" in s for s in rep["index_bad"])


def test_cross_day_link_not_flagged():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        d = _mk(root, "20261124", "subject-彩礼-spam.md").parent
        (d / "index.md").write_text(INDEX.format(
            day="20261124",
            rows="| 21:57 | 彩礼 | 自动化搬运矩阵 | 3 号 | [x](subject-彩礼-spam.md) |\n"
                 "| 22:16 | 彩礼 | 自动化搬运矩阵 | 3 号 | [首见 20261123](../20261123/subject-彩礼-spam.md) |"),
            encoding="utf-8")
        rep = AU.scan(root)
        assert rep["index_bad"] == []


def test_fix_stamps_legacy_ev_and_rebuilds_index():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        d = root / "20261124"
        d.mkdir(parents=True)
        (d / "x.md").write_text("# 老卡\n正文\n", encoding="utf-8")
        AU.fix(root)
        text = (d / "x.md").read_text(encoding="utf-8")
        assert "<!-- ev:legacy" in text
        assert AU.scan(root)["no_ev"] == []
