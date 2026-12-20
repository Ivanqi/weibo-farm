#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""证据卡体检：找「能一眼看出来的坏文本」，可选就地修。

三类可机读的坏（都是真实事故）：
  1. dict 残片 —— 渲染器把整个字典塞进 f-string（「（对象：{'rep': '…', …}）」），
     2026-12-08 claim 卡「读完能做什么」印出一坨 Python 字典就是这个；
  2. 未闭合表格行 —— Markdown 表格里换行即行结束，正文带换行会把行劈开，
     右侧列整片错位（2026-12-08 actors 那段，9 张卡 15 处）；
  3. 旧渲染器产物 —— 卡尾 `rv` 与当前 `RENDER_VER` 不一致，说明这张卡的文本
     是旧 bug 渲染出来的（渲染修复不能回溯，只能提示）。

用法：
    python -m scripts.card_lint                 # 全库扫描（只报）
    python -m scripts.card_lint --day 20261208  # 单日
    python -m scripts.card_lint --fix           # 就地修 1 与 2（3 只能重跑，见 card_recheck）
"""
from __future__ import annotations

import argparse
import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

RE_DICT = re.compile(r"[（(]对象：(\{.*?\})[）)]")
RE_RV = re.compile(r"<!--\s*rv:(\d+)\s+ba:([0-9a-f]+)\s+args:")


def bad_rows(text: str) -> list[int]:
    """返回未闭合表格行的行号（1 起）。"""
    out: list[int] = []
    for i, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if s.startswith("|") and not s.endswith("|"):
            out.append(i)
    return out


def fix_dict_frag(text: str) -> tuple[str, int]:
    """把「（对象：{'rep': '…'}）」复原成「（对象：…）」。"""
    n = 0

    def sub(m: re.Match) -> str:
        nonlocal n
        try:
            d = ast.literal_eval(m.group(1))
        except (ValueError, SyntaxError):
            return m.group(0)
        if not isinstance(d, dict):
            return m.group(0)
        rep = str(d.get("rep") or d.get("text") or "").replace("\n", " ").strip()
        if not rep:
            return m.group(0)
        n += 1
        return "（对象：%s）" % (rep[:40] + ("…" if len(rep) > 40 else ""))

    return RE_DICT.sub(sub, text), n


def scan(path: Path, fix: bool = False) -> tuple[int, list[str]]:
    from src.evidence.card import RENDER_VER
    from src.evidence.md import fix_tables

    text = path.read_text(encoding="utf-8")
    notes: list[str] = []
    hits = 0

    frags = len(RE_DICT.findall(text))
    rows = bad_rows(text)
    m = RE_RV.search(text)
    stale = bool(m) and int(m.group(1)) != RENDER_VER

    if frags:
        hits += frags
        notes.append("dict 残片 ×%d" % frags)
    if rows:
        hits += len(rows)
        notes.append("未闭合表格行 ×%d（行 %s）"
                     % (len(rows), ",".join(str(r) for r in rows[:6])))
    if stale:
        hits += 1
        notes.append("旧渲染器 rv=%s（当前 %d）" % (m.group(1), RENDER_VER))

    if fix and (frags or rows):
        new, n1 = fix_dict_frag(text)
        new2 = fix_tables(new)
        if new2 != text:
            path.write_text(new2, encoding="utf-8")
            notes.append("已修：dict %d 处、表格 %d 行"
                         % (n1, len(bad_rows(text)) - len(bad_rows(new2))))
    return hits, notes


def prune(days: int) -> int:
    """删掉过期的旁路稿（`.light.md` / `.recheck.md`）。

    它们是复核的临时产物，不是证据：留太久会让人以为「这张卡复核过、结论变了」。
    保留期默认 30 天 —— 够覆盖一次月度回看，又不会在目录里滚雪球。
    """
    import time as _t
    cut = _t.time() - days * 86400
    n, freed = 0, 0
    for p in (ROOT / "article" / "evidence").rglob("*.md"):
        if not (p.name.endswith(".light.md") or p.name.endswith(".recheck.md")):
            continue
        try:
            if p.stat().st_mtime >= cut:
                continue
            freed += p.stat().st_size
            p.unlink()
            n += 1
        except OSError as e:            # 被占用/只读：跳过，不要因为清理失败中断体检
            from src import safe as _safe
            _safe.skip("card_lint.prune", e, path=str(p))
    if n:
        print("清理旁路稿 %d 个（%.1f KB，保留 %d 天）" % (n, freed / 1024.0, days))
    return n


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", help="只扫这一天（如 20261208）")
    ap.add_argument("--fix", action="store_true", help="就地修 dict 残片与未闭合表格")
    ap.add_argument("--limit", type=int, default=0, help="最多报多少张（0=全部）")
    ap.add_argument("--prune", type=int, default=0,
                    help="先删掉 N 天前的 .light.md / .recheck.md（0=不清）")
    a = ap.parse_args()
    if a.prune:
        prune(a.prune)

    base = ROOT / "article" / "evidence"
    if a.day:
        base = base / a.day
    from src.evidence.card import is_claim_lead_report
    cards = sorted(p for p in base.rglob("*.md")
                   if ".recheck" not in p.name and p.name != "index.md"
                   and not is_claim_lead_report(p))
    total_hits, dirty = 0, 0
    for p in cards:
        hits, notes = scan(p, fix=a.fix)
        if not hits:
            continue
        dirty += 1
        total_hits += hits
        print("%s  %s" % (p.relative_to(base).as_posix(), " · ".join(notes)))
        if a.limit and dirty >= a.limit:
            print("…（--limit %d 已到）" % a.limit)
            break
    print("\n扫描 %d 张：有问题 %d 张 · 问题 %d 处%s"
          % (len(cards), dirty, total_hits, "（已 --fix）" if a.fix else ""))
    return 0 if not dirty or a.fix else 1


if __name__ == "__main__":
    raise SystemExit(main())
