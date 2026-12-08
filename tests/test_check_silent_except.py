"""锁住「静默降级」检查：只 print 的 except 必须报，记了 skip 的放行。

两档语义（见 scripts/check_silent_except.py 顶部）：
· 第一档：整个 except 分支只有输出 → 拦（scan_file 返回问题）
· 第二档：吞掉异常后返回空默认值、且没记 skip → 只统计（SWALLOW_EMPTY）
"""
from __future__ import annotations

import tempfile
from pathlib import Path

from scripts import check_silent_except as C


def _scan(text: str):
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "m.py"
        p.write_text(text, encoding="utf-8")
        return C.scan_file(p)


def test_print_only_except_is_flagged():
    got = _scan("try:\n    f()\nexcept Exception as e:\n    print(e)\n")
    assert len(got) == 1
    assert "except 只 print" in got[0][1]


def test_skip_counted_except_is_fine():
    got = _scan(
        "from src import safe as _safe\n"
        "try:\n    f()\nexcept Exception as e:\n    _safe.skip('x', e)\n"
    )
    assert got == []


def test_raise_is_fine_and_noqa_escapes():
    assert _scan("try:\n    f()\nexcept Exception:\n    raise\n") == []
    assert _scan(
        "# noqa: silent-except  -- 时间戳解析失败只影响日志\n"
        "try:\n    f()\nexcept Exception:\n    print('x')\n"
    ) == []


def test_print_plus_empty_return_is_tier_b():
    """print + 返回空值：不拦，但必须进第二档（「格式合法的空值」最阴）。"""
    C.SWALLOW_EMPTY.clear()
    got = _scan(
        "try:\n    f()\nexcept Exception as e:\n"
        "    print(e)\n    return []\n"
    )
    assert got == []
    assert len(C.SWALLOW_EMPTY) == 1
    C.SWALLOW_EMPTY.clear()


def test_bare_empty_return_is_tier_b_too():
    C.SWALLOW_EMPTY.clear()
    assert _scan("try:\n    f()\nexcept Exception:\n    return {}\n") == []
    assert len(C.SWALLOW_EMPTY) == 1
    C.SWALLOW_EMPTY.clear()


def test_skip_inside_clears_tier_b():
    C.SWALLOW_EMPTY.clear()
    got = _scan(
        "from src import safe as _safe\n"
        "try:\n    f()\nexcept Exception as e:\n"
        "    print(e)\n    _safe.skip('x', e)\n    return []\n"
    )
    assert got == [] and C.SWALLOW_EMPTY == []


def test_resident_list_points_at_real_files():
    """常驻名单里的文件必须都在——改了文件名忘了改名单，会让这一档静默失效。"""
    missing = [f for f in C.RESIDENT if not Path(f).exists()]
    assert missing == []


def test_count_resident_matches_scan():
    bad, tier2 = C.count_resident()
    assert bad == 0              # 常驻里不许有「只 print」的 except
    assert tier2 >= 0
