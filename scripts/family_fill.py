"""把「事件族」那几行按当前判据重算并写回卡（零抓取，只查库）。

为什么需要它：族行是在 `buzz.build()` 里算的，而 `card_fill --render-only` 只重算影响段，
所以**判据改完后，老卡永远带着旧的族行（或者根本没有）**。2026-12-13 实测：今天 51 张卡里
25 张有族行、9 张该有却没有（卡比判据旧），而它们都只是「族行没重算」，不需要重抓样本。

用法：
    python -m scripts.family_fill --day 20261213        # 今天全部卡
    python -m scripts.family_fill --path article/.../buzz-x.md
    python -m scripts.family_fill --day 20261213 --dry

写回位置与 `buzz.render()` 一致：`## N. 结论` 标题之后（不能放更前面 —— `Card.strip_head()`
会剥掉「第一个 H1 到首个 `## `」之间的全部内容，2026-12-05 踩过）。
"""

import argparse
import datetime
import re
import sys
from pathlib import Path

from src import eventfamily as EF
from src.mongo_store import MongoStore, default_db, default_uri

ROOT = Path(__file__).resolve().parent.parent
RE_H2_CONC = re.compile(r"^##\s+\d+\.\s*结论\s*$")
RE_FAM_LINE = re.compile(
    r"^>\s*(事件族|前情：|本条的连边：|族内像|帖级共现：|事件族：\*\*未建立\*\*)")
UNSET = ("> 事件族：**未建立** —— 库里没有可接的前情词条。可能是这件事只上过一次热搜，"
         "也可能是前情事件没进我们的采集面（我们只看热搜榜 + 16 个议题 + 哨点直搜词）。")


def lines_for(db, word: str) -> list[str]:
    """这个词条当前的族行（含「未建立」那一句）。"""
    try:
        fam = EF.family_of(db, word)
    except Exception as e:                       # noqa: BLE001
        print("  ⚠ 族判据失败：%r" % (e,))
        return []
    if not fam or not fam[0]:
        return [UNSET]
    try:
        return EF.lines(fam, word)
    except Exception as e:                       # noqa: BLE001
        print("  ⚠ 族行生成失败：%r" % (e,))
        return []


def _norm(s: str) -> str:
    """比较用：忽略行尾空白与连续空行（怎么写回都不该因此算「改过」）。"""
    return re.sub(r"\n{3,}", "\n\n", "\n".join(ln.rstrip() for ln in s.splitlines())).strip()


def splice(md: str, new: list[str]) -> tuple[str, bool]:
    """在 `## N. 结论` 后放 new 行（先删掉已有的族行块）。返回 (新文本, 是否改动)。"""
    ls = md.splitlines()
    keep, drop = [], 0
    for ln in ls:
        if RE_FAM_LINE.match(ln.strip()):
            drop += 1
            continue
        keep.append(ln)
    i = next((k for k, ln in enumerate(keep) if RE_H2_CONC.match(ln.strip())), None)
    if i is None:
        return md, False
    # 紧贴标题插（与 `buzz.render()` 的 `A("## N. 结论")` + `A(族行)` 同形）；
    # 跳过原来的空行，否则会插出一个「标题 / 空行 / 族行」的形状，
    # 每次运行都跟卡里已有的块差一行（_norm 也救不回来）。
    rest = keep[i + 1:]
    while rest and not rest[0].strip():
        rest = rest[1:]
    out = keep[:i + 1] + list(new) + [""] + rest
    txt = "\n".join(out).rstrip("\n") + "\n"
    return txt, _norm(txt) != _norm(md)


def one(db, path: Path, dry: bool) -> int:
    md = path.read_text(encoding="utf-8")
    m = re.search(r"对象 \*\*(.+?)\*\*", md)
    word = (m.group(1) if m else path.stem.replace("buzz-", "")).strip()
    new = lines_for(db, word)
    if not new:
        print("  – %s：判据没给出族行（保持原样）" % path.name)
        return 0
    out, changed = splice(md, new)
    if not changed:
        print("  = %s：族行已是最新" % path.name)
        return 0
    tag = "（dry）" if dry else ""
    print("  ✓ %s：族行 %d 行%s ← %s" % (path.name, len(new), tag, new[0][:60]))
    if not dry:
        path.write_text(out, encoding="utf-8")
    return 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--path", help="单张卡")
    g.add_argument("--day", help="某天全部 buzz 卡（YYYYMMDD）")
    ap.add_argument("--dry", action="store_true", help="只报会改什么，不写文件")
    a = ap.parse_args(argv)
    db = MongoStore(default_uri(), default_db())
    if a.path:
        paths = [Path(a.path)]
    else:
        d = ROOT / "article" / "evidence" / (a.day or datetime.datetime.now().strftime("%Y%m%d")) / "buzz"
        paths = sorted(d.glob("buzz-*.md"))
        if not paths:
            print("这天没有 buzz 卡：%s（不是「都不需要改」）" % d)
            return 0
    n = sum(one(db, p, a.dry) for p in paths)
    print("共 %d 张卡，改 %d 张%s" % (len(paths), n, "（dry）" if a.dry else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
