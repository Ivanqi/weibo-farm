"""按判决词回填 `code`（结构化判词），**不重判**。

为什么不跑 `rejudge --all`：那会按今天的口径把 290 行全部重判一遍，属于「改数据」；
而这次要补的只是一个**可推导的字段**——`code_of(verdict)` 是纯函数，判决词没变，
code 就不该变。所以回填而不是重判。

用法：
    python -m scripts.backfill_code            # 只看
    python -m scripts.backfill_code --write    # 写库
"""
from __future__ import annotations

import argparse
import sys

from src.mongo_store import MongoStore, default_db, default_uri


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--line", default="spam", help="检测线（只有 spam 有 code_of 映射）")
    ap.add_argument("--days", type=int, default=0, help="只补最近 N 天的集合（0 = 全部）")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()

    from src.det_spam import code_of

    st = MongoStore(default_uri(), default_db())
    db = st.client[a.line]
    names = sorted(n for n in db.list_collection_names() if n.isdigit())
    if a.days:
        names = names[-a.days:]

    total = miss = filled = blank = 0
    by_code: dict[str, int] = {}
    for name in names:
        coll = db[name]
        for r in coll.find({"module": a.line}, {"verdict": 1, "code": 1}):
            total += 1
            if r.get("code"):
                continue
            miss += 1
            code = code_of(str(r.get("verdict") or ""))
            if not code:
                blank += 1          # 判决词不在映射表里 —— 说明词表漏了一条，要补
                continue
            by_code[code] = by_code.get(code, 0) + 1
            if a.write:
                coll.update_one({"_id": r["_id"]}, {"$set": {"code": code}})
                filled += 1

    print("集合 %d 个 · 判定行 %d · 缺 code %d" % (len(names), total, miss))
    for k, v in sorted(by_code.items(), key=lambda kv: -kv[1]):
        print("  %-16s %d" % (k, v))
    if blank:
        print("  ⚠ 有 %d 行判决词不在 code_of 映射里（词表漏了词，见 scripts 里 code_of）" % blank)
    print(("已写 %d 行" % filled) if a.write else "（未写库，加 --write）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
