"""今天全部 buzz 卡：族行有没有、族内两件事行有没有、与该不该有对不对得上。

为什么要有它：2026-12-13 的静默失败里，判据代码写了、`docs` 写了「已上线」、
单元测试也过，但 `facets()` 在真建卡路径上抛异常被 `safe.skip` 吞掉，
卡上那一行**从来没出现过**。单跑判据通过 ≠ 卡上有。
这个脚本只做一件事：把「卡上实际印了什么」与「判据现在判什么」对一遍。
"""

import argparse
import os
import re
import sys
from pathlib import Path

from src import eventfamily as EF
from src import lexicon as LX
from src import mongo_store as MS
from src.mongo_store import MongoStore, default_db, default_uri

ROOT = Path(__file__).resolve().parent.parent
RE_FAM = re.compile(r"^> 事件族【(?P<key>[^】]+)】（`(?P<fid>f:[0-9a-f]+)`）当时第 \*\*(?P<idx>\d+) / (?P<tot>\d+)\*\*", re.M)
RE_FACET = re.compile(r"^> 族内像\*\*两件事\*\*", re.M)


def cards(day: str) -> list[Path]:
    d = ROOT / "article" / "evidence" / day / "buzz"
    return sorted(d.glob("buzz-*.md")) if d.is_dir() else []


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--day", default="")
    ap.add_argument("--show", type=int, default=12)
    a = ap.parse_args(argv)
    day = a.day or __import__("datetime").datetime.now().strftime("%Y%m%d")
    fs = cards(day)
    if not fs:
        print("这天没有 buzz 卡：%s（不是「都没有族行」）" % day)
        return 0
    has_fam = has_facet = 0
    rows = []
    for p in fs:
        txt = p.read_text(encoding="utf-8", errors="replace")
        m = RE_FAM.search(txt)
        f = bool(RE_FACET.search(txt))
        has_fam += 1 if m else 0
        has_facet += 1 if f else 0
        rows.append((p.name, m.group("key") if m else "", m.group("fid") if m else "", f))
    print("卡 %d 张 · 有族行 %d · 有两件事行 %d" % (len(fs), has_fam, has_facet))

    # 判据现在怎么说（一次 mining，全部族；与卡无关，只看该不该有）
    db = MongoStore(default_uri(), default_db())
    fams = EF.mine(db)
    per = EF._LAST.get("per") or {}
    gram = LX.gram_counts(list((EF._LAST.get("df") or {}).keys()))
    want = {}
    for k, rs in fams.items():
        r = LX.facets([x["word"] for x in rs], per, k, gram)
        if r["ok"]:
            want[k] = r
    print("判据现在判定「族内像两件事」的族 %d 个：%s"
          % (len(want), ", ".join(want) or "（无）"))

    miss = [(n, k) for n, k, _fid, f in rows if k in want and not f]
    stale = [(n, k) for n, k, _fid, f in rows if f and k not in want]
    if miss:
        print("⚠ 该印却没印（卡比判据旧，重出即可）%d 张：" % len(miss))
        for n, k in miss[:a.show]:
            print("   %s ← 族「%s」" % (n, k))
    if stale:
        print("⚠ 印了但判据现在否认（判据变严了 / 样本变了）%d 张：" % len(stale))
        for n, k in stale[:a.show]:
            print("   %s ← 族「%s」" % (n, k))

    # 没有族行的卡分两种，必须分开数（R2）：判据也判不出族（真·孤词条）vs 判得出但卡旧
    in_fam = {w for rs in fams.values() for w in (x["word"] for x in rs)}
    naked = [(n, p) for (n, k, _fid, f), p in zip(rows, fs) if not k]
    orphan = [n for n, _p in naked if _word_of(_p) not in in_fam]
    behind = [n for n, p in naked if _word_of(p) in in_fam]
    print("没有族行 %d 张：其中 %d 张当前也确实没有族（孤词条/未达族规模），%d 张该重出"
          % (len(naked), len(orphan), len(behind)))
    for n in behind[:a.show]:
        print("   该重出：%s" % n)

    if not miss and not stale and not behind:
        print("✓ 卡与判据一致")
    return 1 if (miss or stale or behind) else 0


def _word_of(p: Path) -> str:
    """卡里的对象词条（标题行「对象 **X** · 抓取时刻」）。"""
    try:
        for line in p.read_text(encoding="utf-8", errors="replace").splitlines()[:6]:
            m = re.match(r"对象 \*\*(.+?)\*\*", line)
            if m:
                return m.group(1).strip()
    except OSError:
        pass
    return ""


if __name__ == "__main__":
    sys.exit(main())
