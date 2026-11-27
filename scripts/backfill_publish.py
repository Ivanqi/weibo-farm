"""回填二创微博的发布效果（24h 后的赞/评/转 + 涨粉）。

用法：
    bash article.sh outcome            # 回填到期的，并出表
    bash article.sh outcome --report   # 只看表
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.antiban import AccountStore                        # noqa: E402
from src.config import load                                 # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri  # noqa: E402
from src.session import Session                             # noqa: E402


def _db():
    return MongoStore(default_uri(), default_db()).db


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="回填二创微博发布效果")
    ap.add_argument("--min-age-h", type=float, default=24.0)
    ap.add_argument("--days", type=float, default=7.0)
    ap.add_argument("--limit", type=int, default=12)
    ap.add_argument("--report", action="store_true", help="只出表，不回填")
    ap.add_argument("--report-days", type=float, default=14.0)
    args = ap.parse_args(argv)

    db = _db()
    from src import publish_outcomes as PO

    if args.report:
        print(PO.report(db, args.report_days))
        return 0

    rows = PO.pending(db, args.min_age_h, args.days)
    if not rows:
        print("没有到期待回填的（发布 24 小时后再来）")
        print()
        print(PO.report(db, args.report_days))
        return 0

    cfg = load()
    store = AccountStore(cfg.path(cfg.get("storage.accounts_file")))
    acts = [a for a in store.active() if a.act]
    if not acts:
        print("没有可用账号")
        return 1
    st = max(acts, key=lambda a: a.health)
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()

    from src.evidence import demog as DG
    fans_now = None
    try:
        p = DG.profile(sess.get_json, st.uid)
        fans_now = int((p or {}).get("followers") or 0) or None
    except Exception as e:  # noqa: BLE001
        print(f"（粉丝数没取到：{type(e).__name__}，涨粉列留空）")

    got = PO.run(db, sess.get_json, args.min_age_h, args.days, args.limit, fans_now)
    for m in got:
        print(f"√ {m['_id']} · 赞 {m['likes']} 评 {m['comments']} 转 {m['reposts']}"
              f" · 涨粉 {m['fans_delta']} · {m['topic']}")
    print()
    print(PO.report(db, args.report_days))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
