"""协同度分位：体检 + 已知样本验收（2026-12-10）。

    bash→"$PY" -m scripts.coord_scan --days 7            # 分布 + 头部
    bash→"$PY" -m scripts.coord_scan --words 原神,领券,华为,代言

零请求，只读 `monitor.hot_posts`。

**验收口径（先说清，免得看到分位就当结论）**：
2026-12-01 的事件级验收里，人工判过的四个样本是
  真阳 —— 原神逐字同稿刷票、领券 49 号推广矩阵；
  真阴 —— 华为新闻改写（媒体各自改写）、代言官方活动（品牌方齐发）。
这里要看的是：真阳的分位是不是**明显高**、真阴的 `media_share` 是不是**明显高**
（媒体占比是「形态高但有正当解释」的那一类，卡上必须能分开）。
"""

from __future__ import annotations

import argparse
import time

from src import coord as C
from src.mongo_store import MongoStore, default_db, default_uri


def _pct_map(units: list[dict]) -> dict:
    """给每个 unit 算分位（一次算全表，别一个词一个词重建基线）。"""
    base = C.baseline(units)
    for u in units:
        b = C._bucket_of(int(u["n_posts"]))          # noqa: SLF001
        bb = base.get(b) or {}
        u["bucket"] = b
        u["copy_pct"] = C._pct(bb.get("_copy") or [], float(u["copy_share"]))   # noqa: SLF001
        _rt = u.get("rate")
        u["rate_pct"] = (C._pct(bb.get("_rate") or [], float(_rt))   # noqa: SLF001
                         if _rt is not None else -1.0)
        u["n_peers"] = len(bb.get("_copy") or [])
        u["peers_q"] = {"copy": bb.get("copy_q"), "burst": bb.get("burst_q")}
        vals = [v for v in (u["copy_pct"], u["rate_pct"]) if v >= 0]
        u["coord_pct"] = max(vals) if vals else -1.0
    return base


def _row(u: dict) -> str:
    _rt = u.get("rate")
    _bt = ("集中度不可测" if _rt is None else "%.0f帖/时·%.1fh·峰%d(P%.0f)"
           % (float(_rt), float(u.get("span_h") or 0), int(u.get("peak_n") or 0), u["rate_pct"]))
    return ("%-26s %-8s 帖 %3d 号 %3d · 同稿 %2d(%.0f%%,P%.0f) · %s "
            "· 媒体 %s · 协同 P%.0f"
            % (str(u.get("word") or "")[:26], str(u.get("day") or ""),
               int(u["n_posts"]), int(u["n_uids"]),
               int(u["copy_n"]), 100 * float(u["copy_share"]), u["copy_pct"], _bt,
               "—" if u.get("media_share") is None else "%.0f%%" % (100 * u["media_share"]),
               u["coord_pct"]))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=7.0)
    ap.add_argument("--min-posts", type=int, default=C.MIN_POSTS)
    ap.add_argument("--top", type=int, default=15)
    ap.add_argument("--words", default="", help="逗号分隔，列出这些词的每一天")
    ap.add_argument("--min-post-filter", type=int, default=10,
                    help="头部榜的最小帖数（小分母的 P100 没有意义）")
    a = ap.parse_args()

    t0 = time.time()
    db = MongoStore(default_uri(), default_db())
    us = C.units(db, days=a.days, min_posts=a.min_posts)
    if not us:
        print("没有可用的词条×天单元（检查 hot_posts 时间窗与 --min-posts）")
        return 1
    base = _pct_map(us)
    print("窗口 %.0f 天 · 单元 %d 个 · 用时 %.1f 秒" % (a.days, len(us), time.time() - t0))
    print("\n按量级分桶的分位（同稿占比 / 10 分钟峰值占比）：")
    for b in C.BUCKET_NAMES:
        bb = base.get(b)
        if not bb:
            continue
        print("  %-7s n=%-4d 同稿 P50/75/90/95 = %s · 峰值 = %s"
              % (b, bb["n"],
                 " / ".join("%.0f%%" % (100 * v) for v in bb["copy_q"]),
                 " / ".join("%.0f帖/时" % v for v in (bb["rate_q"] or [])) or "不可测"))

    if a.words:
        want = [w.strip() for w in a.words.split(",") if w.strip()]
        print("\n指定词条：")
        for w in want:
            hit = [u for u in us if w in str(u.get("word") or "")]
            if not hit:
                print("  %-16s 无数据（不在 %d 个单元里）" % (w, len(us)))
                continue
            for u in sorted(hit, key=lambda x: -x["n_posts"])[:4]:
                print("  " + _row(u))
        return 0

    big = [u for u in us if int(u["n_posts"]) >= a.min_post_filter]
    big.sort(key=lambda u: -float(u["coord_pct"]))
    print("\n协同度最高的 %d 个单元（帖数 ≥%d）：" % (a.top, a.min_post_filter))
    for u in big[:a.top]:
        print("  " + _row(u))
    print("\n媒体占比最高的 %d 个单元（形态高但有正当解释的那一类）：" % min(5, a.top))
    ms = [u for u in big if u.get("media_share") is not None]
    ms.sort(key=lambda u: -float(u["media_share"]))
    for u in ms[:5]:
        print("  " + _row(u))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
