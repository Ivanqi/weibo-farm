"""perf_report 的解析测试（不依赖真实日志）。

这段代码的价值全在「从一行日志里抠出耗时与等待」，抠错了整个复盘就错，
所以用假日志钉住它。
"""
from __future__ import annotations

import tempfile
from pathlib import Path

from scripts import perf_report as PR


def _mk(lines: list[str]) -> Path:
    d = Path(tempfile.mkdtemp()) / "logs" / "monitor" / "20261125"
    d.mkdir(parents=True)
    f = d / "round-0001-1010.log"
    f.write_text("\n".join(lines), encoding="utf-8")
    return f


def test_parses_duration_and_wait():
    f = _mk([
        "[10:10:01] 抓取 6 个议题 × 2 页（并发 4）",
        "[10:10:02] 本轮议题 6/16：GHG、全女、全职妈妈、卫生巾、同性恋、大女主",
        "[10:28:39] 本轮完成 · 抓 167 · 检测 900 · 命中 80 · 证据卡 2 · 1157 s"
        " · 请求累计 167 · 配额等 812s/58 次",
    ])
    old = PR.glob.glob
    try:
        PR.glob.glob = lambda pat: [str(f)]          # type: ignore[assignment]
        rs = PR.rounds(3)
    finally:
        PR.glob.glob = old                          # type: ignore[assignment]
    assert len(rs) == 1
    r = rs[0]
    assert r["dur"] == 1157
    assert r["wait"] == 812.0
    assert r["calls"] == 58
    assert r["topics"] == 6
    assert r["fetch"] == 167


def test_missing_wait_field_is_none():
    # 旧日志没有「配额等」字段：必须容忍，不能把 dur 当成 wait
    f = _mk([
        "[10:10:01] 抓取 6 个议题 × 2 页",
        "[10:28:39] 本轮完成 · 抓 100 · 检测 500 · 命中 40 · 证据卡 0 · 900 s · 请求累计 100",
    ])
    old = PR.glob.glob
    try:
        PR.glob.glob = lambda pat: [str(f)]          # type: ignore[assignment]
        rs = PR.rounds(3)
    finally:
        PR.glob.glob = old                          # type: ignore[assignment]
    assert rs and rs[0]["dur"] == 900
    assert rs[0]["wait"] is None
    assert rs[0]["topics"] is None


def test_ignores_incomplete_round():
    # 被强杀的那一轮没有「本轮完成」行 —— 不能进统计，否则中位耗时会偏小
    f = _mk(["[10:10:01] 抓取 6 个议题 × 2 页（并发 4）", "[10:12:00] 留学生: 收 3 条"])
    old = PR.glob.glob
    try:
        PR.glob.glob = lambda pat: [str(f)]          # type: ignore[assignment]
        rs = PR.rounds(3)
    finally:
        PR.glob.glob = old                          # type: ignore[assignment]
    assert rs == []
