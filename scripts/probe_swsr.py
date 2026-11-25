"""SWSR 上的三个测量：粉丝数 → 传播量、性别 → 议题、词表 → 命中。

SWSR（Sina Weibo Sexism Review）是目前唯一的中文性别议题标注集：
    1,527 条微博 + 8,969 条评论 + 3,016 条词表
    每条微博带 user_follower / weibo_repost / weibo_comment / weibo_date

它补上了我们现有数据缺的两样：**粉丝数**和**每条帖的转发量**。
用它回答三个问题：

    1. 粉丝数能解释多少传播量？（如果 R² 很高，说明议题热度就是头部号决定的）
    2. 男性和女性发的帖，传播量和被骂率差多少？
    3. 我们那张六话题词表在这批数据上命中多少？

    python -m scripts.probe_swsr

产物 data/external/swsr_report.json
"""
from __future__ import annotations

import csv
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

EXT = ROOT / "data" / "external"
OUT = EXT / "swsr_report.json"


def rows(name: str) -> list[dict]:
    with open(EXT / name, encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def num(v, d=0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return d


def spearman(xs: list[float], ys: list[float]) -> float:
    """秩相关。不装 scipy，手算。"""
    n = len(xs)
    if n < 3:
        return 0.0

    def rank(v):
        order = sorted(range(n), key=lambda i: v[i])
        r = [0.0] * n
        i = 0
        while i < n:
            j = i
            while j + 1 < n and v[order[j + 1]] == v[order[i]]:
                j += 1
            avg = (i + j) / 2 + 1
            for k in range(i, j + 1):
                r[order[k]] = avg
            i = j + 1
        return r

    rx, ry = rank(xs), rank(ys)
    mx, my = sum(rx) / n, sum(ry) / n
    cov = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    vx = math.sqrt(sum((a - mx) ** 2 for a in rx))
    vy = math.sqrt(sum((b - my) ** 2 for b in ry))
    return cov / (vx * vy) if vx and vy else 0.0


def log_fit(xs: list[float], ys: list[float]) -> tuple[float, float, float]:
    """log(y) = a + b·log(x)，返回 (b, r, n)。只留 y>0 且 x>0。"""
    pts = [(math.log(x), math.log(y)) for x, y in zip(xs, ys) if x > 0 and y > 0]
    n = len(pts)
    if n < 5:
        return 0.0, 0.0, n
    mx = sum(p[0] for p in pts) / n
    my = sum(p[1] for p in pts) / n
    sxx = sum((p[0] - mx) ** 2 for p in pts)
    sxy = sum((p[0] - mx) * (p[1] - my) for p in pts)
    syy = sum((p[1] - my) ** 2 for p in pts)
    b = sxy / sxx if sxx else 0.0
    r = sxy / math.sqrt(sxx * syy) if sxx and syy else 0.0
    return b, r, n


def bucket(v: float) -> str:
    for hi, name in ((1e3, "1千以下"), (1e4, "1千~1万"), (1e5, "1万~10万"),
                     (1e6, "10万~100万"), (1e7, "100万~1000万"), (float("inf"), "1000万以上")):
        if v < hi:
            return name
    return "1000万以上"


def main() -> int:
    wb = rows("SexWeibo.csv")
    cm = rows("SexComment.csv")
    print(f"微博 {len(wb)} · 评论 {len(cm)}")

    # ---- 1. 粉丝数 → 传播量
    fan = [num(r["user_follower"]) for r in wb]
    rep = [num(r["weibo_repost"]) for r in wb]
    cmt = [num(r["weibo_comment"]) for r in wb]
    lk = [num(r["weibo_like"]) for r in wb]

    print("\n=== 1. 粉丝数 vs 传播量")
    print(f"  粉丝 median {sorted(fan)[len(fan)//2]:,.0f} · max {max(fan):,.0f}")
    print(f"  转发 median {sorted(rep)[len(rep)//2]:,.0f} · max {max(rep):,.0f}")
    print(f"  评论 median {sorted(cmt)[len(cmt)//2]:,.0f} · max {max(cmt):,.0f}")
    b, r, n = log_fit(fan, rep)
    print(f"  log(转) ~ log(粉)：斜率 {b:.3f} · r = {r:.3f} · n = {n}")
    b2, r2, n2 = log_fit(fan, cmt)
    print(f"  log(评) ~ log(粉)：斜率 {b2:.3f} · r = {r2:.3f} · n = {n2}")
    b3, r3, n3 = log_fit(fan, lk)
    print(f"  log(赞) ~ log(粉)：斜率 {b3:.3f} · r = {r3:.3f} · n = {n3}")
    print(f"  R²（转发）= {r*r:.3f} — 粉丝数能解释 {r*r*100:.0f}% 的传播量")

    # ---- 2. 按粉丝分档
    by = defaultdict(lambda: {"n": 0, "rep": [], "cmt": [], "lk": []})
    for r_, a, b_, c_ in zip(wb, rep, cmt, lk):
        k = bucket(num(r_["user_follower"]))
        d = by[k]
        d["n"] += 1
        d["rep"].append(a)
        d["cmt"].append(b_)
        d["lk"].append(c_)
    print("\n=== 2. 按粉丝分档")
    order = ["1千以下", "1千~1万", "1万~10万", "10万~100万", "100万~1000万", "1000万以上"]
    for k in order:
        if k not in by:
            continue
        d = by[k]
        med = lambda v: sorted(v)[len(v) // 2] if v else 0   # noqa: E731
        print(f"  {k:<12} n={d['n']:<5} 转中位 {med(d['rep']):>6.0f} · "
              f"评中位 {med(d['cmt']):>6.0f} · 赞中位 {med(d['lk']):>7.0f}")

    # ---- 3. 性别
    print("\n=== 3. 性别")
    for g in ("女", "男", ""):
        sub = [(num(r["user_follower"]), num(r["weibo_repost"]), num(r["weibo_comment"]))
               for r in wb if (r["user_gender"] or "") == g]
        if not sub:
            continue
        med = lambda i: sorted(x[i] for x in sub)[len(sub) // 2]   # noqa: E731
        print(f"  {g or '未填':<4} n={len(sub):<5} 粉中位 {med(0):>10,.0f} · "
              f"转中位 {med(1):>5.0f} · 评中位 {med(2):>5.0f}")

    # ---- 4. 评论标注
    lab = Counter(r["label"] for r in cm)
    cat = Counter(r["category"] for r in cm if r["label"] == "1")
    tgt = Counter(r["target"] for r in cm if r["label"] == "1")
    print("\n=== 4. 评论标注")
    print(f"  label: {dict(lab)}")
    print(f"  歧视类: {dict(cat)}")
    print(f"  对象: {dict(tgt)}")
    # 每条微博被骂率
    per = defaultdict(lambda: [0, 0])
    for r in cm:
        d = per[r["weibo_id"]]
        d[0] += 1
        d[1] += 1 if r["label"] == "1" else 0
    rates = [v[1] / v[0] for v in per.values() if v[0] >= 5]
    if rates:
        rates.sort()
        print(f"  被骂率（评论>=5 的 {len(rates)} 条微博）："
              f"中位 {rates[len(rates)//2]:.1%} · p90 {rates[int(len(rates)*0.9)]:.1%}")

    # ---- 5. 我们的六话题词表命中
    from src.dogwhistle import GROUPS, match
    hits = Counter()
    for r in wb:
        t = r["weibo_text"] or ""
        for g in GROUPS:
            m = match(t, g)
            if m:
                hits[f"{g}:{m}"] += 1
    print("\n=== 5. 六话题词表在 SWSR 上")
    for k, v in sorted(hits.items(), key=lambda x: -x[1])[:14]:
        print(f"  {k:<18}{v:>5}")
    total_hit = sum(v for k, v in hits.items() if k.endswith(":hit"))
    print(f"  hit 合计 {total_hit} / {len(wb)} = {total_hit / len(wb):.1%}")

    OUT.write_text(json.dumps({
        "weibo": len(wb), "comment": len(cm),
        "log_fit": {"repost": {"slope": b, "r": r, "n": n, "r2": r ** 2},
                    "comment": {"slope": b2, "r": r2, "n": n2, "r2": r2 ** 2},
                    "like": {"slope": b3, "r": r3, "n": n3, "r2": r3 ** 2}},
        "label": dict(lab), "category": dict(cat), "target": dict(tgt),
        "vocab_hits": dict(hits),
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n→ {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
