"""用 Cresci-2017 验证「机械节奏」和「注册时间集中度」两个特征。

背景（README「水军特征」那节）：四个特征里三个能在微博上量到，但
**一个水军正例样本都没有**，所以阈值只能猜。这个脚本用有标注的公开
数据集把「猜」变成「算」。

数据集：Cresci-2017（Cresci et al. 2017, "DNA of a Social Spambot"）
- 来源：https://www.kaggle.com/datasets/hashemalsalmi/cresci-2017
- 结构：若干目录，每个目录一份 user.csv + tweets.csv
  - `genuine_accounts/` 真人
  - `social_spambots_1..3/` 社交型水军（和人互动的假号）
  - `traditional_spambots_1..4/` 传统水军
- user.csv 关键字段：`id, screen_name, statuses_count, followers_count,
  friends_count, favourites_count, listed_count, created_at, verified, lang`
- tweets.csv 关键字段：`id, user_id, created_at, text, retweet_count, ...`

要验证两个预设：

1. **注册时间集中度**：水军是不是成批注册的（同一批账号 created_at 落在
   很近的几天内）。微博拿不到 created_at，但如果这个特征在 Twitter 上
   成立，就值得想办法去搞微博的注册时间。

2. **机械节奏**：水军发推间隔的变异系数（CV = sd/mean）是不是显著低于
   真人的。README 里测的三个微博案子 CV 是 1.40 / 3.15 / 1.89，我当时的
   预设是「机器调度 CV < 0.3」，但没验证过。这个脚本验证它。

输出：终端表格 + `data/botset/result.json`
"""
from __future__ import annotations

import csv
import json
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "botset" / "cresci"

# 账号组归类
GROUPS = {
    "genuine_accounts": "human",
    "genuine": "human",
    "social_spambots_1": "social",
    "social_spambots_2": "social",
    "social_spambots_3": "social",
    "traditional_spambots_1": "traditional",
    "traditional_spambots_2": "traditional",
    "traditional_spambots_3": "traditional",
    "traditional_spambots_4": "traditional",
}

FMT_TW = "%a %b %d %H:%M:%S %z %Y"   # Tue Jul 23 21:34:21 +0000 2013


