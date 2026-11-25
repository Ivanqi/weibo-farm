"""单账号观测深度对 expert 判据的影响。

狗哨那条线要的是「广度」（多少条帖）。expert 这条线要的是「深度」——
同一个号手上只有 10 条帖和只有 60 条帖，建出来的画像质量差多少？

测法（避免自证）：
    1. 从该号的全部帖里随机抽 n 条建画像
    2. 用**剩下的**（60-n 条）测误报 —— 这些帖没参与建词，是干净的
    3. 误报率 = 剩下的帖里被判越界的比例

    python -m scripts.probe_depth --sizes 10,15,20,30,45,60
    python -m scripts.probe_depth --sizes 10,30,60 --links 400

输出 data/experts/depth.json
"""
from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
import time
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

POOL = ROOT / "data" / "experts" / "pool_posts.jsonl"
HOLD_N = 20          # 每号固定抽这么多条测误报
sizes_ref: list[list[int]] = []   # 由 main 填，给 load 算最小帖数


def load(max_uids: int = 0) -> dict[str, list[str]]:
    by_uid: dict[str, list[str]] = defaultdict(list)
    for line in POOL.open(encoding="utf-8"):
        try:
            r = json.loads(line)
        except Exception:
            continue
        t = r.get("text") or ""
        if len(t) >= 20:
            by_uid[str(r["uid"])].append(t)
    if max_uids:
        keep = sorted(by_uid, key=lambda u: -len(by_uid[u]))[:max_uids]
        by_uid = {u: by_uid[u] for u in keep}

    # 只留 >=HOLD_TOTAL+HOLD_N 条的号：建词抽 n 条，测误报固定抽 HOLD_N 条，
    # 各档用的号集合一致，测样本大小也一致，才可比。
    need = max(sizes_ref[0]) + HOLD_N if sizes_ref else 70
    by_uid = {u: v for u, v in by_uid.items() if len(v) >= need}
    return dict(by_uid)


def one_uid(args) -> dict:
    uid, texts, sizes, seed = args
    from src import expert as E

    out = {"uid": uid, "total": len(texts), "runs": []}
    for n in sizes:
        rng = random.Random(seed + n)
        if n + HOLD_N > len(texts):
            continue
        idx = list(range(len(texts)))
        rng.shuffle(idx)
        build = [texts[i] for i in idx[:n]]
        hold = [texts[i] for i in idx[n:n + HOLD_N]]   # 固定 20 条，各档可比

        t0 = time.time()
        prof = E.build_profile(uid, build)
        hits = 0
        al = defaultdict(int)
        for t in hold:
            c = E.check(t, prof)
            if c.crossed:
                hits += 1
                for a in c.alerts:
                    al[a] += 1
        out["runs"].append({
            "n": n,
            "terms": len(prof.terms),
            "cov": round(prof.coverage, 4),
            "med": round(prof.self_med, 4),
            "expert": prof.is_expert,
            "hold": len(hold),
            "fp": hits,
            "fp_rate": round(hits / len(hold), 4) if hold else -1,
            "alerts": dict(al),
            "ms": int((time.time() - t0) * 1000),
        })
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sizes", default="10,15,20,30,45,60")
    ap.add_argument("--links", type=int, default=0, help="只测前 N 个号（0=全部合格的）")
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--seed", type=int, default=20261110)
    a = ap.parse_args(argv)

    sizes = [int(x) for x in a.sizes.split(",") if x.strip()]
    sizes_ref.append(sizes)
    by_uid = load(a.links)
    print(f"号 {len(by_uid)} 个（每个 >=40 条帖）· 帖 {sum(len(v) for v in by_uid.values()):,}")
    print(f"测的深度档：{sizes}")
    print()

    jobs = [(u, t, sizes, a.seed) for u, t in by_uid.items()]
    t0 = time.time()
    res = []
    with ProcessPoolExecutor(max_workers=a.jobs) as ex:
        for i, r in enumerate(ex.map(one_uid, jobs, chunksize=8), 1):
            res.append(r)
            if i % 100 == 0:
                print(f"  {i}/{len(jobs)} · {time.time() - t0:.0f}s", flush=True)
    print(f"完成 {time.time() - t0:.0f}s · {len(res)} 个号")
    print()

    # 汇总
    print(f"{'深度':>5} {'可用号':>7} {'可用率':>7} {'平均术语':>9} "
          f"{'误报帖':>7} {'留出帖':>8} {'误报率':>8} {'相对 60':>8}")
    base = None
    rows = []
    for n in sizes:
        rs = [x for r in res for x in r["runs"] if x["n"] == n]
        if not rs:
            continue
        ok = [x for x in rs if x["expert"]]
        fp = sum(x["fp"] for x in ok)
        hold = sum(x["hold"] for x in ok)
        rate = fp / hold if hold else -1
        terms = statistics.mean(x["terms"] for x in ok) if ok else 0
        if n == max(sizes):
            base = rate
        rows.append({
            "n": n,
            "n_uid": len(rs),
            "usable": len(ok),
            "usable_rate": round(len(ok) / len(rs), 4),
            "terms_mean": round(terms, 1),
            "fp": fp,
            "hold": hold,
            "fp_rate": round(rate, 5),
        })
        rel = "" if base is None else f"{rate / base:.2f}x" if base and rate >= 0 else "-"
        print(f"{n:>5} {len(ok):>7} {len(ok) / len(rs):>6.1%} {terms:>9.1f} "
              f"{fp:>7} {hold:>8} {rate:>7.3%} {rel:>8}")

    # 补算相对倍数（base 已知后）
    if base:
        for r in rows:
            r["rel"] = round(r["fp_rate"] / base, 3) if base else None

    out = {"sizes": sizes, "seed": a.seed, "uids": len(res), "rows": rows}
    p = ROOT / "data" / "experts" / "depth.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n→ {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
