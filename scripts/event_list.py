"""事件族时间线视图：`bash mongo.sh ev 厉娜` / `--all`。"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import eventfamily as EF                      # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("key", nargs="?", help="实体键或任一成员词条（如 厉娜 / 厉娜舆论反转）")
    ap.add_argument("--all", action="store_true", help="列出所有事件族")
    ap.add_argument("--days", type=float, default=7.0)
    ap.add_argument("--min-posts", type=int, default=4)
    a = ap.parse_args()
    st = MongoStore(default_uri(), default_db())
    db = st.client["monitor"]
    fams = EF.mine(db, a.days, a.min_posts)
    if a.all or not a.key:
        for k, rows in sorted(fams.items(), key=lambda kv: -len(kv[1]))[:30]:
            print("【%s】%d 个词条 · 首见 %s" % (k, len(rows), EF.fmt_word(min(rows, key=lambda r: r["first"]))[:11]))
        return 0
    rows, k = None, a.key
    if a.key in fams:
        rows = fams[a.key]
    else:
        for k, v in fams.items():
            if any(a.key in r["word"] or r["word"] in a.key for r in v):
                rows, k = v, k
                break
    if not rows:
        print("没有找到事件族：%s" % a.key)
        return 1
    print("事件族【%s】%d 个词条（近 %g 天）" % (k, len(rows), a.days))
    print("-" * 60)
    for r in sorted(rows, key=lambda r: r["first"]):
        print(EF.fmt_word(r))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
