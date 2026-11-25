"""转发时间间隔：真人转发 vs 排期投放

前面所有信号测的都是「谁」（账号属性、共转对、同图、关注），
没有一个测过「什么时候」。

判据基础：
  - 真人转发彼此独立，间隔近似指数分布 → 间隔 CV ≈ 1
  - 排期投放（脚本 / 通知群 / 定时）→ 间隔要么极均匀（CV << 1），
    要么聚在几个秒级窗口（同秒转发多、峰值桶占比高）

观测深度只有 0.018%，抓到的转发者很少 —— 但**抓到的那几个人的时间戳是完整的**。
这条不依赖「抓到多少人」，只依赖「抓到的人什么时候动的」。

用法：python -m scripts.probe_repost_time [--min-n 3] [--top 20]
产物：data/spammersd/repost_time.json
"""

from __future__ import annotations

import argparse
import json
import random
import statistics as st
from collections import defaultdict
from pathlib import Path

DATA = Path("data/spammersd/reposts.jsonl")
OUT = Path("data/spammersd/repost_time.json")

MIN_N = 3          # 至少 3 个转发者才算得了两个间隔
NEAR_SEC = 5.0     # 「几乎同时」的阈值
BURST_SEC = 30.0   # 「同一波」的阈值


def load(path: Path = DATA) -> dict[str, tuple[float, list[tuple[float, str]]]]:
    """mid -> (原帖时间, [(转发时间, 转发者 uid)...])

    必须带 uid：一个人反复转同一条帖时，ts 会挤在一起，
    不去重就会把「一个人刷 50 次」当成「50 个人在 153 秒内转发」。
    """
    out: dict[str, list[tuple[float, str]]] = defaultdict(list)
    at_of: dict[str, float] = {}
    with path.open(encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            r = json.loads(line)
            m, t, at, uid = r.get("m"), r.get("t"), r.get("at"), r.get("f")
            if not m or not t:
                continue
            out[m].append((float(t), str(uid or "")))
            if at:
                at_of[m] = float(at)
    return {m: (at_of.get(m, 0.0), sorted(pairs)) for m, pairs in out.items()}


def dedup_uids(pairs: list[tuple[float, str]]) -> list[float]:
    """同一 uid 只保留最早一次转发，返回去重后的时间序列"""
    seen: set[str] = set()
    out: list[float] = []
    for t, uid in pairs:
        key = uid or f"@{t}"
        if key in seen:
            continue
        seen.add(key)
        out.append(t)
    return out


def stats(ts: list[float]) -> dict:
    """一条帖的转发时间形状"""
    n = len(ts)
    if n < 2:
        return {"n": n}
    gaps = [b - a for a, b in zip(ts, ts[1:])]
    pos = [g for g in gaps if g > 0]
    span = ts[-1] - ts[0]
    # 间隔 CV：只有正间隔能算（0 秒间隔单独计数）
    cv = (st.pstdev(pos) / st.mean(pos)) if len(pos) >= 2 and st.mean(pos) > 0 else 0.0
    near = sum(1 for g in gaps if g <= NEAR_SEC)
    # 同一波：从某个转发开始，连续多少个落在 BURST_SEC 内
    worst = 0
    for i in range(n):
        j = i
        while j + 1 < n and ts[j + 1] - ts[i] <= BURST_SEC:
            j += 1
        worst = max(worst, j - i + 1)
    return {
        "n": n,
        "span_s": span,
        "gap_med": st.median(gaps),
        "gap_p10": sorted(gaps)[max(0, int(len(gaps) * 0.1) - 1)],
        "gap_max": max(gaps),
        "cv": cv,
        "zero_gap": sum(1 for g in gaps if g == 0),
        "near_share": near / len(gaps),
        "burst": worst,
        "burst_share": worst / n,
        "rate_per_min": (n / (span / 60.0)) if span > 0 else 0.0,
    }


def pct(vals: list[float], q: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    k = min(len(s) - 1, max(0, int(round((len(s) - 1) * q))))
    return s[k]


def scan(path: Path = DATA, min_n: int = MIN_N) -> dict:
    posts = load(path)
    rows = []
    dropped = 0
    for m, (at, pairs) in posts.items():
        ts = dedup_uids(pairs)
        if len(ts) < min_n:
            if len(pairs) >= min_n:
                dropped += 1
            continue
        s = stats(ts)
        s["mid"] = m
        s["at"] = at
        s["raw_n"] = len(pairs)          # 去重前的转发条数
        s["delay_med"] = st.median([t - at for t in ts]) if at else 0.0
        rows.append(s)
    return {"n_posts": len(posts), "n_usable": len(rows),
            "n_deduped_out": dropped, "rows": rows}


def summarize(rows: list[dict]) -> str:
    """打印分布，重点看 CV 和 near_share 的两端"""
    if not rows:
        return "没有可分析的帖（转发者都少于 %d 个）" % MIN_N
    out = [f"可分析帖 {len(rows):,} 条（转发者 ≥{MIN_N}）\n"]
    for key, label in [
        ("n", "转发者数"),
        ("span_s", "时间跨度(秒)"),
        ("gap_med", "间隔中位(秒)"),
        ("cv", "间隔 CV"),
        ("near_share", "≤5秒间隔占比"),
        ("burst_share", "最大同波占比"),
        ("zero_gap", "零秒间隔数"),
        ("delay_med", "转发延迟中位(秒)"),
    ]:
        vals = [r[key] for r in rows]
        out.append(
            f"  {label:14} min {min(vals):10.2f}  p10 {pct(vals,0.10):10.2f}"
            f"  中位 {pct(vals,0.5):10.2f}  p90 {pct(vals,0.90):10.2f}  max {max(vals):10.2f}"
        )
    # 两端：CV 最低（最机械）和 near_share 最高（最像一波）
    out.append("\n[间隔最均匀的 10 条]（CV 越低越机械，真人在 1 附近）")
    for r in sorted(rows, key=lambda x: x["cv"])[:10]:
        out.append(
            f"  CV {r['cv']:5.2f} · {r['n']:4} 转 · 跨度 {r['span_s']:8.0f}s · "
            f"间隔中位 {r['gap_med']:6.0f}s · 零秒 {r['zero_gap']:3} · {r['mid']}"
        )
    out.append("\n[同波最集中的 10 条]（最大同波占比越高越像排期）")
    for r in sorted(rows, key=lambda x: -x["burst_share"])[:10]:
        out.append(
            f"  同波 {r['burst_share']:5.1%}（{r['burst']}/{r['n']}） · "
            f"跨度 {r['span_s']:8.0f}s · 间隔中位 {r['gap_med']:6.0f}s · {r['mid']}"
        )
    return "\n".join(out)


def baseline(path: Path = DATA, rounds: int = 200, size: int = 20) -> dict:
    """对照：从全部转发里随机抽 size 条，串成「假帖」，看 CV 落在哪

    这样能知道「CV 低」是不是小样本固有的（n 小的时候 CV 估计不稳）。
    """
    allts = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            t = json.loads(line).get("t")
            if t:
                allts.append(float(t))
    if not allts:
        return {}
    rnd = random.Random(20261109)
    cvs = []
    for _ in range(rounds):
        pick = sorted(rnd.sample(allts, min(size, len(allts))))
        s = stats(pick)
        if "cv" in s:
            cvs.append(s["cv"])
    return {
        "rounds": rounds,
        "size": size,
        "cv_med": pct(cvs, 0.5),
        "cv_p10": pct(cvs, 0.10),
        "cv_p90": pct(cvs, 0.90),
        "cv_min": min(cvs) if cvs else 0.0,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-n", type=int, default=MIN_N)
    ap.add_argument("--path", default=str(DATA))
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--no-baseline", action="store_true")
    args = ap.parse_args()

    res = scan(Path(args.path), args.min_n)
    print(summarize(res["rows"]))
    print()
    if not args.no_baseline:
        b = baseline(Path(args.path), size=args.min_n + 17)
        print(f"对照：随机抽 {b['size']} 条拼成假帖 × {b['rounds']} 轮")
        print(
            f"  间隔 CV  p10 {b['cv_p10']:.2f}  中位 {b['cv_med']:.2f}"
            f"  p90 {b['cv_p90']:.2f}  min {b['cv_min']:.2f}"
        )
        res["baseline"] = b

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(
        json.dumps({"n_posts": res["n_posts"], "n_usable": res["n_usable"],
                    "baseline": res.get("baseline"), "rows": res["rows"][:400]},
                   ensure_ascii=False),
        encoding="utf-8",
    )
    print(f"\n→ {args.out}")


if __name__ == "__main__":
    main()
