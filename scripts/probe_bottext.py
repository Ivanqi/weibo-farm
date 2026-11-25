"""量 Cresci-2017 的「文案自重复度」，给微博那边一个对照。

为什么补这一刀：`scripts/graph_summary.py` 量出 22 个微博账号里有三个文案重复度
异常高（心的窗1987 73%、平平淡淡5737 67%、用户7412964022 64%），但**Cresci 那边
从来没量过这个量**，所以「73% 算不算高」没有参照。

上一轮量 CV 时也是这个流程：先量微博，再量 Cresci，然后才发现「预设错了」。
这次反过来，先把 Cresci 的基线量出来。

口径与 `src/graph.py:text_uniformity` 一致：
    重复度 = 完全相同的正文条数 / 有效正文条数
    「有效」= 非空、且不是「转发微博」这种默认值
额外再量一版「去掉 URL 和 @ 之后相同」，因为水军常同文案配不同链接。

用法：
    bash scripts/env.sh
    "$PY" -u scripts/probe_bottext.py
    "$PY" -u scripts/probe_bottext.py --window 30    # 只取每号最后 30 条，对齐微博口径
"""
from __future__ import annotations

import argparse
import csv
import re
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "botset" / "cresci"

GROUPS = {
    "genuine_accounts": "human",
    "social_spambots_1": "bot",
}
RE_URL = re.compile(r"https?://\S+")
RE_AT = re.compile(r"@\w+")
DEFAULT_TEXTS = {"", "转发微博", "RT", "rt"}


def normalize(t: str, strip_links: bool) -> str:
    t = (t or "").strip()
    if strip_links:
        t = RE_URL.sub("", t)
        t = RE_AT.sub("", t)
        t = re.sub(r"\s+", " ", t).strip()
    return t


def uniformity(texts: list[str], strip_links: bool = False) -> float | None:
    keep = [normalize(t, strip_links) for t in texts]
    keep = [t for t in keep if t and t not in DEFAULT_TEXTS]
    if len(keep) < 4:
        return None
    c = Counter(keep)
    dup = sum(v for v in c.values() if v > 1)
    return dup / len(keep)


def load_group(path: Path, window: int = 0) -> dict[str, list[str]]:
    """流式读 tweets.csv，返回 {user_id: [text, ...]}（按时间升序保留 window 条）。"""
    by: dict[str, list[tuple[str, str]]] = defaultdict(list)
    n = 0
    with path.open("r", encoding="utf-8", errors="replace", newline="") as f:
        rd = csv.DictReader(f)
        for row in rd:
            uid = (row.get("user_id") or "").strip()
            txt = row.get("text") or ""
            if not uid:
                continue
            ts = row.get("created_at") or ""
            by[uid].append((ts, txt))
            n += 1
            if n % 200000 == 0:
                print(f"    ...{n:,} 行", file=sys.stderr)
    out: dict[str, list[str]] = {}
    for uid, rows in by.items():
        rows.sort(key=lambda x: x[0])
        if window and len(rows) > window:
            rows = rows[-window:]          # 对齐微博「最近 N 条」
        out[uid] = [t for _, t in rows]
    print(f"  {path.name}: {n:,} 条推文 / {len(out):,} 个账号", file=sys.stderr)
    return out


def q(arr: list[float], p: float) -> float | None:
    if not arr:
        return None
    s = sorted(arr)
    return round(s[min(len(s) - 1, int(p * len(s)))], 3)


def share(arr: list[float], fn) -> float:
    return round(sum(1 for v in arr if fn(v)) / len(arr), 3) if arr else 0.0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--window", type=int, default=0,
                    help="每号只取最后 N 条；0 = 全历史（微博只能拿最近 30 条）")
    a = ap.parse_args()
    if not DATA.exists():
        print(f"缺数据 {DATA}，先跑 scripts/fetch_botset.sh")
        return 2

    tag = f"最后{a.window}条" if a.window else "全历史"
    print(f"口径：{tag}\n")

    res: dict[str, dict] = {}
    for g, kind in GROUPS.items():
        p = DATA / f"{g}.tweets.csv"
        if not p.exists():
            print(f"  跳过 {g}（缺文件）")
            continue
        print(f"[{kind}] {g}")
        by = load_group(p, a.window)
        exact = [u for u in (uniformity(v, False) for v in by.values()) if u is not None]
        loose = [u for u in (uniformity(v, True) for v in by.values()) if u is not None]
        res[kind] = {"exact": exact, "loose": loose, "n": len(by)}
        print(f"  可算 {len(exact):,} 个账号")

    print()
    print("=" * 76)
    print(f"文案自重复度（{tag}）")
    print("-" * 76)
    print(f"{'群体':<10}{'n':>6}{'p25':>8}{'中位':>8}{'p75':>8}{'p90':>8}"
          f"{'≥50%':>8}{'≥70%':>8}")
    for kind, d in res.items():
        for label, key in (("完全相同", "exact"), ("去链接后", "loose")):
            arr = d[key]
            print(f"{kind + '-' + label:<12}{len(arr):>6}{q(arr,.25):>8}{q(arr,.5):>8}"
                  f"{q(arr,.75):>8}{q(arr,.9):>8}"
                  f"{share(arr, lambda v: v>=.5):>8.1%}{share(arr, lambda v: v>=.7):>8.1%}")

    print()
    print("=" * 76)
    print("用「文案重复度」切的时候")
    print("-" * 76)
    h = res.get("human", {}).get("exact", [])
    b = res.get("bot", {}).get("exact", [])
    for th in (0.3, 0.5, 0.7, 0.9):
        if not h or not b:
            break
        fp = share(h, lambda v, t=th: v >= t)
        tp = share(b, lambda v, t=th: v >= t)
        prec = tp / (tp + fp) if tp + fp else 0
        print(f"  ≥{th:<4.0%}  真人误伤 {fp:>6.1%}｜水军命中 {tp:>6.1%}｜精确率 {prec:>5.1%}")

    print()
    print("=" * 76)
    print("对照：微博 22 个账号（scripts/graph_summary.py）")
    print("-" * 76)
    print("  完全相同口径 中位 0.091｜≥50% 占 19%｜≥70% 三个（73% / 67% / 64%）")
    print("  → 微博那三个 64~73% 的账号，在这个表里的位置决定了它们算不算异常")
    return 0


if __name__ == "__main__":
    sys.exit(main())
