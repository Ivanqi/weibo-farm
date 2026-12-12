"""`scripts/del_lines.py` 的测试（R48 删行数闸门）。

闸门的存在理由记在脚本 docstring：buzz.py 1301→658 行那次是**静默**发生的。
这里钉三件事：删行统计只认 `src/ scripts/ tests/ docs/`、超阈值要退出码 1、
放行必须带理由且理由落盘。

注意：本仓库的 `tests/_runner` **不支持 pytest fixture**（传 `monkeypatch` 会 SKIP，
统计成「通过 0」）。所以这里全部手工替换模块属性 + try/finally 还原。
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

from scripts import del_lines as DL


class _Patched:
    """临时替换模块属性，退出时还原（代替 monkeypatch）。"""

    def __init__(self, **kw):
        self.kw = kw
        self.old = {}

    def __enter__(self):
        for k, v in self.kw.items():
            self.old[k] = getattr(DL, k)
            setattr(DL, k, v)
        return self

    def __exit__(self, *a):
        for k, v in self.old.items():
            setattr(DL, k, v)
        return False


def _tmpbase() -> Path:
    d = Path(tempfile.mkdtemp(prefix="dellines_"))
    return d / "del_lines.json"


def test_deleted_sums_and_sorts():
    fake = (
        "5\t120\tsrc/a.py\n"
        "0\t3\tsrc/b.py\n"
        "1\t0\tsrc/c.py\n"          # 没删行，不计
        "-\t-\tsrc/bin.dat\n"       # 二进制，跳过
        "2\t7\tsrc/d.py\n"
    )
    with _Patched(_git=lambda args: fake):
        info = DL.deleted(limit=80)
    assert info["total"] == 130, info
    assert info["over"] is True
    assert [f["path"] for f in info["files"]][0] == "src/a.py"
    assert all(f["del"] > 0 for f in info["files"])


def test_under_limit_is_not_over():
    with _Patched(_git=lambda args: "3\t12\tsrc/x.py\n"):
        info = DL.deleted(limit=80)
    assert info["total"] == 12 and info["over"] is False


def test_check_returns_one_when_over():
    with _Patched(_git=lambda args: "3\t200\tsrc/x.py\n", BASE=_tmpbase()):
        assert DL.main(["--check"]) == 1


def test_allow_requires_a_reason():
    base = _tmpbase()
    with _Patched(_git=lambda args: "3\t200\tsrc/x.py\n", BASE=base):
        assert DL.main(["--allow", "   "]) == 2          # 空理由不接受
    assert not base.exists()


def test_allow_records_reason():
    base = _tmpbase()
    with _Patched(_git=lambda args: "3\t200\tsrc/x.py\n", BASE=base):
        assert DL.main(["--allow", "删掉已废弃的 _buzz_impl 加载壳"]) == 0
    d = json.loads(base.read_text(encoding="utf-8"))
    assert d["allow"][-1]["reason"].startswith("删掉已废弃")
    assert d["allow"][-1]["deleted"] == 200
