"""用 Cresci-2017 验证「机械节奏」预设：水军发推间隔的变异系数是不是更低。

README「水军特征」那节留了个悬案：微博三个案子的转发间隔 CV 是
1.40 / 3.15 / 1.89，我当时的预设是「机器调度 CV < 0.3」，但**没有一条
确认是刷量的转发链**验证过这个预设，所以阈值只能猜。

这个脚本用有标注的数据集把猜变成算：真人有 3474 个号、水军有 991 个号，
每号的推文时间戳都在，直接量 CV 的分布，看两个群体到底分不分得开。

顺便量三个相关的量：
- `burst_ratio`：60 秒窗口内最多几条 / 总条数（集中爆发程度）
- `gap_median`：间隔中位数（机器节奏常常极均匀或极稀疏，两头都不是人）
- `hour_entropy`：发推小时的熵（人睡觉，机器不睡）

结论直接决定 `src/spread.py` 里要不要加判定、阈值定多少。

用法：
    bash scripts/env.sh && "$PY" -u scripts/probe_botrhythm.py
"""
from __future__ import annotations

import csv
import json
import math
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "botset" / "cresci"

FMT = "%a %b %d %H:%M:%S %z %Y"
GROUPS = {
    "genuine_accounts": "human",
    "social_spambots_1": "bot",
    "social_spambots_2": "bot",
    "social_spambots_3": "bot",
    "traditional_spambots_1": "bot",
    "traditional_spambots_2": "bot",
    "traditional_spambots_3": "bot",
    "traditional_spambots_4": "bot",
}


def _ts(s: str) -> float:
    s = (s or "").strip()
    if not s:
        return 0.0
    try:
        return datetime.strptime(s, FMT).timestamp()
    except ValueError:
        return 0.0


def load_times(path: Path) -> dict[str, list[float]]:
    """流式读 tweets.csv，只留 user_id 与时间戳。1.5GB 不能整体进内存。"""
    by_user: dict[str, list[float]] = defaultdict(list)
    with path.open(encoding="utf-8", errors="replace", newline="") as f:
        rd = csv.DictReader(f)
        cols = rd.fieldnames or []
        uid_col = next((c for c in ("user_id", "user.id", "id_user") if c in cols), None)
        ts_col = next((c for c in ("created_at", "timestamp", "date") if c in cols), None)
        if not uid_col or not ts_col:
            print(f"  !! {path.name} 缺列，实际字段: {cols[:12]}")
            return by_user
        for row in rd:
            uid = (row.get(uid_col) or "").strip()
            ts = _ts(row.get(ts_col) or "")
            if uid and ts:
                by_user[uid].append(ts)
    for v in by_user.values():
        v.sort()
    return by_user


def gap_cv(ts: list[float]) -> float | None:
    if len(ts) < 4:
        return None
    gaps = [b - a for a, b in zip(ts, ts[1:]) if b > a]
    if len(gaps) < 3:
        return None
    m = statistics.mean(gaps)
    if m <= 0:
        return None
    return statistics.pstdev(gaps) / m


def gap_median(ts: list[float]) -> float | None:
    if len(ts) < 4:
        return None
    gaps = [b - a for a, b in zip(ts, ts[1:]) if b > a]
    return statistics.median(gaps) if gaps else None


def burst_ratio(ts: list[float], window: float = 60.0) -> float | None:
    """60 秒窗口里最多几条 / 总条数。"""
    if len(ts) < 5:
        return None
    best, j = 1, 0
    for i in range(len(ts)):
        while j < len(ts) and ts[j] - ts[i] <= window:
            j += 1
        best = max(best, j - i)
    return best / len(ts)


def hour_entropy(ts: list[float]) -> float | None:
    """发推小时的归一化熵（0=总在同一小时，1=均匀分布）。人睡觉，熵低。"""
    if len(ts) < 10:
        return None
    c = Counter(datetime.fromtimestamp(t).hour for t in ts)
    n = sum(c.values())
    h = -sum((v / n) * math.log(v / n) for v in c.values())
    return h / math.log(12)   # 24 小时理论最大 ln24，半天一半，归一化到 ~1


def pct(s: list[float], p: float) -> float:
    if not s:
        return 0.0
    s = sorted(s)
    return s[min(len(s) - 1, int(p * len(s)))]


