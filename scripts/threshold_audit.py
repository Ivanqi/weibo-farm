"""判据体检：看阈值改了之后，每个判据现在报多少、报的是谁。

为什么要有它：阈值和分布是一对——阈值定完不是结束，得看它在**新数据**上的
命中率是不是还落在设计区间（狗哨 3~8%、谣言 5~12%、跨帖号 1~4%）。
偏了就要动，不动就会重演「85% 全命中」那种一个章盖所有数据的状态。

输出三段：
1. 命中率与结论分布（按天，能看到趋势）
2. 今天的报警样本（带 mid，能直接 `bash mongo.sh post <mid>` 点回原文）
3. 级联采样水位（点/帖、相邻间隔中位），对应 `mongo.sh cascade --real` 什么时候值得重跑

用法：
    "$PY" -u -m scripts.threshold_audit            # 近 2 天
    "$PY" -u -m scripts.threshold_audit --days 3 --top 5
"""
from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime, timedelta, timezone

from src.mongo_store import MongoStore, default_db, default_uri

CST = timezone(timedelta(hours=8))
UTC = timezone.utc

# 设计区间（百分比）。超出就给一句提醒，不自动改阈值 —— 改不改人定。
BANDS = {
    "whistle": ("疑似狗哨", 3.0, 8.0),
    "rumor": ("未核实说法", 5.0, 12.0),
    "spam": ("疑似跨帖号协同", 1.0, 4.0),
}


def _days(n: int) -> list[str]:
    today = datetime.now(CST).date()
    return [(today - timedelta(days=i)).strftime("%Y%m%d") for i in range(n - 1, -1, -1)]


def _rows(cli, line: str, day: str, module: str, limit: int = 5000) -> list[dict]:
    coll = cli[line][day]
    return list(coll.find({"module": module},
                          {"at": 1, "topic": 1, "verdict": 1, "score": 1,
                           "mid": 1, "detail": 1}).limit(limit))


