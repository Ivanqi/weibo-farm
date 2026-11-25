"""热搜日结：一天里哪些词真的「涨」过，哪些是买榜。

## 为什么需要日结

`hot_watch` 每 5 分钟拍一张快照，一天几百张 —— 人看不过来。
日结只回答一个问题：**今天有哪些词的榜面轨迹不正常**。

判据（用榜面轨迹，不需要热度数字）：

    空降    首次出现就在前 10        → 外部推力最明显的形态
    飙升    单次间隔内上升 ≥10 位     → 短时推力
    长尾    上榜 ≥10 次且排名稳定    → 自然发酵（真事件）

品牌/商业词的识别：措辞里有「发布会 / 上市 / 官宣 / 代言 / 联名 / 新品 /
战略 / 声量…」，这类空降前 10 基本是买榜（行业常规操作，不是水军，但值得记）。

    python -m scripts.hot_digest            # 今天
    python -m scripts.hot_digest --days 3   # 近三天
"""
from __future__ import annotations

import argparse
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.mongo_store import MongoStore, default_db, default_uri   # noqa: E402

COMMERCIAL = ("发布会", "上市", "官宣", "代言", "联名", "新品", "战略", "声量",
              "品牌", "概念车", "预售", "开售", "大促", "直播间", "新品上市",
              "续航", "增程", "旗舰", "联欢", "官微")


def _is_commercial(word: str) -> bool:
    return any(w in word for w in COMMERCIAL)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=1)
    ap.add_argument("--top", type=int, default=12)
    ap.add_argument("--opinion-hours", type=int, default=24,
                    help="舆情异常回看小时数（默认 24；补看前几天的用 72）")
    a = ap.parse_args()

    db = MongoStore(default_uri(), default_db())
    coll = db.db["hot_items"]
    since = time.time() - a.days * 86400
    rows = list(coll.find({"ts": {"$gte": since}}, {"_id": 0, "ts": 1, "word": 1, "rank": 1}))
    if not rows:
        print("没有快照数据（daemon 没跑？）")
        return 1
    snaps = sorted({r["ts"] for r in rows})
    print("热搜日结 · 近 %d 天 · %d 张快照 · %d 条记录"
          % (a.days, len(snaps), len(rows)))
    if len(snaps) >= 2:
        gaps = [b - a2 for a2, b in zip(snaps, snaps[1:])]
        gaps.sort()
        print("快照间隔中位 %.0f 秒（%d 分钟）" % (gaps[len(gaps) // 2],
                                                gaps[len(gaps) // 2] / 60))

    traj: dict[str, list[tuple[float, int]]] = defaultdict(list)
    for r in rows:
        traj[r["word"]].append((r["ts"], r["rank"]))
    stats = []
    for w, pts in traj.items():
        pts.sort()
        first_ts, first_rank = pts[0]
        best = min(p for _, p in pts)
        worst = max(p for _, p in pts)
        # 单次最大上升
        jump = 0
        for (t1, r1), (t2, r2) in zip(pts, pts[1:]):
            jump = max(jump, r1 - r2)
        stats.append({"word": w, "n": len(pts), "first": first_rank, "best": best,
                      "worst": worst, "jump": jump, "commercial": _is_commercial(w)})

    print()
    print("① 空降前 10（首次出现就在前 10 = 外部推力最明显）")
    air = [s for s in stats if s["first"] <= 10]
    for s in sorted(air, key=lambda x: x["first"])[:a.top]:
        tag = "  【商业】" if s["commercial"] else ""
        print("   第%-3d %-30s 上榜 %-3d 次 · 最好 %-3d 最差 %-3d%s"
              % (s["first"], s["word"][:30], s["n"], s["best"], s["worst"], tag))
    if not air:
        print("   （无）")

    print()
    print("② 短时飙升（单次间隔内上升 ≥10 位）")
    up = [s for s in stats if s["jump"] >= 10 and s["first"] > 10]
    for s in sorted(up, key=lambda x: -x["jump"])[:a.top]:
        tag = "  【商业】" if s["commercial"] else ""
        print("   ↑%-3d位 %-30s 上榜 %-3d 次 · 第 %d → %d%s"
              % (s["jump"], s["word"][:30], s["n"], s["first"], s["best"], tag))
    if not up:
        print("   （无）")

    print()
    print("③ 长尾（上榜 ≥10 次 = 陪了我们一整段时间，像真事件）")
    long_tail = [s for s in stats if s["n"] >= 10]
    for s in sorted(long_tail, key=lambda x: -x["n"])[:a.top]:
        print("   %-3d 次 %-30s 最好第 %-3d" % (s["n"], s["word"][:30], s["best"]))
    if not long_tail:
        print("   （无）")

    n_brand = sum(1 for s in stats if s["commercial"] and s["first"] <= 10)
    print()
    print("小结：空降前 10 共 %d 条，其中商业/品牌类 %d 条（%.0f%%）"
          % (len(air), n_brand, 100 * n_brand / max(1, len(air))))

    # ④ 议题舆情异常：热搜是「榜面」，这里是「我们自己盯的 16 个议题」
    # 两边看的是不同的东西 —— 一个议题可能从没上过热搜，却在某个小圈子里被搬运。
    try:
        print()
        _opinion_section(db, a.top, a.opinion_hours)
    except Exception as e:                        # noqa: BLE001
        print()
        print("④ 议题舆情异常：取数失败 %s: %s" % (type(e).__name__, e))
    return 0


def _opinion_section(db, top: int, hours: int = 24) -> None:
    """近 24 小时的舆情报警 + 归因。没有报警就明说没有（别让人以为没跑）。"""
    from src import attribution as AT
    from src import opinion as OP
    from src.opinion import CST
    from datetime import datetime, timedelta

    since = datetime.now(CST) - timedelta(hours=hours)
    rows = list(db.db["opinion"].find(
        {"at": {"$gte": since}}, {"at": 1, "meta": 1, "n_posts": 1, "n_uids": 1,
                                  "z_peak": 1, "alarm": 1, "after_gap": 1,
                                  "after_backfill": 1, "stale_share": 1}))
    alarms = [r for r in rows if r.get("alarm")]
    print("④ 议题舆情异常（近 %d 小时 · %d 格有数据 · %d 格报警）"
          % (hours, len(rows), len(alarms)))
    if not alarms:
        print("   （无）—— 不是没跑，是这一格没偏离自身基线")
        return
    for r in sorted(alarms, key=lambda x: -(x.get("z_peak") or 0))[:top]:
        at = r["at"]
        if getattr(at, "tzinfo", None) is None:
            at = at.replace(tzinfo=__import__("datetime").timezone.utc).astimezone(CST)
        tag = "断档后" if r.get("after_gap") else ("补采" if r.get("after_backfill") else "")
        print("   %s · %s · %d 帖/%d 号 · z=%.1f %s"
              % (r["meta"]["topic"], at.strftime("%m-%d %H:%M"),
                 r["n_posts"], r["n_uids"], r.get("z_peak") or 0, tag))
        out = AT.explain(db, r["meta"]["topic"], at)
        if out.get("seeds"):
            s0 = out["seeds"][0]
            amp = s0["amplifiers"][0] if s0["amplifiers"] else None
            print("      └ %s · top1 %s 占 %.0f%%（%s）%s"
                  % (out["verdict"], s0["mid"], 100 * s0["share"],
                     (s0["author_name"] or s0["author_uid"])[:12],
                     ("· 放大器 %s 转%d条" % ((amp["name"] or amp["uid"])[:12], amp["n"]))
                     if amp else ""))


if __name__ == "__main__":
    raise SystemExit(main())
