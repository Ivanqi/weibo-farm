"""兴趣匹配检验：尖峰月参与的号，平时谈不谈这个话题？

用户假设的第二段是「随后一起煽动有相关兴趣的账号参与」。如果成立，
尖峰月的参与者应当在自己的时间线里**本来就谈这个话题**，而不是临时蹭。

测法：
    对每个参与号，算「历史话题率」= 该号在**尖峰月之外**的帖里
    命中这个话题的比例。按粉丝分档看中位。

    如果大 V 的话题率显著高于小 V —— 说明「领域内的人被叫来」；
    如果四档一样低 —— 说明所有参与者都是「临时蹭」，不是兴趣驱动。

    python -m scripts.probe_cascade2 --scan
    python -m scripts.probe_cascade2

输出 data/dogwhistle/cascade2.json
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
CACHE = ROOT / "data" / "dogwhistle" / "interest_raw.jsonl"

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
SPIKE = {(g, m) for g, m, _ in REAL}

TIERS = [(1_000_000, "mega"), (100_000, "big"), (10_000, "mid"), (0, "small")]
TIER_CN = {"mega": "≥100万", "big": "10万~100万", "mid": "1万~10万", "small": "<1万"}


def one_zip(zp: str) -> tuple[str, dict]:
    """→ (uid, {"total": n, "hist": {g: n}, "spike": {g: n}})，历史不含尖峰月。"""
    p = Path(zp)
    uid = p.stem
    total = 0
    hist: dict[str, int] = defaultdict(int)
    spike: dict[str, int] = defaultdict(int)   # key = "group|YYYY-MM"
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
                    mon = time.strftime("%Y-%m", time.localtime(ts))
                    total += 1
                    for g in D.GROUPS:
                        if D.match(text, g) == "hit":
                            if (g, mon) in SPIKE:
                                spike[f"{g}|{mon}"] += 1
                            else:
                                hist[g] += 1
    except Exception:
        return uid, {"total": 0, "hist": {}, "spike": {}}
    return uid, {"total": total, "hist": dict(hist), "spike": dict(spike)}


def scan(jobs: int = 8) -> None:
    zips = sorted(str(p) for p in NORMAL.glob("*.zip"))
    print(f"扫 {len(zips)} 个 zip（分尖峰月 / 历史两桶）...")
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    with open(CACHE, "w", encoding="utf-8") as f, \
            ProcessPoolExecutor(max_workers=jobs) as ex:
        for i, (uid, d) in enumerate(ex.map(one_zip, zips, chunksize=12), 1):
            d["u"] = uid
            f.write(json.dumps(d, ensure_ascii=False) + "\n")
            if i % 200 == 0:
                print(f"  {i}/{len(zips)} · {time.time() - t0:.0f}s", flush=True)
    print(f"完成 {time.time() - t0:.0f}s → {CACHE}")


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
    data = {}
    for line in CACHE.open(encoding="utf-8"):
        try:
            d = json.loads(line)
        except Exception:
            continue
        data[d["u"]] = d
    fo = followers_of(list(data))
    print(f"号 {len(data)} · 有粉丝数 {len(fo)}")
    print()

    out = []
    for group, month, name in REAL:
        # 参与号 = 那个月命中过该话题的号
        key = f"{group}|{month}"
        parts = {u: d for u, d in data.items() if d["spike"].get(key)}
        if len(parts) < 5:
            continue
        stat: dict[str, dict] = {}
        for t in ("mega", "big", "mid", "small"):
            rs = [(u, d) for u, d in parts.items()
                  if fo.get(u) and tier_of(fo[u]) == t]
            if not rs:
                stat[t] = {"uids": 0}
                continue
            rates = []
            spike_n = []
            for u, d in rs:
                tot = d["total"] or 1
                rates.append(d["hist"].get(group, 0) / tot)
                spike_n.append(d["spike"].get(key, 0))
            stat[t] = {
                "uids": len(rs),
                "rate_med": round(statistics.median(rates), 4),
                "rate_mean": round(statistics.mean(rates), 4),
                "hit_uids": sum(1 for x in rates if x > 0),
                "spike_med": statistics.median(spike_n),
            }
        out.append({"group": group, "month": month, "name": name,
                    "participants": len(parts), "tiers": stat})
    return {"spikes": out}


def show(out: dict) -> None:
    print("=" * 84)
    for s in out["spikes"]:
        print(f'{s["group"]} {s["month"]}  {s["name"]}  · 参与 {s["participants"]} 号')
        print(f'  {"档":<12}{"号":>4}{"历史话题率中位":>14}{"谈过的号":>10}{"尖峰月人均":>11}')
        for t in ("mega", "big", "mid", "small"):
            v = s["tiers"].get(t) or {}
            if not v.get("uids"):
                print(f'  {TIER_CN[t]:<12}{0:>4}{"-":>14}{"-":>10}{"-":>11}')
                continue
            print(f'  {TIER_CN[t]:<12}{v["uids"]:>4}{v["rate_med"]:>13.2%}'
                  f'{v["hit_uids"]:>7}/{v["uids"]:<3}{v["spike_med"]:>10.1f}')
        print("-" * 84)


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
    p = ROOT / "data" / "dogwhistle" / "cascade2.json"
    p.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"→ {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
