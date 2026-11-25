"""狗哨话题在**转发链**里的形态：多少源头 → 多少转发。

`normal/*.zip` 只有原创帖（`retweeted` 恒为 None），所以前面所有实验都看不见转发。
`data/spammersd/reposts.jsonl` 补上了这一块，字段：

    f   转发者 uid
    a   原帖作者 uid
    an  原帖作者昵称
    m   原帖 mid
    at  原帖时间
    t   转发时间
    x   转发时带的正文

这套字段能直接回答「模式」问题：

    如果某个话题的转发集中在少数几个原帖上  →  中心化（少数人供给，多数人扩散）
    如果转发分散在很多原帖上                →  分布式（各自反应）

判据：`src = 唯一 (a, m) 数` / `n = 转发条数`，比值 `n / src` 是「每个源头被转几次」。
另算 top1 源头占全部转发的比例 —— 这是集中度。

    python -m scripts.probe_repost_shape
"""
from __future__ import annotations

import json
import statistics
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import dogwhistle as D          # noqa: E402

REPOSTS = ROOT / "data" / "spammersd" / "reposts.jsonl"
OUT = ROOT / "data" / "dogwhistle" / "repost_shape.json"

# 已经溯源过的尖峰月（用 UTC+8 的月界）
SPIKE = {
    ("月经", "2024-11"): "卫生巾塌房",
    ("月经", "2024-05"): "复旦生殖健康报告",
    ("月经", "2024-03"): "三八节 + 月经羞耻",
    ("月经", "2024-06"): "考试季推迟经期",
    ("月经", "2023-10"): "经期养生科普",
    ("月经", "2023-09"): "卫生巾免税",
    ("月经", "2023-12"): "甘肃震区捐赠",
    ("抽烟", "2024-05"): "世界无烟日",
    ("打拳", "2023-06"): "消失的她",
}


def month_of(ts: float) -> str:
    return time.strftime("%Y-%m", time.localtime(ts + 8 * 3600))


def scan() -> dict:
    """→ {group: {month: 记录}}，只留命中狗哨话题的转发。"""
    hits: dict[tuple[str, str], list[dict]] = defaultdict(list)
    total = 0
    t0 = time.time()
    with open(REPOSTS, encoding="utf-8", errors="ignore") as f:
        for line in f:
            total += 1
            if total % 100_000 == 0:
                print(f"  {total:,} 行 · {len(hits)} 个桶 · {time.time() - t0:.0f}s",
                      flush=True)
            try:
                r = json.loads(line)
            except Exception:
                continue
            x = r.get("x") or ""
            if len(x) < 6:
                continue
            ts = r.get("t") or 0
            if not ts:
                continue
            mon = month_of(ts)
            for g in D.GROUPS:
                if D.match(x, g) == "hit":
                    hits[(g, mon)].append({
                        "f": str(r.get("f") or ""),
                        "a": str(r.get("a") or ""),
                        "an": r.get("an") or "",
                        "m": str(r.get("m") or ""),
                        "t": ts,
                        "at": r.get("at") or 0,
                    })
    print(f"扫完 {total:,} 行 · {time.time() - t0:.0f}s")
    return hits


def shape(rows: list[dict]) -> dict:
    """一个月的转发形态。"""
    n = len(rows)
    if not n:
        return {"n": 0}
    src = Counter((r["a"], r["m"]) for r in rows)
    auth = Counter(r["a"] for r in rows)
    fans = Counter(r["f"] for r in rows)
    top_src, top_n = src.most_common(1)[0]
    top_an = next((r["an"] for r in rows if r["a"] == top_src[0]), "")
    ts = sorted(r["t"] for r in rows)
    return {
        "n": n,
        "src": len(src),                    # 唯一「原帖」数
        "auth": len(auth),                  # 唯一原帖作者数
        "fans": len(fans),                  # 唯一转发者数
        "per_src": round(n / len(src), 2),  # 每个源头被转几次
        "top1_share": round(top_n / n, 4),  # top1 源头占多少
        "top3_share": round(sum(c for _, c in src.most_common(3)) / n, 4),
        "top_src_uid": top_src[0],
        "top_src_mid": top_src[1],
        "top_src_an": top_an,
        "top_src_n": top_n,
        "top_fan_share": round(fans.most_common(1)[0][1] / n, 4),
        "span_h": round((ts[-1] - ts[0]) / 3600, 1),
        "p50_h": round((ts[len(ts) // 2] - ts[0]) / 3600, 1),
        "at_lag_h": round(statistics.median(
            (r["t"] - r["at"]) / 3600 for r in rows if r["at"]), 2),
    }


def main() -> int:
    hits = scan()
    out = {"spikes": [], "baseline": {}}
    print()
    print("=" * 96)
    print(f'{"尖峰":<28}{"转":>6}{"源":>6}{"作者":>5}{"转者":>6}'
          f'{"每源":>6}{"top1":>7}{"top3":>7}{"跨度":>8}{"延迟":>7}')
    for (g, mon), name in SPIKE.items():
        rows = hits.get((g, mon), [])
        s = shape(rows)
        if not s.get("n"):
            print(f"{g}{mon} {name}  无转发命中")
            continue
        print(f'{g}{mon} {name[:12]:<14}{s["n"]:>6}{s["src"]:>6}{s["auth"]:>5}'
              f'{s["fans"]:>6}{s["per_src"]:>6.1f}{s["top1_share"]:>7.1%}'
              f'{s["top3_share"]:>7.1%}{s["span_h"]:>7.0f}h{s["at_lag_h"]:>6.1f}h')
        out["spikes"].append({"group": g, "month": mon, "name": name, **s})

    # 基线：所有命中记录合起来（含非尖峰月）
    all_rows = [r for rows in hits.values() for r in rows]
    base = shape(all_rows)
    print()
    print(f'全部命中转发 {base["n"]:,} 条 · 源 {base["src"]:,} · '
          f'每源 {base["per_src"]:.2f} · top3 占 {base["top3_share"]:.1%}')
    out["baseline"] = base

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"→ {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
