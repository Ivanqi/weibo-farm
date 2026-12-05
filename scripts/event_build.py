"""把事件族落成 monitor.events，并打印「与规模无关」的比值分布（定阈值用）。"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import events_store as ES                       # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=7.0)
    ap.add_argument("--top", type=int, default=40)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--stats", action="store_true", help="只打印比值分布")
    ap.add_argument("--alarm", action="store_true", help="只列 R1 命中的族")
    a = ap.parse_args()
    st = MongoStore(default_uri(), default_db())
    db = st.client["monitor"]
    rows = ES.refresh(db, a.days, 4, a.top, write=a.write)
    if a.stats or not a.write:
        print("%-12s %5s %6s %6s %8s %8s %8s" %
              ("事件族", "词条", "帖", "号", "复读占比", "连号占比", "低粉占比"))
        for d in rows:
            print("%-12s %5d %6d %6d %8.2f%% %8.2f%% %8s" % (
                d["key"][:12], d["n_words"], d["n_posts"], d["n_uids"],
                100 * d["repeater_share"], 100 * d["batch_share"],
                "-" if d["low_share"] is None else "%.0f%%" % (100 * d["low_share"])))
        rs = sorted(d["repeater_share"] for d in rows)
        bs = sorted(d["batch_share"] for d in rows)
        if rs:
            def q(v, p):
                return v[min(len(v) - 1, int(p * len(v)))]
            print("\n复读占比 p50 %.2f%% p90 %.2f%% max %.2f%%" %
                  (100 * q(rs, .5), 100 * q(rs, .9), 100 * rs[-1]))
            print("连号占比 p50 %.2f%% p90 %.2f%% max %.2f%%" %
                  (100 * q(bs, .5), 100 * q(bs, .9), 100 * bs[-1]))
    if a.write:
        print("\n已写入 monitor.events：%d 条" % len(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