def _ts(s: str) -> float:
    s = (s or "").strip()
    if not s:
        return 0.0
    for f in (FMT_TW, "%Y-%m-%d %H:%M:%S%z", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(s, f).timestamp()
        except ValueError:
            continue
    return 0.0


def _csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    for enc in ("utf-8", "latin-1"):
        try:
            with path.open(encoding=enc, newline="") as f:
                return list(csv.DictReader(f))
        except UnicodeDecodeError:
            continue
    return []


def load_group(d: Path) -> tuple[list[dict], dict[str, list[float]]]:
    """返回 (用户列表, {user_id: [推文时间戳...]})。"""
    users = _csv(d / "user.csv")
    by_user: dict[str, list[float]] = defaultdict(list)
    for t in _csv(d / "tweets.csv"):
        uid = str(t.get("user_id") or t.get("user.id") or "")
        ts = _ts(t.get("created_at") or "")
        if uid and ts:
            by_user[uid].append(ts)
    for v in by_user.values():
        v.sort()
    return users, by_user


def gap_cv(ts: list[float]) -> float | None:
    """一条时间序列的间隔变异系数。少于 3 条返回 None。"""
    if len(ts) < 3:
        return None
    gaps = [b - a for a, b in zip(ts, ts[1:]) if b > a]
    if len(gaps) < 2:
        return None
    m = statistics.mean(gaps)
    if m <= 0:
        return None
    return statistics.pstdev(gaps) / m


def burst_ratio(ts: list[float], window: float = 60.0) -> float | None:
    """最大窗口内事件数 / 总数。高 = 集中爆发。"""
    if len(ts) < 5:
        return None
    best = 1
    j = 0
    for i in range(len(ts)):
        while j < len(ts) and ts[j] - ts[i] <= window:
            j += 1
        best = max(best, j - i)
    return best / len(ts)


def main() -> int:
    if not DATA.exists():
        print(f"缺数据集目录: {DATA}")
        print("先跑: bash scripts/fetch_botset.sh")
        return 2

    buckets: dict[str, dict] = {
        "human": {"users": [], "cv": [], "burst": [], "dates": Counter()},
        "social": {"users": [], "cv": [], "burst": [], "dates": Counter()},
        "traditional": {"users": [], "cv": [], "burst": [], "dates": Counter()},
    }

    for d in sorted(DATA.iterdir()):
        if not d.is_dir():
            continue
        g = GROUPS.get(d.name)
        if not g:
            print(f"  跳过未知目录 {d.name}")
            continue
        users, by_user = load_group(d)
        b = buckets[g]
        b["users"].extend(users)
        for uid, ts in by_user.items():
            c = gap_cv(ts)
            if c is not None:
                b["cv"].append(c)
            r = burst_ratio(ts)
            if r is not None:
                b["burst"].append(r)
        for u in users:
            ts = _ts(u.get("created_at") or "")
            if ts:
                b["dates"][datetime.fromtimestamp(ts).strftime("%Y-%m-%d")] += 1
        print(f"  {d.name:24s} -> {g:12s} 用户 {len(users):5d} 有推文 {len(by_user):5d}")

    print()
    print("=" * 78)
    print(f"{'组':<14}{'账号':>7}{'能算CV':>8}{'CV中位':>9}{'CV均值':>9}"
          f"{'CV<0.3占比':>11}{'最大单日注册':>13}")
    print("-" * 78)
    out = {}
    for g, b in buckets.items():
        cvs = b["cv"]
        dates = b["dates"]
        top_day = dates.most_common(1)[0] if dates else ("-", 0)
        n_users = len(b["users"]) or 1
        rec = {
            "users": len(b["users"]),
            "cv_n": len(cvs),
            "cv_median": round(statistics.median(cvs), 3) if cvs else None,
            "cv_mean": round(statistics.mean(cvs), 3) if cvs else None,
            "cv_lt_03": round(sum(1 for c in cvs if c < 0.3) / len(cvs), 3) if cvs else None,
            "cv_lt_05": round(sum(1 for c in cvs if c < 0.5) / len(cvs), 3) if cvs else None,
            "burst_median": round(statistics.median(b["burst"]), 3) if b["burst"] else None,
            "top_day": top_day[0],
            "top_day_n": top_day[1],
            "top_day_share": round(top_day[1] / n_users, 3),
            "distinct_days": len(dates),
        }
        out[g] = rec
        print(f"{g:<14}{rec['users']:>7}{rec['cv_n']:>8}"
              f"{(rec['cv_median'] or 0):>9.3f}{(rec['cv_mean'] or 0):>9.3f}"
              f"{(rec['cv_lt_03'] or 0):>10.0%}"
              f"{rec['top_day'] + f' ({rec['top_day_n']})':>15}")

    print()
    print("=" * 78)
    print("注册时间集中度（单日注册最多的一天占总账号的比例）")
    print("-" * 78)
    for g, rec in out.items():
        print(f"{g:<14} 最多 {rec['top_day_n']:5d} 个账号注册于 {rec['top_day']}"
              f"（占 {rec['top_day_share']:.1%}），分布 {rec['distinct_days']} 个不同日期")

    print()
    print("=" * 78)
    print("CV 分布（决定 detail_sync / 水军节奏的阈值该怎么定）")
    print("-" * 78)
    for g, rec in out.items():
        cvs = buckets[g]["cv"]
        if not cvs:
            continue
        s = sorted(cvs)
        q = lambda p: s[min(len(s) - 1, int(p * len(s)))]  # noqa: E731
        print(f"{g:<14} p10 {q(.1):.2f} · p25 {q(.25):.2f} · 中位 {q(.5):.2f} "
              f"· p75 {q(.75):.2f} · p90 {q(.9):.2f} · 最大 {s[-1]:.2f}")

    p = ROOT / "data" / "botset" / "result.json"
    p.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n落盘 {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
