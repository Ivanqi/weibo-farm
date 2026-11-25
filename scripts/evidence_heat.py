"""把舆情热度报警（`monitor.opinion`）做成证据卡。

```bash
"$PY" -m scripts.evidence_heat --hours 24            # 列出近 24 小时的报警格
"$PY" -m scripts.evidence_heat --hours 24 --write    # 逐格出卡到 article/evidence/<day>/
"$PY" -m scripts.evidence_heat --topic 大女主 --hours 24 --write --limit 2
```

为什么不并进 monitor：一轮里 16 个议题可能同时有多格报警（11-24 是 17 格），
全出卡会把 `article/evidence/` 变成流水账；这里按需出、也可以只出 z 最高的几格。
"""
import os as _os
_os.environ.setdefault("WF_LANE", "card")   # 证据卡补料：单独车道，见 src/ratelimit.py
from __future__ import annotations

import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from src.evidence import heat as HT            # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="舆情热度报警 → 证据卡")
    ap.add_argument("--hours", type=float, default=24.0)
    ap.add_argument("--min-z", type=float, default=2.5)
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--topic", default="")
    ap.add_argument("--write", action="store_true", help="落卡到 article/evidence/<day>/")
    ap.add_argument("--no-attr", action="store_true", help="跳过归因（快，但没有来源段）")
    a = ap.parse_args(argv)

    store = MongoStore(default_uri(), default_db())
    db = store.db
    rows = HT.alarms(db, hours=a.hours, min_z=a.min_z, limit=a.limit * 3)
    if a.topic:
        rows = [r for r in rows if r["topic"] == a.topic]
    rows = rows[:a.limit]
    if not rows:
        print(f"近 {a.hours:.0f} 小时没有报警格（z ≥ {a.min_z}）。不是故障：这一格没偏离自身基线。")
        return 0

    if not a.write:
        print(f"{'议题':<10} {'时间':<12} {'帖':>4} {'号':>4} {'z':>7} {'真新':>5} {'补采':>6}  标记")
        for r in rows:
            at = r["at"].strftime("%m-%d %H:%M") if r["at"] else "?"
            mark = ("断档后 " if r["after_gap"] else "") + ("补采后" if r["after_backfill"] else "")
            stale = "-" if r["stale_share"] is None else f"{r['stale_share'] * 100:.0f}%"
            print(f"{r['topic']:<10} {at:<12} {r['n_posts']:>4} {r['n_uids']:>4} "
                  f"{r['z']:>+7.1f} {r['n_fresh']:>5} {stale:>6}  {mark}")
        print(f"\n共 {len(rows)} 格；加 --write 出卡")
        return 0

    n = 0
    for r in rows:
        card = HT.one(db, r, with_attr=not a.no_attr)
        p = card.write(db)
        state = "未变" if card.unchanged else f"rev {card.rev}"
        print(f"{card.subject:<22} {card.verdict:<16} {state:<8} {p}")
        n += 0 if card.unchanged else 1
    print(f"完成 · 新写/更新 {n} 张 · 未变 {len(rows) - n} 张")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
