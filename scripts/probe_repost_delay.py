"""评论时间线拿不到，但转发延迟分布拿得到

## 结论先摆出来

    total_number = 623   帖子上写 623 条评论
    data         =   4 条
    max_id       =   0   ← 翻不动

`comments/hotflow` 的 `max_id: 0` 意味着「没有下一页」，不是「下一页从这个 id 开始」。
`comments/flow` 传 `max_id=0` 直接返回空。**微博对新会话只给热评前几条。**

实测 4 条帖的覆盖率：70% / 0.6% / 35.1% / 100% —— 前两个的绝对值是 7 条和 4 条。
「每分钟评论量」的分母都没有，指数衰减无从谈起。

## 所以换成转发延迟

`data/spammersd/reposts.jsonl` 有 676,104 条转发，每条带**原帖时间 `at`** 和
**转发时间 `t`**。`t - at` 就是「这条帖发出多久之后被人转的」。

这和「评论在发帖后第几分钟到达」是同一个量，只是渠道从评论换成转发。
而且转发链是**同一批 1,019 个号自己的时间线**，采样率 100%（他们转过的全在库里）。

判据照搬：

    正常内容 —— 转发延迟呈指数衰减，绝大多数在头几小时内
    被推的内容 —— 延迟分布异常：要么集中在发帖后很久（翻旧账），
                  要么呈双峰（第一波自然，第二波人为）

用法：
    python -m scripts.probe_repost_delay
    python -m scripts.probe_repost_delay --min-n 20
"""
from __future__ import annotations

import argparse
import collections
import json
import math
import statistics as st
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

REPOSTS = ROOT / "data" / "spammersd" / "reposts.jsonl"
OUT = ROOT / "data" / "comment" / "repost_delay.json"

BUCKETS_H = [0, 0.25, 0.5, 1, 2, 4, 8, 12, 24, 48, 72, 168, 720, 8760]
LATE_H = 72.0          # 超过 72 小时算「翻旧账」
LATE_SHARE = 0.30      # 迟到的转发占比超过这个值就算异常


def load(path: Path) -> dict[str, dict]:
    """mid -> {at, ts:[...]}"""
    posts: dict[str, dict] = {}
    if not path.exists():
        return posts
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            at = r.get("at")
            t = r.get("t")
            mid = str(r.get("m") or "")
            if not mid or not isinstance(at, (int, float)) or not isinstance(t, (int, float)):
                continue
            if at <= 0 or t <= 0:
                continue
            d = posts.setdefault(mid, {"at": float(at), "ts": [], "authors": set()})
            d["ts"].append(float(t))
            if r.get("a"):
                d["authors"].add(str(r["a"]))
    return posts


def _bucket(h: float) -> str:
    for lo, hi in zip(BUCKETS_H, BUCKETS_H[1:]):
        if lo <= h < hi:
            return f"{lo:g}~{hi:g}h"
    return f">={BUCKETS_H[-1]:g}h"


def fit_decay(hours: list[float]) -> float | None:
    """前 30 个等宽桶的对数线性回归斜率。负得越多衰减越快。"""
    if len(hours) < 10:
        return None
    lo, hi = 0.0, min(6.0, max(hours))
    if hi <= lo:
        return None
    width = (hi - lo) / 30
    cnt = collections.Counter(min(29, int((h - lo) / width)) for h in hours)
    pts = [(i, math.log(cnt.get(i, 0))) for i in range(30) if cnt.get(i, 0) > 0]
    if len(pts) < 5:
        return None
    n = len(pts)
    sx = sum(p[0] for p in pts)
    sy = sum(p[1] for p in pts)
    sxx = sum(p[0] ** 2 for p in pts)
    sxy = sum(p[0] * p[1] for p in pts)
    den = n * sxx - sx * sx
    return -(n * sxy - sx * sy) / den if den else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reposts", default=str(REPOSTS))
    ap.add_argument("--min-n", type=int, default=20)
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()

    posts = load(Path(args.reposts))
    print(f"原帖 {len(posts):,} 个")
    if not posts:
        return 1

    # 每条帖算延迟
    rows = []
    for mid, d in posts.items():
        if len(d["ts"]) < args.min_n:
            continue
        hrs = sorted(max(0.0, (t - d["at"]) / 3600.0) for t in d["ts"])
        late = sum(1 for h in hrs if h > LATE_H) / len(hrs)
        rows.append({
            "mid": mid, "n": len(hrs),
            "med_h": st.median(hrs), "p90_h": hrs[int(len(hrs) * 0.9)],
            "max_h": hrs[-1], "late": late,
            "authors": len(d["authors"]),
            "k": fit_decay(hrs),
        })
    print(f"≥{args.min_n} 条转发的帖 {len(rows):,} 个\n")
    if not rows:
        return 0

    # 全库延迟分布
    allh: list[float] = []
    for mid, d in posts.items():
        allh.extend(max(0.0, (t - d["at"]) / 3600.0) for t in d["ts"])
    b = collections.Counter(_bucket(h) for h in allh)
    tot = len(allh)
    print(f"全库 {tot:,} 条转发的延迟分布：")
    for k in [_bucket(x) for x in BUCKETS_H[:-1]] + [f">={BUCKETS_H[-1]:g}h"]:
        if b.get(k):
            print(f"    {k:>10}  {b[k]:>9,}  {b[k] / tot:6.2%}")

    ks = [r["k"] for r in rows if r["k"] is not None]
    if ks:
        print(f"\n衰减斜率 k（前 6 小时 30 桶）：n={len(ks)} 中位 {st.median(ks):.3f}"
              f"  p10 {sorted(ks)[int(len(ks)*0.1)]:.3f}  p90 {sorted(ks)[int(len(ks)*0.9)]:.3f}")

    late_rows = sorted(rows, key=lambda r: -r["late"])
    print(f"\n迟到率 >{LATE_SHARE:.0%} 的帖：{sum(1 for r in rows if r['late'] > LATE_SHARE)} / {len(rows)}")
    print(f"迟到率最高的 {args.top} 个：")
    for r in late_rows[:args.top]:
        print(f"  {r['mid']}  {r['n']:4} 转  中位 {r['med_h']:7.1f}h  "
              f"p90 {r['p90_h']:8.1f}h  迟到 {r['late']:5.1%}  作者 {r['authors']}")

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps({
        "n_posts": len(posts), "n_reposts": tot,
        "dist": {k: v for k, v in b.items()},
        "k_med": st.median(ks) if ks else None,
        "rows": rows[:500],
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n→ {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
