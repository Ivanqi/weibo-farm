"""把「因果账本」按当前判据从卡尾快照重算并写回卡（零抓取，只查库）。

因果账本是在 `buzz.build()` 里算的（`src/causal.py::ledger` + `lines`）。
`card_fill` 走卡尾快照快路时只重算影响段 —— 抽取判据一改，老卡上那段不会跟着变
（2026-12-15 修掉「连接词不是因果」的误判后，20261214 的卡上仍印着那句被污染的话）。

本脚本读卡尾快照，用 `causal.ledger(rows, db=None, word=…)` 重算本样本，
再把 `pool_get(db, word)` 的历史计数并进来（**只读池**，不 `pool_add`，
否则每跑一次都会把池里的 n 再 +1），渲染成 `causal.lines()` 的若干行，
替换卡里 `### 因果账本` 到下一节之间的文本。幂等：同一份快照算两遍不会改文件。

用法：
    python -m scripts.causal_fill --day 20261214 --dry
    python -m scripts.causal_fill --day 20261214
    python -m scripts.causal_fill --audit --day 20261214   # 只对账，不改文件；有缺 exit 1
"""

import argparse
import datetime
import re
import sys
from pathlib import Path

from src import causal as CL
from src.evidence import snapshot as SN
from src.mongo_store import MongoStore, default_db, default_uri
from scripts.family_fill import _norm

ROOT = Path(__file__).resolve().parent.parent
HEAD = "### 因果账本"
RE_OBJ = re.compile(r"对象 \*\*(.+?)\*\*", re.M)


def cards(day: str) -> list[Path]:
    d = ROOT / "article" / "evidence" / day / "buzz"
    return sorted(d.glob("buzz-*.md")) if d.is_dir() else []


def _bounds(lines: list[str]) -> tuple[int, int] | None:
    """`### 因果账本` 那一行起，到下一个 `> **一句话**` / `## ` / `### ` 之前。"""
    start = next((i for i, ln in enumerate(lines) if ln.startswith(HEAD)), None)
    if start is None:
        return None
    end = len(lines)
    for j in range(start + 1, len(lines)):
        ln = lines[j]
        if ln.startswith("## ") or ln.startswith("### ") or ln.startswith("> **一句话**"):
            end = j
            break
    return start, end


def splice(md: str, block: list[str]) -> str | None:
    """把新账本块换进去；卡里没有账本段时返回 None（不硬插）。"""
    lines = md.splitlines()
    b = _bounds(lines)
    if b is None:
        return None
    start, end = b
    out = lines[:start] + list(block) + [""] + lines[end:]
    return "\n".join(out).rstrip("\n") + "\n"


def build_block(db, md: str, path: Path) -> tuple[list[str] | None, str]:
    snap = SN.load(md)
    if not snap or not snap.get("rows"):
        return None, "没快照"
    rows = snap["rows"]
    word = str(snap.get("word") or "").strip()
    if not word:
        m = RE_OBJ.search(md)
        word = (m.group(1) if m else path.stem.replace("buzz-", "")).strip()
    led = CL.ledger(rows, limit=400, db=None, word=word)
    pool = CL.pool_get(db, word)
    if pool:
        led["families"] = CL.merge_pool(led.get("families") or [], pool)
    return CL.lines(led), ""


def one(db, path: Path, dry: bool) -> int:
    md = path.read_text(encoding="utf-8")
    block, why = build_block(db, md, path)
    if not block:
        print("  - %s：%s" % (path.name, why or "账本为空"))
        return 0
    out = splice(md, block)
    if out is None:
        print("  - %s：卡里没有因果账本段" % path.name)
        return 0
    if _norm(out) == _norm(md):
        print("  = %s：已是最新" % path.name)
        return 0
    print("  ✓ %s：因果账本%s" % (path.name, "（dry）" if dry else ""))
    if not dry:
        path.write_text(out, encoding="utf-8")
    return 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--path", help="单张卡（忽略 --day）")
    ap.add_argument("--day", default=datetime.datetime.now().strftime("%Y%m%d"))
    ap.add_argument("--dry", action="store_true", help="只报会改什么，不写文件")
    ap.add_argument("--audit", action="store_true", help="只对账：多少张卡与当前判据不一致")
    a = ap.parse_args(argv)
    paths = [Path(a.path)] if a.path else cards(a.day)
    if not paths:
        print("这天没有 buzz 卡：%s（不是「都没有」）" % a.day)
        return 0
    db = MongoStore(default_uri(), default_db()).db
    if a.audit:
        diff, nohead = [], 0
        for p in paths:
            md = p.read_text(encoding="utf-8")
            block, why = build_block(db, md, p)
            if not block:
                nohead += 1
                continue
            out = splice(md, block)
            if out is None:
                nohead += 1
            elif _norm(out) != _norm(md):
                diff.append(p)
        print("卡 %d 张 · 账本与当前判据一致 %d 张 · 该重出 %d 张 · 没有账本段/没快照 %d 张"
              % (len(paths), len(paths) - len(diff) - nohead, len(diff), nohead))
        for p in diff[:10]:
            print("  该重出：%s" % p.name)
        return 1 if diff else 0
    n = sum(one(db, p, a.dry) for p in paths)
    print("共 %d 张卡，改 %d 张%s" % (len(paths), n, "（dry）" if a.dry else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
