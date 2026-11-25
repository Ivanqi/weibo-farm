"""归因视图：一次「涨」是被谁推上去的。

    python -m scripts.attribute --topic 全女 --latest
    python -m scripts.attribute --topic 全女 --at "2026-11-18 19:30"
    python -m scripts.attribute --topic 全女 --latest --profile   # 顺带查账号画像（有网络请求）
    python -m scripts.attribute --topic 全女 --alarms            # 把最近 7 天所有报警格都归因一遍
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src import attribution as A                                    # noqa: E402
from src import opinion as O                                        # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri     # noqa: E402


def _show(out: dict, profile: bool) -> None:
    print("议题 %s · %s 起 %d 分钟 · %d 条帖 / %d 个号 / %d 条原帖 → %s"
          % (out["topic"], out["at"].strftime("%m-%d %H:%M"), out["minutes"],
             out["n_posts"], out["n_uids"], out["n_seeds"], out["verdict"]))
    for n in out["notes"]:
        print("  · " + n)
    if not out["seeds"]:
        return
    print()
    print("原帖（按本窗口内的转发量）")
    print("  %-18s %4s %4s %5s  %-12s %6s %6s  %s"
          % ("seed", "条", "号", "占比", "作者", "粉", "赞", "正文"))
    for s in out["seeds"]:
        print("  %-18s %4d %4d %4.0f%%  %-12s %6d %6d  %s"
              % (s["mid"], s["n"], s["n_uids"], 100 * s["share"],
                 (s["author_name"] or s["author_uid"])[:12],
                 s["author_followers"], s["likes"],
                 (s["text"] or "").replace("\n", " ")[:34]))
        for a in s["amplifiers"]:
            print("      └ 放大器 %-14s 粉%-6d 转%d条(%.0f%%)"
                  % ((a["name"] or a["uid"])[:14], a["followers"], a["n"], 100 * a["share"]))
    if out["amplifiers"]:
        print()
        print("跨多条原帖的号（≥2 条 seed）")
        for a in out["amplifiers"]:
            print("  %-16s 粉%-6d seed %d 条 · 本窗口 %d 条"
                  % ((a["name"] or a["uid"])[:16], a["followers"], a["seeds"], a["n"]))
    if profile:
        prof = out.get("profiles") or {}
        if prof:
            print()
            print("账号画像（suspicion ≥2.5 可疑 / ≥1.5 偏低）")
            for uid, p in prof.items():
                print("  %-14s 可疑度 %-5s 发博 %-8s 粉丝 %s"
                      % (uid, p.get("suspicion"), p.get("posts"), p.get("followers")))
        elif out.get("profiles_error"):
            print("  画像不可用：%s" % out["profiles_error"])


def main() -> int:
    ap = argparse.ArgumentParser(description="归因：这一格是谁推上去的")
    ap.add_argument("--topic", default="", help="议题名（也给位置参数：why 激女）")
    ap.add_argument("topic_pos", nargs="?", default="", help=argparse.SUPPRESS)
    ap.add_argument("--at", default="", help="CST 桶边界，如 '2026-11-18 19:30'；留空用 --latest")
    ap.add_argument("--latest", action="store_true", help="取该议题最近一个有数据的格")
    ap.add_argument("--alarms", action="store_true", help="归因最近 7 天所有报警格")
    ap.add_argument("--minutes", type=int, default=A.WINDOW_MIN)
    ap.add_argument("--profile", action="store_true", help="查账号画像（会发网络请求）")
    a = ap.parse_args()

    a.topic = a.topic or a.topic_pos
    if not a.topic:
        ap.error("要给议题： bash mongo.sh why 激女 --latest")
    db = MongoStore(default_uri(), default_db())

    if a.alarms:
        pts = O.collect(db, a.topic, days=7)
        alarms = [p for p in pts if p["alarm"]]
        if not alarms:
            print("%s 最近 7 天没有报警格。" % a.topic)
            return 0
        for p in alarms:
            out = A.explain(db, a.topic, p["bucket_at"], a.minutes, a.profile)
            _show(out, a.profile)
            print("-" * 100)
        return 0

    if a.at:
        at = datetime.strptime(a.at.strip(), "%Y-%m-%d %H:%M").replace(tzinfo=O.CST)
    else:
        pts = O.collect(db, a.topic, days=7)
        if not pts:
            print("%s 没有数据。" % a.topic)
            return 0
        at = pts[-1]["bucket_at"]
    out = A.explain(db, a.topic, at, a.minutes, a.profile)
    _show(out, a.profile)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
