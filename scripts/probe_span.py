"""量「30 条覆盖多长时间」这件事本身的判别力。

由来：微博侧实测发现账号级 CV 完全由观测窗口决定 ——
20 条挤在 0.25 天里 CV 中位 1.19，20 条散在 30 天里 CV 中位 4.24，
差 3.5 倍，而和「是不是水军」没关系。

那反过来问：**「30 条覆盖多长」这个量本身有没有判别力？**
水军要刷量，同样条数必然覆盖更短的时间窗。如果这个差异足够大，
它比 CV 直接得多 —— 不用算间隔分布，只要首末时间戳。

Cresci-2017 的 tweets.csv 是按账号聚合的时间序列，可以精确算。
"""
from __future__ import annotations

import csv
import statistics
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "botset" / "cresci"
N = 30


def load_spans(path: Path, limit: int = 1200) -> list[float]:
    """每个账号取最早/最晚 N 条算跨度（天）。"""
    buckets: dict[str, list[float]] = defaultdict(list)
    n_rows = 0
    with path.open(encoding="utf-8", errors="ignore", newline="") as f:
        rd = csv.DictReader(f)
        for row in rd:
            uid = row.get("user_id") or ""
            ts = row.get("created_at") or ""
            if not uid or not ts:
                continue
            try:
                t = datetime.strptime(ts, "%a %b %d %H:%M:%S %z %Y").timestamp()
            except ValueError:
                continue
            buckets[uid].append(t)
            n_rows += 1
    print(f"  {path.name}: {n_rows:,} 行 / {len(buckets):,} 个号")
    spans = []
    for uid, ts in buckets.items():
        if len(ts) < N:
            continue
        ts.sort()
        # 「最后 30 条」—— 和微博 timeline 拿回来的口径一致
        last = ts[-N:]
        spans.append((last[-1] - last[0]) / 86400)
        if len(spans) >= limit:
            break
    return spans


def q(vals: list[float], f: float) -> float:
    v = sorted(vals)
    return v[min(len(v) - 1, int(len(v) * f))]


def show(name: str, spans: list[float]) -> None:
    if not spans:
        print(f"{name}: 无数据")
        return
    print(f"\n{name}  n={len(spans)}")
    print(f"  p10 {q(spans, .1):.3f}  p25 {q(spans, .25):.3f}  中位 {q(spans, .5):.3f}  "
          f"p75 {q(spans, .75):.3f}  p90 {q(spans, .9):.3f}  均值 {statistics.mean(spans):.3f}")
    for th in (0.01, 0.05, 0.1, 0.5, 1.0):
        n = sum(1 for s in spans if s <= th)
        print(f"  跨度 ≤ {th:g} 天: {n} 个（{n / len(spans):.0%}）")


def main() -> int:
    groups = [("human", DATA / "genuine_accounts.tweets.csv"),
              ("bot", DATA / "social_spambots_1.tweets.csv")]
    data = {}
    print(f"Cresci-2017 · 每个号取最后 {N} 条的跨度（天）")
    for name, path in groups:
        if not path.exists():
            print(f"  缺 {path}")
            continue
        data[name] = load_spans(path)
    for name, spans in data.items():
        show(name, spans)

    if "human" in data and "bot" in data:
        print(f"\n{'=' * 62}\n判别力")
        h, b = sorted(data["human"]), sorted(data["bot"])
        for th in (0.01, 0.05, 0.1, 0.5):
            hit = sum(1 for s in b if s <= th) / len(b)
            fp = sum(1 for s in h if s <= th) / len(h)
            print(f"  跨度 ≤ {th:g} 天则判水军 → 召回 {hit:.1%} / 误伤 {fp:.1%}")
        print(f"\n  中位数之比：{q(b, .5) / max(1e-9, q(h, .5)):.2f} 倍")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
