"""议题判定证据卡（薄 CLI）。

判定在 `src.det_spam`、卡片装配在 `src.evidence.subject`，外壳/哈希/索引在 `src.evidence.Card`。

    python -m scripts.evidence --topic 彩礼 --latest 1
    python -m scripts.evidence --day 20261123 --topic 彩礼
    python -m scripts.evidence --alarms --days 2
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import evidence as E                                  # noqa: E402
from src.evidence import Card                                  # noqa: E402
from src.evidence import pipeline as PL                        # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri  # noqa: E402


def _days(c: MongoStore, module: str) -> list[str]:
    return sorted([x for x in c.client[module].list_collection_names() if x.isdigit()],
                  reverse=True)


def _rows(c: MongoStore, module: str, days: int, topic: str = "") -> list[dict]:
    out = []
    for day in _days(c, module)[:max(1, days)]:
        q = {"module": module}
        if topic:
            q["topic"] = topic
        for r in c.client[module][day].find(q, {"topic": 1, "score": 1, "verdict": 1,
                                                "hit": 1, "detail": 1, "at": 1}):
            d = r.get("detail") or {}
            if isinstance(d, str):
                try:
                    d = json.loads(d)
                except ValueError:
                    d = {}
            out.append({
                "day": day, "topic": r.get("topic") or "", "module": module,
                "score": float(r.get("score") or 0.0), "verdict": r.get("verdict") or "",
                "alarm": bool(d.get("alarm")), "hit": bool(r.get("hit")),
            })
    out.sort(key=lambda x: -x["score"])
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="生成议题判定证据卡")
    ap.add_argument("--day", help="检测日，如 20261123")
    ap.add_argument("--topic", help="议题；给了 --topic 又没给 --day 时，取最近一个有此议题的检测日")
    ap.add_argument("--module", default="spam")
    ap.add_argument("--latest", type=int, default=0, help="分最高的 N 条")
    ap.add_argument("--alarms", action="store_true", help="所有报警格")
    ap.add_argument("--days", type=int, default=3, help="在最近几个检测日里找（默认 3）")
    ap.add_argument("--no-write", action="store_true")
    ap.add_argument("--prof", type=int, default=0,
                    help="逐个核验批次号主页（性别/年龄/属地/注册日），0=只读缓存")
    args = ap.parse_args()

    c = MongoStore(default_uri(), default_db())
    todo: list[tuple[str, str]] = []
    if args.topic:
        if args.day:
            todo = [(args.day, args.topic)]
        else:
            rows = _rows(c, args.module, args.days, topic=args.topic)
            todo = [(rows[0]["day"], args.topic)] if rows else []
            if not todo:
                print("最近 %d 个检测日里没有「%s」的判定行" % (args.days, args.topic))
                return 1
    else:
        rows = _rows(c, args.module, args.days)
        if args.alarms:
            rows = [r for r in rows if r["alarm"]]
        if args.latest:
            rows = rows[:args.latest]
        todo = [(r["day"], r["topic"]) for r in rows]

    if not todo:
        print("没有符合条件的判定行")
        return 1

    for day, topic in todo:
        d = E.build(c, day=day, topic=topic, module=args.module)
        if not d.get("ok"):
            print("跳过 %s / %s：%s" % (day, topic, d.get("why") or "无判定行"))
            continue
        if args.prof > 0:
            # 全量核验：缓存里命中多少算多少，剩下的一次性问完（1.2 秒/号）
            try:
                from src.config import load as _load
                from scripts import hot_probe as HP
                from src.evidence import people as PP
                _uids = [str(x) for x in ((d.get("batch") or {}).get("batch_uids") or [])]
                if not _uids:   # 批次判据可能只留了 seed 的转发者，退回锚点里的号
                    _uids = [str(x) for x in ((d.get("anchor") or {}).get("uids") or [])]
                if _uids:
                    cli = HP._client(_load())
                    gj = getattr(getattr(cli, "s", None), "get_json", None) or cli.get_json
                    d["people"] = PP.verify(gj, _uids, cap=args.prof)
                    print("  核验 %d / %d 个号"
                          % (d["people"].get("n") or 0, d["people"].get("n_total") or 0))
            except Exception as e:                          # noqa: BLE001
                print("  ! 核验失败 %s: %s" % (type(e).__name__, e))
        text = E.render(d)
        print(text)
        print()
        if args.no_write:
            continue
        bt = d.get("batch") or {}
        n_bt = len(bt.get("batch_uids") or [])
        if n_bt:
            span = bt.get("span_h")
            scale = "%d 号 · %s" % (n_bt, ("%g 小时" % span) if span else "跨度未知")
        else:
            scale = "%d 帖 / %d 号" % (d.get("n_posts") or 0, d.get("n_uids") or 0)
        # 对象名里不带日期：卡的身份是「对象 + 结论」，日期放进正文。
        # 带日期会让同一条证据每天生成一个新文件（11-23/11-24 的彩礼卡重复就是这个原因）。
        card = PL.raw("subject", "%s（%s）" % (topic, args.module), text,
                      d.get("verdict") or "", scale)
        mids = [str(x) for x in (d.get("batch", {}) or {}).get("batch_uids", [])][:50]
        card.evidence_key = "|".join(sorted(mids))
        p = card.write(c.db, mids, extra="%s|%s" % (day, topic))
        print("→ %s" % p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
