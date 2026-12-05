"""算「同类词条的常态分布」，写 data/vet/baseline_words.json。

一次聚合就够（不逐词查库）：按词条 group，同时算发帖数 / 小号率 / 大V率 /
零赞率 / 同文重复率，再在 Python 里取分位。口径见 `src/evidence/baseline_words.py`。

用法::

    "$PY" -m scripts.baseline_words --days 30 --min-posts 20 --write
    "$PY" -m scripts.baseline_words --show           # 只看结果，重算不落盘
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.mongo_store import MongoStore, default_db, default_uri   # noqa: E402
from src import nums as NU                                         # noqa: E402
from src.evidence import baseline_words as BW                      # noqa: E402

CST = timezone(timedelta(hours=8))
MIN_KNOWN = 20          # 算比例的最小分母（号数），低于它不发布比例
PROJ = {
    "word": 1, "uid": 1, "text": 1, "likes": 1, "followers": 1,
    "when_ts": 1, "when": 1, "ts": 1,
}


def _cut(days: float) -> float:
    return (datetime.now(CST) - timedelta(days=days)).timestamp()


def compute(db, days: float = 30.0, min_posts: int = 20) -> dict:
    from src.times import pub_ts

    cut = _cut(days)
    groups: dict[str, dict] = {}
    # 统一口径（2026-12-06 起与 src/hp_words.py 一致）：
    # ①排除合成词条（回采·…，synthetic=True）②n 用不同 mid 数，不是行数。
    cur = db["hot_posts"].find(
        {"word": {"$exists": True, "$ne": "", "$not": __import__("re").compile(r"^回采·")},
         "synthetic": {"$ne": True}}, PROJ, batch_size=2000)
    for r in cur:
        w = (r.get("word") or "").strip()
        if not w:
            continue
        t = pub_ts(r) or 0.0
        if t and t < cut:
            continue
        g = groups.setdefault(w, {"rows": 0, "known": 0, "small": 0, "bigv": 0,
                                  "zero": 0, "texts": set(), "mids": set()})
        g["rows"] += 1
        g["mids"].add(r.get("mid"))
        # followers 在流里常是 "8万" / "56.9万" 这种字符串，int() 直接抛 → 全算成 0，
        # 第一版就是这么把「大V率」算成恒 0 的（2026-12-02，同一个坑第 N 次）。
        f = NU.to_int(r.get("followers"), 0) or 0
        if f > 0:                       # 缺失（0/None）不进分母（R7）
            g["known"] += 1
            if f < 500:
                g["small"] += 1
            elif f >= 50000:
                g["bigv"] += 1
        if int(r.get("likes") or 0) == 0:
            g["zero"] += 1        # 零赞按行算（同一帖多行各记一次，与旧口径一致）
        t2 = " ".join((r.get("text") or "").split())
        if t2:
            g["texts"].add(t2[:120])

    rows = []
    for w, g in groups.items():
        g["n"] = len([m for m in g["mids"] if m]) or g["rows"]
        if g["n"] < min_posts:
            continue
        rows.append({
            "word": w, "n_posts": g["n"], "n_rows": g["rows"],
            # 分母门槛 5 → **20**：5 个已知号里 2 个大V 就是 0.40，
            # 这类小分母词条会把 p90 抬到 0.43（2026-12-06 实测旧值与新值差 6 倍就是这个）。
            "small_share": round(g["small"] / g["known"], 3) if g["known"] >= MIN_KNOWN else None,
            "bigv_share": round(g["bigv"] / g["known"], 3) if g["known"] >= MIN_KNOWN else None,
            "zero_share": round(g["zero"] / g["n"], 3),
            "dup_share": round(1 - len(g["texts"]) / g["n"], 3),
            "n_known": g["known"],
        })

    dist, bands = {}, {}
    for m in BW.METRICS:
        vals = sorted(r[m] for r in rows if r.get(m) is not None)
        dist[m] = vals
        if vals:
            bands[m] = {
                "n": len(vals),
                "p10": round(vals[int(len(vals) * 0.10)], 3),
                "p50": round(statistics.median(vals), 3),
                "p90": round(vals[min(len(vals) - 1, int(len(vals) * 0.90))], 3),
            }
    return {
        "at": datetime.now(CST).strftime("%Y-%m-%d %H:%M:%S"),
        "days": days, "min_posts": min_posts, "n_words": len(rows),
        "bands": bands, "dist": dist,
        "sample": sorted(rows, key=lambda r: -r["n_posts"])[:20],
    }


def show(b: dict) -> None:
    print("词条基线 · 近 %.0f 天 · %d 个词条（≥%d 帖）· %s"
          % (b.get("days", 0), b.get("n_words", 0), b.get("min_posts", 0), b.get("at", "")))
    print("%-22s %5s %8s %8s %8s" % ("指标", "词条", "p10", "中位", "p90"))
    for m in BW.METRICS:
        bd = (b.get("bands") or {}).get(m) or {}
        if not bd:
            continue
        print("%-22s %5s %8s %8s %8s"
              % (BW.LABEL.get(m, m), bd.get("n"), bd.get("p10"), bd.get("p50"), bd.get("p90")))
    print("\n发帖量最大的 6 个词条：")
    for r in (b.get("sample") or [])[:6]:
        print("  %-28s 帖 %4d · 小号 %s · 大V %s · 零赞 %s · 同文 %s"
              % ((r["word"] or "")[:28], r["n_posts"], r["small_share"],
                 r["bigv_share"], r["zero_share"], r["dup_share"]))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="算同类词条的常态分布（基线的分母）")
    ap.add_argument("--days", type=float, default=30.0)
    ap.add_argument("--min-posts", type=int, default=20)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--show", action="store_true")
    a = ap.parse_args(argv)
    db = MongoStore(default_uri(), default_db()).db
    b = compute(db, days=a.days, min_posts=a.min_posts)
    show(b)
    if a.write:
        BW.PATH.parent.mkdir(parents=True, exist_ok=True)
        BW.PATH.write_text(json.dumps(b, ensure_ascii=False), encoding="utf-8")
        print("\n→ %s" % BW.PATH)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
