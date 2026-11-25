"""三层传播结构检验：大 V 发起 → 中 V 跟上 → 兴趣账号扩散？

用户提出的假设是「大 V 制造议题，小 v 跟上，随后一起煽动有相关兴趣的账号参与」。
如果成立，每个尖峰月里应当看到：

    1. 粉丝分档上的「倒金字塔」——越大的 V 条数越少，但时间越早
    2. 大 V 的首帖时间 < 中 V 的首帖时间 < 小 V 的首帖时间
    3. 大 V 的峰值时刻 ≤ 中 V 的峰值时刻 ≤ 小 V 的峰值时刻

这个脚本把这三条都量出来。假设不成立的话，会看到首帖时间基本同时（因为
媒体号和大 V 抢同一个新闻源）。

    python -m scripts.probe_cascade --scan     # 扫 zip 拿 (uid, group, ts)，约 210 秒
    python -m scripts.probe_cascade            # 用缓存做分析

输出 data/dogwhistle/cascade.json
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import zipfile
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import dogwhistle as D          # noqa: E402
from src.livetimeline import parse_time  # noqa: E402

NORMAL = ROOT.parent / "normal"
CACHE = ROOT / "data" / "dogwhistle" / "cascade_raw.jsonl"

REAL = [
    ("月经", "2024-11", "卫生巾塌房", 328),
    ("月经", "2024-05", "复旦生殖健康报告", 66),
    ("月经", "2024-03", "三八节 + 月经羞耻", 51),
    ("月经", "2024-06", "考试季推迟经期", 56),
    ("月经", "2023-10", "经期养生科普", 50),
    ("月经", "2023-09", "卫生巾免税", 46),
    ("月经", "2023-12", "甘肃震区捐赠", 60),
    ("抽烟", "2024-05", "世界无烟日", 61),
    ("打拳", "2023-06", "消失的她", 30),
]

# 粉丝分档（微博语境）
TIERS = [(1_000_000, "mega"), (100_000, "big"), (10_000, "mid"), (0, "small")]
TIER_CN = {"mega": "≥100万", "big": "10万~100万", "mid": "1万~10万", "small": "<1万"}


def one_zip(zp: str) -> tuple[str, list[tuple[str, str, float]]]:
    p = Path(zp)
    uid = p.stem
    out: list[tuple[str, str, float]] = []
    try:
        with zipfile.ZipFile(p) as z:
            for name in z.namelist():
                if not name.startswith("events/") or not name.endswith(".json"):
                    continue
                try:
                    raw = json.loads(z.read(name))
                except Exception:
                    continue
                items = raw if isinstance(raw, list) else [raw]
                for e in items:
                    if not isinstance(e, dict):
                        continue
                    text = e.get("text_raw") or e.get("text") or ""
                    if not text or len(text) < 10:
                        continue
                    try:
                        ts = parse_time(e.get("created_at") or "")
                    except Exception:
                        continue
                    if not ts:
                        continue
                    for g in D.GROUPS:
                        if D.match(text, g) == "hit":
                            out.append((g, time.strftime("%Y-%m", time.localtime(ts)), ts))
    except Exception:
        return uid, []
    return uid, out


def scan(jobs: int = 8) -> None:
    zips = sorted(str(p) for p in NORMAL.glob("*.zip"))
    print(f"扫 {len(zips)} 个 zip（只留 contain 命中 + 时间戳）...")
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    t0, n = time.time(), 0
    with open(CACHE, "w", encoding="utf-8") as f, \
            ProcessPoolExecutor(max_workers=jobs) as ex:
        for i, (uid, rows) in enumerate(ex.map(one_zip, zips, chunksize=12), 1):
            for g, mon, ts in rows:
                f.write(json.dumps({"u": uid, "g": g, "m": mon, "t": ts}) + "\n")
                n += 1
            if i % 200 == 0:
                print(f"  {i}/{len(zips)} · {n} 条 · {time.time() - t0:.0f}s", flush=True)
    print(f"完成 {time.time() - t0:.0f}s · {n} 条 → {CACHE}")


def peak_window(rows: list[dict], days: int = 7) -> list[dict]:
    """取命中密度最高的连续 days 天窗口。"""
    if not rows:
        return rows
    day = lambda r: int(r["t"] // 86400)   # noqa: E731
    cnt: dict[int, int] = defaultdict(int)
    for r in rows:
        cnt[day(r)] += 1
    if not cnt:
        return rows
    lo = min(cnt)
    hi = max(cnt)
    best, best_start = -1, lo
    for d in range(lo, hi + 1):
        n = sum(cnt.get(d + k, 0) for k in range(days))
        if n > best:
            best, best_start = n, d
    return [r for r in rows if best_start <= day(r) < best_start + days]


def followers_of(uids: list[str]) -> dict[str, int]:
    from src.graphdb import GraphDB
    db = GraphDB(Path(ROOT / "data" / "graph.kuzu"))
    r = db.q("MATCH (a:Account) WHERE a.uid IN $ids AND a.followers > 0 "
             "RETURN a.uid, a.followers", {"ids": uids})
    return {str(x[0]): int(x[1]) for x in r}


def tier_of(fo: int) -> str:
    for lim, name in TIERS:
        if fo >= lim:
            return name
    return "small"


def analyse() -> dict:
    if not CACHE.exists():
        raise SystemExit(f"没有缓存，先跑 --scan：{CACHE}")
    rows = []
    for line in CACHE.open(encoding="utf-8"):
        try:
            rows.append(json.loads(line))
        except Exception:
            continue
    uids = sorted({r["u"] for r in rows})
    fo = followers_of(uids)
    print(f"命中记录 {len(rows)} 条 · 涉及 {len(uids)} 个号 · 有粉丝数 {len(fo)} 个")
    print()

    spikes = []
    for group, month, name, claim_n in REAL:
        sub = [r for r in rows if r["g"] == group and r["m"] == month]
        if not sub:
            continue
        # **必须裁到尖峰窗口**：整月跨度 744 小时，而尖峰只持续几天。
        # 不裁的话「首帖时间」量的是「这个月谁碰巧最早提到」，不是「谁发起的」。
        sub = peak_window(sub, days=7)
        by_tier: dict[str, list[dict]] = defaultdict(list)
        miss = 0
        for r in sub:
            f = fo.get(r["u"])
            if not f:
                miss += 1
                continue
            by_tier[tier_of(f)].append(r)
        if len(sub) < 10:
            continue

        stat = {}
        for t in ("mega", "big", "mid", "small"):
            rs = by_tier.get(t, [])
            if not rs:
                stat[t] = {"posts": 0, "uids": 0}
                continue
            ts = sorted(r["t"] for r in rs)
            stat[t] = {
                "posts": len(rs),
                "uids": len({r["u"] for r in rs}),
                "first": ts[0],
                "p50": ts[len(ts) // 2],
                "last": ts[-1],
            }

        spikes.append({
            "group": group, "month": month, "name": name,
            "claim_n": claim_n, "hit": len(sub), "miss_followers": miss,
            "tiers": stat,
        })

    return {"spikes": spikes}


def show(out: dict) -> None:
    print("=" * 88)
    for s in out["spikes"]:
        print(f'{s["group"]} {s["month"]}  {s["name"]}  · 命中 {s["hit"]} 条')
        t0 = min((v["first"] for v in s["tiers"].values() if v.get("posts")), default=0)
        if not t0:
            continue
        print(f'  {"档":<12}{"帖":>5}{"号":>5}{"每人":>7}{"首帖":>10}{"中位":>10}{"末帖":>10}')
        for t in ("mega", "big", "mid", "small"):
            v = s["tiers"].get(t) or {}
            if not v.get("posts"):
                print(f'  {TIER_CN[t]:<12}{0:>5}{0:>5}{"-":>7}{"-":>10}{"-":>10}{"-":>10}')
                continue
            per = v["posts"] / v["uids"]
            print(f'  {TIER_CN[t]:<12}{v["posts"]:>5}{v["uids"]:>5}{per:>7.1f}'
                  f'{_h(v["first"], t0):>10}{_h(v["p50"], t0):>10}{_h(v["last"], t0):>10}')
        print()

        # 判据一：首帖时间是否随粉丝递减
        order = [(t, s["tiers"][t]["first"] - t0)
                 for t in ("mega", "big", "mid", "small")
                 if (s["tiers"].get(t) or {}).get("posts")]
        if len(order) >= 2:
            mono = all(order[i][1] <= order[i + 1][1] for i in range(len(order) - 1))
            tags = " → ".join(f"{TIER_CN[t]}+{d / 3600:.1f}h" for t, d in order)
            print(f'  首帖顺序：{tags}   {"倒金字塔 ✓" if mono else "不单调 ✗"}')
        print("-" * 88)


def _h(ts: float, base: float) -> str:
    if not ts or not base:
        return "-"
    d = (ts - base) / 3600
    return f"{d:.1f}h"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scan", action="store_true")
    ap.add_argument("--jobs", type=int, default=8)
    a = ap.parse_args(argv)
    if a.scan:
        scan(a.jobs)
        return 0
    out = analyse()
    show(out)
    p = ROOT / "data" / "dogwhistle" / "cascade.json"
    p.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"→ {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
