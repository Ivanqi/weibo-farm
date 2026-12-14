"""把「相关线索」段（相关词条 + 跨事件账号重合）按当前判据重算并写回卡（零抓取，只查库）。

和 `scripts/family_fill.py` 同一类问题：这一段是在 `buzz.build()` 里算的，
`card_fill --render-only` 只重算影响段 —— 判据/段加上之后，**老卡不会自动有这一段**。
这里算一遍写回卡，章序交给 `buzz.reorder()`（`sections.py` 已把这段登记在 185）。

用法：
    python -m scripts.xevent_fill --day 20261214 --dry
    python -m scripts.xevent_fill --day 20261214
    python -m scripts.xevent_fill --audit --day 20261214   # 只对账，不改文件；有缺就 exit 1
"""

import argparse
import datetime
import re
import sys
from pathlib import Path

from src import eventfamily as EF
from src.evidence import xevent as XE
from src.evidence.sources import buzz as BZ
from scripts.family_fill import _norm
from src.mongo_store import MongoStore, default_db, default_uri

ROOT = Path(__file__).resolve().parent.parent
TITLE = "相关线索"
OLD_TITLES = ("跨事件账号线索",)     # 2026-12-15 改名前的旧标题，重算时一并删掉
RE_OBJ = re.compile(r"对象 \*\*(.+?)\*\*", re.M)
RE_FAM_ID = re.compile(r"^> 事件族【.+?】（`(f:[0-9a-f]+)`）", re.M)


def _ours(line: str) -> bool:
    return line.startswith("## ") and (TITLE in line or any(o in line for o in OLD_TITLES))


def cards(day: str) -> list[Path]:
    d = ROOT / "article" / "evidence" / day / "buzz"
    return sorted(d.glob("buzz-*.md")) if d.is_dir() else []


def has_sec(md: str) -> bool:
    return any(ln.startswith("## ") and TITLE in ln for ln in md.splitlines())


def splice(md: str, block: list[str]) -> str:
    """删掉旧的同名 H2 段，塞入 block，再按登记表重排。"""
    head, blocks = BZ._split_h2(md)
    keep = [b for b in blocks if not _ours(b[0])]
    keep.append(list(block) + [""])
    lines = list(head)
    for b in keep:
        lines.extend(b)
    return BZ.reorder("\n".join(lines) + "\n")


def one(db, path: Path, fams: dict, fid2key: dict, dry: bool) -> int:
    md = path.read_text(encoding="utf-8")
    m = RE_OBJ.search(md)
    word = (m.group(1) if m else path.stem.replace("buzz-", "")).strip()
    mf = RE_FAM_ID.search(md)
    fam_key = fid2key.get(mf.group(1)) if mf else None
    x = XE.clue(db, word, fam_key=fam_key, fams=fams)
    block = XE.section(x).splitlines()
    out = splice(md, block)
    if _norm(out) == _norm(md):
        print("  = %s：已是最新" % path.name)
        return 0
    tag = "（dry）" if dry else ""
    print("  ✓ %s：%s%s（状态 %s，相关 %d，账号 %d）"
          % (path.name, TITLE, tag, x.get("status"),
             len((x.get("related") or {}).get("items") or []),
             len(x.get("items") or [])))
    if not dry:
        path.write_text(out, encoding="utf-8")
    return 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--path", help="单张卡（忽略 --day）")
    ap.add_argument("--day", default=datetime.datetime.now().strftime("%Y%m%d"))
    ap.add_argument("--dry", action="store_true", help="只报会改什么，不写文件")
    ap.add_argument("--audit", action="store_true", help="只对账：多少张卡缺这段")
    a = ap.parse_args(argv)
    paths = [Path(a.path)] if a.path else cards(a.day)
    if not paths:
        print("这天没有 buzz 卡：%s（不是「都没有」）" % a.day)
        return 0
    if a.audit:
        miss = [p for p in paths if not has_sec(p.read_text(encoding="utf-8"))]
        print("卡 %d 张 · 有「%s」段 %d 张 · 缺 %d 张"
              % (len(paths), TITLE, len(paths) - len(miss), len(miss)))
        for p in miss[:10]:
            print("  缺：%s" % p.name)
        return 1 if miss else 0
    db = MongoStore(default_uri(), default_db()).db
    fams = EF.mine(db)
    fid2key = {EF.family_id(k): k for k in fams}
    n = sum(one(db, p, fams, fid2key, a.dry) for p in paths)
    print("共 %d 张卡，改 %d 张%s" % (len(paths), n, "（dry）" if a.dry else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
