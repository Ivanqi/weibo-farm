"""舆情序列的读写入口：算桶、比基线、落库、看趋势。

用法
----
    python -m scripts.opinion_series                 # 全部议题，看最近一格的 z
    python -m scripts.opinion_series 激女            # 单议题，逐桶明细
    python -m scripts.opinion_series --write         # 把最近 7 天的桶落库（跳过已有）
    python -m scripts.opinion_series --alerts        # 只看报警
    python -m scripts.opinion_series --days 3 --json # 给机器读

落库为什么按桶跳过、不做 upsert
--------------------------------
`opinion` 是时序集合，Mongo 只允许按 metaField 删改，`update_one({"at":…})` 直接报错；
所以「同一桶写第二遍」只能靠先查已有桶再跳过。`--force` 用来覆盖写了坏数据的那一格：
删掉再插（删除也必须带 `meta.topic`）。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1]))

from src import opinion                                     # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri   # noqa: E402


def _db() -> MongoStore:
    return MongoStore(default_uri(), default_db())


def _all_topics(db: MongoStore) -> list[str]:
    try:
        return sorted(db.posts.distinct("topic"))
    except Exception:                                        # noqa: BLE001
        return []


def _dw(s: str) -> int:
    """显示宽度：中文占 2 格。`{:<13}` 数的是字符数，中文列名会和数字错位。"""
    import unicodedata
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in s)


def _lj(s: str, w: int) -> str:
    return s + " " * max(0, w - _dw(s))


def _rj(s: str, w: int) -> str:
    return " " * max(0, w - _dw(s)) + s


def _fmt_z(z: dict, base: dict, field: str) -> str:
    v = z.get(field)
    if v is None:
        return "   -  "
    mark = {"slot": "", "global": "g"}.get(base.get(field, ""), "")
    return ("%+.1f%s" % (v, mark))[:6].rjust(6)


def cmd_table(db: MongoStore, topics: list[str], days: int, bucket: int,
              only_alarm: bool, show_all: bool) -> int:
    rows = []
    for t in topics:
        pts = opinion.collect(db, t, days=days, bucket_min=bucket)
        if not pts:
            continue
        s = opinion.summarize(pts, t)
        # 表上只看最近一格 + 24 小时内的报警数
        last = pts[-1]
        rows.append((s, last, pts))

    if not rows:
        print("opinion 里还没数据 —— 先跑一轮采集： bash 监控.sh once")
        return 0

    if only_alarm:
        rows = [r for r in rows if r[0]["alarms"]]
        if not rows:
            print("最近 %d 天没有超阈值（|z|≥%.1f）的格子。" % (days, opinion.Z_THR))
            return 0

    rows.sort(key=lambda r: (-r[1]["z_peak"], -r[1]["n_posts"]))
    # 表头按**显示宽度**排（中文占 2 格），否则和数字行错位
    print("".join([
        _lj("议题", 13), _lj("最近一格", 12), _rj("帖", 3), _rj("号", 4),
        _rj("新号", 5), _rj("粉中位", 8), _rj("赞中位", 8), _rj("同文", 6),
        _rj("抽象", 6), _rj("负面", 6), _rj("z帖", 6), _rj("z号", 6),
        _rj("z新", 6), "  ", _lj("基线", 7), _rj("24h", 4), _rj("报警", 4),
    ]))
    print("-" * 122)
    for s, last, pts in rows:
        print("{}{:<12}{:>3}{:>4}{:>5}{:>8}{:>8}{:>6}{:>6}{:>6}{}{}{}  {:<5}{:>4}{:>4}".format(
            _lj(s["topic"][:6], 13), last["bucket_at"].strftime("%m-%d %H:%M"),
            last["n_posts"], last["n_uids"], last["n_new_uids"],
            last["followers_median"],
            last["likes_median"] if last["likes_median"] is not None else "-",
            "%.0f%%" % (100 * last["dup_share"]),
            "%.0f%%" % (100 * last["abstract_share"]),
            ("%.0f%%" % (100 * last["neg_share"])) if last["neg_share"] is not None else "-",
            _fmt_z(last["z"], last["base"], "n_posts"),
            _fmt_z(last["z"], last["base"], "n_uids"),
            _fmt_z(last["z"], last["base"], "n_new_uids"),
            last["base"].get("n_posts", "-")[:7],
            s["n_24h"],
            ("%d⚠" % s["alarms"]) if s["alarms"] else "",
        ))
    print("-" * 126)
    print("z 后面的 g = 同格历史不足，退回全局基线（可信度低一档）；"
          "⚠ = |z|≥%.1f 且格内帖数≥%d 且采集无断档；"
          "断档后首次采集需 ≥%d 帖才算报警（断档里可能只是补采积压）。"
          % (opinion.Z_THR, opinion.MIN_POSTS, opinion.GAP_MIN_POSTS))
    print("24h = 最近 24 小时该议题有数据的格数 / 报警格数（格数少=采集还没覆盖到它）。")

    if show_all:
        print()
        for s, last, pts in rows:
            print("== %s（%d 格，报警 %d）==" % (s["topic"], s["n"], s["alarms"]))
            print("   最热 %s %d 帖 · 最异常 %s z=%+.1f · 当前 %s %d 帖"
                  % (s["hot"]["at"], s["hot"]["n_posts"],
                     s["odd"]["at"], s["odd"]["z"],
                     s["last"]["at"], s["last"]["n_posts"]))
    return 0


def cmd_topic(db: MongoStore, topic: str, days: int, bucket: int) -> int:
    pts = opinion.collect(db, topic, days=days, bucket_min=bucket)
    if not pts:
        print("议题 %s 最近 %d 天没有帖。" % (topic, days))
        return 0
    print("议题 %s · %d 格 · 桶宽 %d 分钟 · 报警阈值 |z|≥%.1f"
          % (topic, len(pts), bucket, opinion.Z_THR))
    print("时间窗          帖  号  新号  真新  粉中位  赞中位  同文  截图  抽象  褒  贬 "
          "  z帖   z号   z新  间隔  状态")
    print("-" * 122)
    for p in pts:
        neg = "-" if p["neg_share"] is None else "%.0f%%" % (100 * p["neg_share"])
        pos = "-" if p["pos_share"] is None else "%.0f%%" % (100 * p["pos_share"])
        state = ("⚠断档后异常" if p.get("after_gap") else
                 "⚠补采后异常" if p.get("after_backfill") else
                 "⚠异常" if p["alarm"] else
                 "补采" if p.get("backfill") else
                 "断档" if p["gap"] else "")
        print("{:<14}{:>3}{:>4}{:>5}{:>5}{:>8}{:>8}{:>6}{:>6}{:>6}{:>5}{:>5}{}{}{}{:>6}  {}".format(
            p["bucket_at"].strftime("%m-%d %H:%M"), p["n_posts"], p["n_uids"],
            p["n_new_uids"], p.get("n_fresh") or 0, p["followers_median"],
            p["likes_median"] if p["likes_median"] is not None else "-",
            "%.0f%%" % (100 * p["dup_share"]), "%.0f%%" % (100 * p["shot_share"]),
            "%.0f%%" % (100 * p["abstract_share"]), pos, neg,
            _fmt_z(p["z"], p["base"], "n_posts"),
            _fmt_z(p["z"], p["base"], "n_uids"),
            _fmt_z(p["z"], p["base"], "n_new_uids"),
            ("%d" % p["gap_min"]) if p["gap_min"] is not None else "-",
            state))
    return 0


def cmd_write(db: MongoStore, topics: list[str], days: int, bucket: int,
              force: bool) -> int:
    since = datetime.now(opinion.CST) - timedelta(days=days)
    n_new = n_skip = 0
    for t in topics:
        pts = opinion.collect(db, t, days=days, bucket_min=bucket)
        if not pts:
            continue
        have = db.opinion_buckets(t, since)
        if force and have:
            # 时序集合删除必须按 metaField，否则报
            # 「Cannot perform an update or delete on a time-series collection
            #   when querying on a field that is not the metaField」
            db.db["opinion"].delete_many({"meta.topic": t, "at": {"$gte": since}})
            have = set()
        for p in pts:
            if p["bucket_at"] in have:
                n_skip += 1
                continue
            if db.add_opinion(t, p):
                n_new += 1
    print("落库：新写 %d 格、跳过已有 %d 格（议题 %d 个，回看 %d 天）"
          % (n_new, n_skip, len(topics), days))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="舆情序列：按时间桶算新增 + 基线偏离")
    ap.add_argument("topic", nargs="*", help="议题名（可多个），省略=全部")
    ap.add_argument("--days", type=int, default=opinion.BASE_DAYS)
    ap.add_argument("--bucket", type=int, default=opinion.BUCKET_MIN)
    ap.add_argument("--write", action="store_true", help="把桶落进 monitor.opinion")
    ap.add_argument("--force", action="store_true", help="配合 --write：覆盖已有桶")
    ap.add_argument("--alerts", action="store_true", help="只看报警")
    ap.add_argument("--all", action="store_true", help="表后附每个议题的小结")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    db = _db()
    db._ensure_series()
    topics = a.topic or _all_topics(db)
    if not topics:
        print("库里没有议题。")
        return 0

    if a.write:
        return cmd_write(db, topics, a.days, a.bucket, a.force)

    if a.json:
        out = {}
        for t in topics:
            pts = opinion.collect(db, t, days=a.days, bucket_min=a.bucket)
            out[t] = [{"at": p["bucket_at"].isoformat(), **{k: v for k, v in p.items()
                                                            if k != "bucket_at"}}
                      for p in pts]
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 0

    if len(topics) == 1:
        return cmd_topic(db, topics[0], a.days, a.bucket)
    return cmd_table(db, topics, a.days, a.bucket, a.alerts, a.all)


if __name__ == "__main__":
    raise SystemExit(main())
