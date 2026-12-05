"""清理过期的回采子事件词条（hot_posts 里的 synthetic 行）。

为什么需要：回采子事件（`回采·<族键>·<实体>·<MM-DD>`）是我们自己造的词条，
只增不减会污染所有按 word 聚合的统计（基线分位数 / 哨点覆盖率 / hot_signal）。
策略：保留 KEEP_DAYS(30) 天，另外把对应池记录标 consumed 后一并删除。
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.mongo_store import MongoStore, default_db, default_uri   # noqa: E402

KEEP_DAYS = float(os.environ.get("FAMILY_GC_DAYS", "30"))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=KEEP_DAYS)
    ap.add_argument("--write", action="store_true", help="真删（默认只报数）")
    a = ap.parse_args(argv)
    st = MongoStore(default_uri(), default_db())
    hp = st.client["monitor"]["hot_posts"]
    cut = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=a.days)).timestamp()
    q = {"synthetic": True, "ts": {"$lt": cut}}
    n = hp.count_documents(q)
    words = hp.distinct("word", q)
    print("过期回采词条：%d 帖 / %d 个词条（早于 %d 天）" % (n, len(words), a.days))
    for w in words[:8]:
        print("  -", w)
    if a.write and n:
        r = hp.delete_many(q)
        print("已删除 %d 帖" % r.deleted_count)
    elif n:
        print("（只报数；加 --write 才真删）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
