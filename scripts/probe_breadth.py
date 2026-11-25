"""观测广度对狗哨判据的影响：降采样实验。

思路：一次扫完全部 zip，把「命中狗哨的帖」缓存成 (uid, month, group) 三元组。
之后做 k 次随机降采样（抽 N 个号），用同一套判据重算，看那九个真实尖峰
还剩几个能检出。

    python -m scripts.probe_breadth --scan           # 只扫一遍并缓存
    python -m scripts.probe_breadth                  # 用缓存做降采样实验
    python -m scripts.probe_breadth --sizes 100,300,600

输出 data/dogwhistle/breadth.json
"""
from __future__ import annotations

import argparse
import json
import random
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

NORMAL = ROOT.parent / "normal"
CACHE = ROOT / "data" / "dogwhistle" / "bounds.jsonl"

# 六个话题在 1,019 个号视野里的九个真尖峰（probe_spikes_all 的结论）
REAL = [
    ("月经", "2024-11", "卫生巾塌房"),
    ("月经", "2024-05", "复旦生殖健康报告"),
    ("月经", "2024-03", "三八节 + 月经羞耻"),
    ("月经", "2024-06", "考试季推迟经期"),
    ("月经", "2023-10", "经期养生科普"),
    ("月经", "2023-09", "卫生巾免税"),
    ("月经", "2023-12", "甘肃震区捐赠"),
    ("抽烟", "2024-05", "世界无烟日"),
    ("打拳", "2023-06", "消失的她"),
]


def _month(ts_str: str) -> str:
    """created_at 字符串 → 'YYYY-MM'。"""
    from src.livetimeline import parse_time
    try:
        ts = parse_time(ts_str)
    except Exception:
        return ""
    if not ts:
        return ""
    return time.strftime("%Y-%m", time.localtime(ts))


def one_zip(zp: str) -> tuple[str, list[tuple[str, str]]]:
    """一个 zip → (uid, [(month, group), ...])，只留命中狗哨的。"""
    p = Path(zp)
    uid = p.stem
    out: list[tuple[str, str]] = []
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
                    mon = _month(e.get("created_at") or "")
                    if not mon:
                        continue
                    for g in D.GROUPS:
                        if D.match(text, g) == "hit":
                            out.append((mon, g))
    except Exception:
        return uid, []
    return uid, out


def scan(jobs: int = 8) -> None:
    zips = sorted(str(p) for p in NORMAL.glob("*.zip"))
    print(f"扫 {len(zips)} 个 zip ...")
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    n_hit = 0
    with open(CACHE, "w", encoding="utf-8") as f, \
            ProcessPoolExecutor(max_workers=jobs) as ex:
        for i, (uid, rows) in enumerate(ex.map(one_zip, zips, chunksize=12), 1):
            for mon, g in rows:
                f.write(json.dumps({"u": uid, "m": mon, "g": g}, ensure_ascii=False) + "\n")
                n_hit += 1
            if i % 100 == 0:
                print(f"  {i}/{len(zips)} · 命中 {n_hit} · {time.time() - t0:.0f}s", flush=True)
    print(f"完成 {time.time() - t0:.0f}s · 命中 {n_hit} 条 → {CACHE}")


def load() -> tuple[dict[str, list[tuple[str, str]]], set[str]]:
    by_uid: dict[str, list[tuple[str, str]]] = defaultdict(list)
    all_uids: set[str] = set()
    for p in NORMAL.glob("*.zip"):
        all_uids.add(p.stem)
    if not CACHE.exists():
        raise SystemExit(f"没有缓存，先跑 --scan：{CACHE}")
    for line in CACHE.open(encoding="utf-8"):
        try:
            r = json.loads(line)
        except Exception:
            continue
        by_uid[r["u"]].append((r["m"], r["g"]))
    return by_uid, all_uids


def peaks_of(rows: list[tuple[str, str]], group: str,
             min_posts: int = 30, ratio: float = 2.0) -> dict[str, float]:
    """这批帖里 group 的月度倍数表 {month: ratio}，只留过门槛的。"""
    hits: dict[str, int] = defaultdict(int)
    for mon, g in rows:
        if g == group:
            hits[mon] += 1
    if len(hits) < 8:
        return {}
    med = statistics.median(hits.values())
    if med <= 0:
        return {}
    out = {}
    for mon, n in hits.items():
        if n >= min_posts and n / med >= ratio:
            out[mon] = n / med
    return out


def run(sizes, reps: int, seed: int = 20261110) -> dict:
    by_uid, all_uids = load()
    uids = sorted(all_uids)
    rng = random.Random(seed)
    print(f"池子 {len(uids)} 个号 · 缓存命中记录 {sum(len(v) for v in by_uid.values())} 条")
    print()

    res = []
    for n in sizes:
        if n > len(uids):
            print(f"跳过 {n}（池子只有 {len(uids)}）")
            continue
        det = {name: 0 for _, _, name in REAL}
        any_hit = 0
        per_rep = []
        med_hits = []
        for _ in range(reps):
            pick = set(rng.sample(uids, n))
            rows = [r for u, v in by_uid.items() if u in pick for r in v]
            med_hits.append(len(rows))
            got = {}
            for g in D.GROUPS:
                got.update({(g, m): x for m, x in peaks_of(rows, g).items()})
            hit_names = []
            for g, mon, name in REAL:
                if (g, mon) in got:
                    det[name] += 1
                    hit_names.append(f"{g}{mon}")
            any_hit += 1 if hit_names else 0
            per_rep.append(hit_names)
        avg = statistics.mean(med_hits)
        res.append({
            "n": n,
            "avg_hits": round(avg, 1),
            "avg_per_month": round(avg / 186, 2),
            "detected_any": any_hit,
            "reps": reps,
            "per_spike": {k: v for k, v in det.items()},
            "total_detect": sum(det.values()),
            "total_slots": len(REAL) * reps,
        })
        print(f"抽 {n:>4} 个号 · 命中 {avg:>6.1f} 条 · 月均 {avg / 186:.2f} 条")
        print(f"     至少检出一个尖峰的轮次 {any_hit}/{reps} · "
              f"九个尖峰共检出 {sum(det.values())}/{len(REAL) * reps}")
        got = [k for k, v in det.items() if v]
        if got:
            print(f"     检出过：{', '.join(got[:6])}")
        else:
            print("     一个都没检出")
        print()

    return {"reps": reps, "seed": seed, "real": [list(x) for x in REAL], "rows": res}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scan", action="store_true", help="只扫一遍并缓存")
    ap.add_argument("--sizes", default="100,200,400,600,800,1019")
    ap.add_argument("--reps", type=int, default=5)
    ap.add_argument("--jobs", type=int, default=8)
    a = ap.parse_args(argv)

    if a.scan:
        scan(a.jobs)
        return 0

    sizes = [int(x) for x in a.sizes.split(",") if x.strip()]
    out = run(sizes, a.reps)
    p = ROOT / "data" / "dogwhistle" / "breadth.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"→ {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
