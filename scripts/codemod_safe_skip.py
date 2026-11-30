"""把 src/ 里所有「裸 except: pass/continue」改成「跳过但计数」（R21）。

## 规则

- 只动 `src/**/*.py`（生产库）。`scripts/` 里大量一次性 probe 脚本不在此列，
  它们由 `scripts/except_allowlist.txt` 登记豁免，见 `except_audit --check`。
- `except X:` 后面紧跟的 `pass` / `continue` / `return ...`：
  在它前面插一行 `safe.skip(__file__, e)`，并给 `except` 补 `as e`。
  纯 `return` 不插（返回值本身就是信息，不算静默）。
- 文件没有 `from src import safe` 就补一行 import（顶层，紧跟最后一个顶层 import）。

用法：
    python -m scripts.codemod_safe_skip --dry     # 只看会改哪些
    python -m scripts.codemod_safe_skip           # 真改
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# 常驻/调度链路上的脚本：它们的静默跳过会变成「报表里没有数据」，必须计数。
# 一次性 probe / 标注 / 训练脚本不在表里（见 scripts/except_allowlist.txt）。
RUNTIME = (
    "monitor.py", "cards_watch.py", "words_watch.py", "evidence.py", "evidence_words.py",
    "evidence_buzz.py", "evidence_heat.py", "claim_card.py", "case_card.py", "actor_card.py",
    "domain_card.py", "domain_scan.py", "hot_all.py", "hot_watch.py", "hot_stream.py",
    "cascade_watch.py", "comment_probe.py", "comment_watch.py", "scavenge_domains.py",
    "mature_hot.py", "make_post.py", "post_slot.py", "fill_comments.py", "daily_report.py",
    "threshold_audit.py", "sched.py", "ledger.py", "backfill_outcomes.py", "backfill_rel.py",
    "backfill_followers.py", "young_chain.py", "spam_uids.py", "rejudge.py",
)

# except 子句 + 紧随的第一条语句
RE_EXC = re.compile(
    r"^(?P<ind>[ \t]*)except(?P<excs>[^:\n]*):[ \t]*(?:#[^\n]*)?\n"
    r"(?P<blank>(?:[ \t]*\n)*)"
    r"(?P<stmt>[ \t]*)(?P<body>pass|continue)\b",
    re.M)


def _full(p: Path) -> str:
    return p.relative_to(ROOT).as_posix()


def patch_text(text: str, path: str) -> tuple[str, int]:
    n = 0

    def repl(m: re.Match) -> str:
        nonlocal n
        excs = m.group("excs")
        if " as " in excs:                     # 已经有变量名，直接用
            var = excs.split("as ")[-1].strip()
            new_excs = excs
        else:
            var = "e"
            new_excs = excs + " as e"
        ind = m.group("ind")                   # except 那一行的缩进
        b_ind = m.group("stmt")                # 原语句的缩进
        blank = m.group("blank") or ""
        body = m.group("body")
        n += 1
        return ("%sexcept%s:\n%s%ssafe.skip(__file__, %s)\n%s%s"
                % (ind, new_excs, blank, b_ind, var, b_ind, body))
    out = RE_EXC.sub(repl, text)

    if n and "from src import safe" not in out and "import safe" not in out:
        lines = out.split("\n")
        # 插在最后一个顶层 import 之后
        last = 0
        for i, ln in enumerate(lines[:120]):
            if re.match(r"^(from |import )\S", ln):
                last = i
        lines.insert(last + 1, "from src import safe")
        out = "\n".join(lines)
    return out, n


def main(argv: list[str]) -> int:
    dry = "--dry" in argv
    # 默认只扫 src/；`--runtime` 再带上常驻/调度用的脚本（一次性 probe 不碰）
    only_runtime = "--runtime" in argv
    files = sorted((ROOT / "src").rglob("*.py"))
    if only_runtime:
        files = []
        for name in RUNTIME:
            p = ROOT / "scripts" / name
            if p.exists():
                files.append(p)
    total = 0
    for p in files:
        if p.name == "safe.py":
            continue
        src = p.read_text(encoding="utf-8")
        new, n = patch_text(src, _full(p))
        if not n:
            continue
        total += n
        print("%-52s %d 处" % (_full(p), n))
        if not dry:
            p.write_text(new, encoding="utf-8")
    print("合计 %d 处%s" % (total, "（dry run，未写入）" if dry else "，已写入"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
