"""看 `promo` 检测器最近写的行（推广占比）。

用法：
    bash mongo.sh promo            # 最近 12 条，按天倒序
    bash mongo.sh promo 30         # 最近 30 条
    bash mongo.sh promo --hit      # 只看判「有推广痕迹」的

为什么单独一个视图：`promo` 的判定是**议题级占比**，`mongo.sh hits` 那种按
模块列行的视图会把 ratio 藏进 detail 里；这里直接把它摊开，用来回答
「今天哪几个议题的广告成分最重」。
"""

from __future__ import annotations

import sys

from src.mongo_store import MongoStore, default_db, default_uri, line_of


def main(argv: list[str]) -> int:
    n = 12
    only_hit = False
    for a in argv:
        if a == "--hit":
            only_hit = True
        elif a.isdigit():
            n = int(a)
    st = MongoStore(default_uri(), default_db())
    db = st.client[line_of("spam")]
    names = sorted([c for c in db.list_collection_names() if c.isdigit()], reverse=True)
    rows: list[dict] = []
    for name in names:
        q = {"module": "promo"}
        if only_hit:
            q["hit"] = True
        for r in db[name].find(q).sort("at", -1).limit(n):
            r["_day"] = name
            rows.append(r)
        if len(rows) >= n:
            break
    if not rows:
        print("还没有 promo 判定（monitor 跑一轮后才有）")
        return 0
    print("%-10s %-16s %8s %8s %7s  %s" % ("日", "议题", "占比", "推广帖", "帖数", "结论"))
    for r in rows[:n]:
        d = r.get("detail") or {}
        print("%-10s %-16s %8.3f %8s %7s  %s" % (
            r.get("_day", "")[:8], (r.get("topic") or "")[:16],
            float(r.get("score") or 0), d.get("n_promo", "-"), d.get("n", "-"),
            r.get("verdict") or ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
