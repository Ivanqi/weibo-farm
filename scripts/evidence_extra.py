"""榜单进场 / 内容池分发证据卡（薄 CLI）。计算在 src.evidence.sources.{chart,pool}。"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.evidence import Card                       # noqa: E402
from src.evidence import pipeline as PL               # noqa: E402
from src.evidence.sources import chart, pool         # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri  # noqa: E402


def _chart(db, args) -> int:
    d = chart.chart(db, hours=args.hours)
    ad = len(d.get("land", []) or [])
    real = len(d.get("long", []) or [])
    verdict = "榜单广告位形态" if ad >= 3 else ("榜单真事件" if real >= 10 else "未发现协同")
    scale = "空降 %d · 长尾 %d" % (ad, real)
    card = PL.build("chart", "榜单进场", d, verdict, "窗口 %g 小时 · %s" % (args.hours, scale))
    p = card.write(db)
    print("卡片 → %s · %s" % (p.relative_to(ROOT), scale))
    return 0


def _pool(db, args) -> int:
    d = pool.pool(db, days=args.days, min_uids=args.min_uids)
    groups = d.get("groups", [])
    bots = [g for g in groups if (g.get("n_bots") or 0) >= 2]
    verdict = "商业投放迹象" if bots else ("同模板齐发" if groups else "未发现协同")
    scale = "同稿 %d 组" % len(groups) + ("（含 ≥2 搬运号 %d 组）" % len(bots) if bots else "")
    card = PL.build("pool", "内容池分发", d, verdict, "窗口 %g 天 · %s" % (args.days, scale))
    p = card.write(db)
    print("卡片 → %s · %s" % (p.relative_to(ROOT), scale))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="榜单进场 / 内容池分发证据卡")
    ap.add_argument("--chart", action="store_true")
    ap.add_argument("--pool", action="store_true")
    ap.add_argument("--hours", type=float, default=24.0)
    ap.add_argument("--days", type=float, default=7.0)
    ap.add_argument("--min-uids", type=int, default=3)
    args = ap.parse_args()
    if not (args.chart or args.pool):
        ap.error("至少给一个: --chart / --pool")
    db = MongoStore(default_uri(), default_db()).db
    rc = 0
    if args.chart:
        rc |= _chart(db, args)
    if args.pool:
        rc |= _pool(db, args)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
