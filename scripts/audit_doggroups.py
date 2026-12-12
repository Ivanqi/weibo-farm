"""狗哨词表的留存率自证：每组「命中多少 · 剔掉多少 · 为什么剔」。

R31 要求任何筛选分支都打印「看过多少 / 留下多少 / 为什么没留下」。词表也是筛选：
`main` 命中 100 条、`ctx` 挡掉 90 条，跟「这个词没人提」在日志里长得一模一样。
这个脚本把三档计数摆出来，先看数再改词表（R5：阈值/词表先有分布）。

用法：
    python -m scripts.audit_doggroups                 # 近 21 天
    python -m scripts.audit_doggroups --days 7
    python -m scripts.audit_doggroups --group 精日 --show 10
    python -m scripts.audit_doggroups --words 精日 美分 --show 5   # 只验未入库的词
"""
from __future__ import annotations

import argparse
import datetime as dt
from collections import Counter

from src import dogwhistle as D
from src.mongo_store import MongoStore, as_db, default_db, default_uri

COLLS = ("posts", "hot_posts")


def _load(days: int, cap_per_coll: int = 400_000) -> list[str]:
    db = as_db(MongoStore(default_uri(), default_db()))
    cut = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)).timestamp()
    seen: set[str] = set()
    out: list[str] = []
    for c in COLLS:
        for r in db.client["monitor"][c].find({"ts": {"$gte": cut}},
                                              {"mid": 1, "text": 1}).limit(cap_per_coll):
            m = str(r.get("mid") or "")
            t = r.get("text") or ""
            if not m or m in seen or not t:
                continue
            seen.add(m)
            out.append(t)
    return out


def audit(texts: list[str], groups: list[str], show: int = 3) -> int:
    print("样本：%d 帖（近 %s 天）" % (len(texts), "?"))
    print()
    print("| 组 | 主词命中 | 语境不到位 | 坏词剔除 | 留下 | 留存率 |")
    print("|---|---|---|---|---|---|")
    detail: dict[str, list[str]] = {}
    for g in groups:
        rec: Counter = Counter()
        hits: list[str] = []
        for t in texts:
            r = D.match(t, g)
            if not r:
                continue
            if r == "hit":
                rec["hit"] += 1
                if len(hits) < show:
                    hits.append(t)
            else:
                rec[r] += 1
        tot = sum(rec.values())
        keep = rec["hit"]
        rate = ("%.1f%%" % (100.0 * keep / tot)) if tot else "—"
        print("| %s | %d | %d | %d | %d | %s |"
              % (g, tot, rec["noctx"], rec["bad"], keep, rate))
        detail[g] = hits
    print()
    for g in groups:
        print("── %s 样例" % g)
        if not detail[g]:
            print("   （0 条留下 —— 这是真实的 0，不是没测：上面「主词命中」列不为 0 就是被 ctx/bad 挡掉了）")
        for t in detail[g]:
            print("   ·", t[:110].replace("\n", " "))
        print()
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=21)
    ap.add_argument("--group", default="", help="只跑这一组")
    ap.add_argument("--show", type=int, default=3)
    ap.add_argument("--words", nargs="*", default=[], help="临时验几个词（不入词表）")
    a = ap.parse_args()
    texts = _load(a.days)
    if a.words:
        print("临时词（不入词表，只数出现次数）：")
        for w in a.words:
            n = sum(1 for t in texts if w in t)
            print("  %-6s %d 帖" % (w, n))
        print()
    groups = [a.group] if a.group else list(D.GROUPS)
    return audit(texts, groups, show=a.show)


if __name__ == "__main__":
    raise SystemExit(main())