def main() -> int:
    if not DATA.exists():
        print(f"缺数据: {DATA}（先跑 scripts/fetch_botset.sh）")
        return 2

    acc: dict[str, dict[str, list[float]]] = {
        "human": defaultdict(list), "bot": defaultdict(list)}

    # 这个 Kaggle 版本是扁平结构：`{group}.users.csv` + `{group}.tweets.csv`
    # （不是原版 Cresci 的每组一个目录），所以按文件扫。
    files = sorted(DATA.glob("*.tweets.csv"))
    if not files:
        print(f"{DATA} 下没找到 *.tweets.csv")
        return 2
    for tp in files:
        gname = tp.name[: -len(".tweets.csv")]
        g = GROUPS.get(gname)
        if not g:
            print(f"  跳过 {gname}（未知分组）")
            continue
        print(f"  读 {gname} ({tp.stat().st_size/1e6:.0f}MB) ...", flush=True)
        by_user = load_times(tp)
        print(f"    {len(by_user)} 个账号有推文", flush=True)
        for ts in by_user.values():
            for label, fn in (("cv", gap_cv), ("burst", burst_ratio),
                              ("entropy", hour_entropy), ("gapmed", gap_median)):
                v = fn(ts)
                if v is not None:
                    acc[g][label].append(v)

    print()
    print("=" * 84)
    print(f"{'组':<8}{'能算CV':>8}{'CV中位':>9}{'CV p25':>9}{'CV p75':>9}"
          f"{'CV<0.3':>8}{'CV<0.5':>8}{'CV<0.8':>8}")
    print("-" * 84)
    out: dict[str, dict] = {}
    for g in ("human", "bot"):
        cvs = acc[g]["cv"]
        if not cvs:
            continue
        rec = {
            "n": len(cvs),
            "cv_median": round(statistics.median(cvs), 3),
            "cv_p10": round(pct(cvs, .10), 3),
            "cv_p25": round(pct(cvs, .25), 3),
            "cv_p75": round(pct(cvs, .75), 3),
            "cv_p90": round(pct(cvs, .90), 3),
            "cv_lt_03": round(sum(1 for c in cvs if c < 0.3) / len(cvs), 4),
            "cv_lt_05": round(sum(1 for c in cvs if c < 0.5) / len(cvs), 4),
            "cv_lt_08": round(sum(1 for c in cvs if c < 0.8) / len(cvs), 4),
            "burst_median": round(statistics.median(acc[g]["burst"]), 3) if acc[g]["burst"] else None,
            "entropy_median": round(statistics.median(acc[g]["entropy"]), 3) if acc[g]["entropy"] else None,
            "gapmed_median_h": round(statistics.median(acc[g]["gapmed"]) / 3600, 2) if acc[g]["gapmed"] else None,
        }
        out[g] = rec
        print(f"{g:<8}{rec['n']:>8}{rec['cv_median']:>9.3f}{rec['cv_p25']:>9.3f}"
              f"{rec['cv_p75']:>9.3f}{rec['cv_lt_03']:>7.1%}{rec['cv_lt_05']:>8.1%}"
              f"{rec['cv_lt_08']:>8.1%}")

    print()
    print("=" * 84)
    print("其它三个量的对照")
    print("-" * 84)
    for g, r in out.items():
        print(f"{g:<8} 爆发度中位 {r['burst_median']}  小时熵中位 {r['entropy_median']}  "
              f"间隔中位数 {r['gapmed_median_h']} 小时")

    print()
    print("=" * 84)
    print("阈值扫描：用「CV < X」判水军时，能看到多少召回、多少误伤")
    print("-" * 84)
    h, b = acc["human"]["cv"], acc["bot"]["cv"]
    if h and b:
        print(f"{'阈值':<10}{'召回':>8}{'误伤':>8}{'精确率':>9}{'提升倍数':>10}")
        scan = {}
        for th in (0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 1.0, 1.2, 1.5):
            tp = sum(1 for c in b if c < th)
            fp = sum(1 for c in h if c < th)
            rec = tp / len(b)
            fpr = fp / len(h)
            prec = tp / (tp + fp) if tp + fp else 0.0
            base = len(b) / (len(b) + len(h))     # 随机猜的精确率
            lift = prec / base if base else 0
            scan[th] = {"recall": round(rec, 3), "fpr": round(fpr, 3),
                        "precision": round(prec, 3), "lift": round(lift, 2)}
            print(f"< {th:<8.1f}{rec:>8.1%}{fpr:>8.1%}{prec:>9.1%}{lift:>10.2f}x")
        out["scan"] = scan
        out["base_rate"] = round(len(b) / (len(b) + len(h)), 4)

    p = ROOT / "data" / "botset" / "result_rhythm.json"
    p.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n落盘 {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