def _spread_gap(db, minutes: int = 60) -> tuple[int, int, float | None]:
    """近 N 分钟采到几个点、几帖、相邻间隔中位（分钟）。"""
    import collections

    cut = datetime.now(UTC) - timedelta(minutes=minutes)
    pts: dict[str, list[float]] = collections.defaultdict(list)
    for p in db.client["monitor"]["post_stats"].find({"at": {"$gte": cut}},
                                                     {"meta": 1, "at": 1}):
        mid = str((p.get("meta") or {}).get("mid") or "")
        at = p["at"]
        if at.tzinfo is None:
            at = at.replace(tzinfo=UTC)
        pts[mid].append(at.timestamp())
    gaps = []
    for ts in pts.values():
        ts.sort()
        gaps += [(b - a) / 60 for a, b in zip(ts, ts[1:])]
    gaps.sort()
    med = gaps[len(gaps) // 2] if gaps else None
    return sum(len(v) for v in pts.values()), len(pts), med


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="判据体检")
    ap.add_argument("--days", type=int, default=2)
    ap.add_argument("--top", type=int, default=3, help="每天每个判据列几条报警样本")
    args = ap.parse_args(argv)

    db = MongoStore(default_uri(), default_db())
    cli = db.db.client
    days = _days(args.days)
    alerts: list[str] = []

    for line, (hit_name, lo, hi) in BANDS.items():
        print(f"\n== {line} ==")
        agg_hit = agg_n = 0
        day_rate: list[tuple[str, float]] = []
        for day in days:
            rows = _rows(cli, line, day, line)
            if not rows:
                print(f"  {day}: 没有数据")
                continue
            dist: dict[str, int] = {}
            for r in rows:
                v = r.get("verdict") or "?"
                dist[v] = dist.get(v, 0) + 1
            hit = dist.get(hit_name, 0)
            rate = 100.0 * hit / len(rows)
            # spam 的「命中」必须是判据自己承认的命中。
            # 2026-11-24 的教训：这里原来只重算 cross_signal（跨帖号单项），
            # 而 judge() 已经改成「软信号单独出现不下结论」，于是体检报 11.8%、
            # 判据实际只有 3.9% —— 同一概念两处实现（R4），数字谁都不认。
            # 现在优先用行里存的 detail.alarm（判据写库时算好的），只有老行没有这个
            # 字段时才退回 cross_signal。
            if line == "spam":
                from src import det_spam as SP
                def _spam_hit(r: dict) -> bool:
                    d = r.get("detail") or {}
                    if "alarm" in d:
                        return bool(d.get("alarm"))
                    return SP.cross_signal((d.get("coordination") or {}))[2]
                hit = sum(1 for r in rows if _spam_hit(r))
                rate = 100.0 * hit / len(rows)
                note = "（按 detail.alarm，判据自认）"
            else:
                note = ""
            print(f"  {day}: {len(rows):5d} 行 · {hit_name} {hit:4d} ({rate:5.1f}%){note}"
                  f" · {dict(sorted(dist.items(), key=lambda kv: -kv[1])[:4])}")
            agg_hit += hit
            agg_n += len(rows)
            day_rate.append((day, rate))
            if line == "spam":
                rows = [r for r in rows if _spam_hit(r)]
            tops = sorted([r for r in rows if r.get("verdict") == hit_name],
                          key=lambda r: -(r.get("score") or 0))[:args.top]
            for r in tops:
                det = r.get("detail") or {}
                extra = ""
                if line == "whistle":
                    extra = (f"靶子 {det.get('target_share', 0):.2f} · "
                             f"褒贬 {det.get('neg_ratio', 0):.2f}")
                elif line == "rumor":
                    c0 = (det.get("clusters") or [{}])[0]
                    extra = (f"spread {c0.get('spread')} · cohesion {c0.get('cohesion')}")
                else:
                    co = det.get("coordination") or {}
                    extra = (f"跨帖低粉 {co.get('cross_low_n')}/{co.get('n_seeds')}")
                mids = (r.get("detail") or {}).get("post_mids") or []
                print(f"      · {r.get('topic')}: {extra} · mid {mids[:1]}")
        # 区间按**聚合**判，不按单日：单日样本 16~900 行，波动大（实测同一条规则
        # 11-21 是 7.1%、11-22 是 0.4%），拿单日去卡只会天天报警。
        if agg_n:
            avg = 100.0 * agg_hit / agg_n
            if not lo <= avg <= hi:
                alerts.append(f"{line} {avg:.1f}%（{agg_n} 行）")
                print(f"  合计: {agg_hit}/{agg_n} = {avg:.1f}%  ← 出了设计区间 {lo}~{hi}%")
            else:
                print(f"  合计: {agg_hit}/{agg_n} = {avg:.1f}%  ✓ 落在 {lo}~{hi}% 内")

    total, posts, med = _spread_gap(db)
    print(f"\n== 级联采样（近 60 分钟）==\n  {total} 点 / {posts} 帖 · "
          f"相邻间隔中位 {med:.1f} 分钟" if med else "\n== 级联采样（近 60 分钟）==\n  还没有重复采样")

    # ---- 维度覆盖率：粉丝数缺失率
    # 判据依赖账号属性（低粉/大号），而属性是**外部维度**、采集时只偶然附带。
    # 缺失率上去 = 所有依赖「低粉」的判据都在退化，且退化方向是「把没采到当 0 粉」，
    # 看起来反而像「发现了一批水军」。所以单独盯，超过 10% 补扫。
    from src import vetting as V
    since3 = time.time() - 3 * 86400
    total_p = db.posts.count_documents({"fetched_at": {"$gte": since3}})
    miss_p = db.posts.count_documents({"fetched_at": {"$gte": since3},
                                       "$or": [{"followers": {"$exists": False}},
                                               {"followers": None},
                                               {"followers": 0}]})
    miss_rate = 100.0 * miss_p / max(1, total_p)
    bots = V.known_bots()
    print("\n== 账号维度覆盖（近 3 天）==")
    print("  粉丝数缺失/为 0：%d/%d = %.1f%%%s" % (
        miss_p, total_p, miss_rate,
        "  ← 超过 10%，跑 scripts.backfill_followers 补扫" if miss_rate > 10 else "  ✓"))
    print("  已核验搬运号名单：%d 个（data/vet/bots.json）" % len(bots))
    if miss_rate > 10:
        alerts.append("粉丝缺失率 %.1f%% > 10%%" % miss_rate)

    if alerts:
        print("\n提醒：" + "；".join(alerts) + " —— 命中率偏了，看上面样本决定动不动阈值")
    else:
        print("\n三个判据都在设计区间内")
    return 0


if __name__ == "__main__":
    sys.exit(main())
