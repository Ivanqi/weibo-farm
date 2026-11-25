"""把 urank 这条线索钉死：它是不是又一个粉丝数的代理变量？

分层表里唯一在大粉桶还有区分力的是 `urank<15`：
  1万-10万桶 AUC 0.76 · 10万+ 桶 AUC 0.81

但也可能是「大粉号 urank 天然高」，那它还是粉丝的代理。要验三件事：

1. urank 与 followers 的相关性（Spearman）
2. 在 urank 分层内部，两组还有没有差异
3. 我们自己 446 个号的 urank 分布长什么样（能不能对上）
"""
from __future__ import annotations

import ast
import csv
import io
import json
import statistics as st
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.profile import parse_count

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "data" / "botset" / "weibo_dataset.csv"


def load() -> list[dict]:
    raw = SRC.read_text(encoding="utf-8-sig", errors="replace")
    rows = list(csv.DictReader(io.StringIO(raw)))
    out = []
    for r in rows:
        out.append({
            "uid": str(r.get("uid") or "").strip(),
            "label": int(r.get("label") or 0),
            "followers": parse_count(r.get("followers_count")),
            "follow": parse_count(r.get("follow_count")),
            "statuses": parse_count(r.get("statuses_count")),
            "urank": parse_count(r.get("urank")),
            "mbrank": parse_count(r.get("mbrank")),
            "mbtype": parse_count(r.get("mbtype")),
            "vtype": parse_count(r.get("verified_type")),
        })
    return out


def spearman(x: list[float], y: list[float]) -> float:
    n = len(x)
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

    rx, ry = rank(x), rank(y)
    mx, my = st.mean(rx), st.mean(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    dx = sum((a - mx) ** 2 for a in rx) ** 0.5
    dy = sum((b - my) ** 2 for b in ry) ** 0.5
    return num / (dx * dy) if dx and dy else 0.0


def auc(pos: list[float], neg: list[float]) -> float:
    if not pos or not neg:
        return 0.5
    w = 0.0
    for p in pos:
        for n in neg:
            if p > n:
                w += 1
            elif p == n:
                w += 0.5
    return w / (len(pos) * len(neg))


def main() -> None:
    data = load()
    bots = [d for d in data if d["label"] == 1]
    humans = [d for d in data if d["label"] == 0]

    # ── 一、urank 与 followers 的相关性 ──────────────────────
    print("=" * 78)
    print("一、urank 与其它指标的相关性（全体 568）")
    print("=" * 78)
    ur = [d["urank"] for d in data]
    for k in ("followers", "follow", "statuses", "mbrank", "mbtype"):
        v = [d[k] for d in data]
        print(f"  urank vs {k:<12} Spearman {spearman(ur, v):+.3f}")

    print("\n分组看：")
    for grp, name in ((bots, "水军"), (humans, "真人")):
        ur = [d["urank"] for d in grp]
        fo = [d["followers"] for d in grp]
        print(f"  {name}：urank vs followers Spearman {spearman(ur, fo):+.3f}")

    # ── 二、urank 分布 ──────────────────────────────────────
    print("\n" + "=" * 78)
    print("二、urank 分布")
    print("=" * 78)
    for grp, name in ((bots, "水军"), (humans, "真人")):
        v = sorted(d["urank"] for d in grp)
        n = len(v)
        print(f"  {name} n={n}: p10 {v[int(.1*n)]} · p25 {v[int(.25*n)]} · "
              f"p50 {v[int(.5*n)]} · p75 {v[int(.75*n)]} · p90 {v[int(.9*n)]} · max {v[-1]}")
        c = Counter(v)
        print(f"    取值 Top8: {c.most_common(8)}")

    # ── 三、在 urank 分层内部，还有没有差异 ──────────────────
    print("\n" + "=" * 78)
    print("三、urank 分层内部：其它特征还剩多少（反向验证）")
    print("=" * 78)
    print(f"{'urank 段':<12}{'水军数':>7}{'真人数':>7}{'粉丝中位(水)':>13}{'粉丝中位(真)':>13}")
    for lo, hi in [(0, 5), (5, 10), (10, 15), (15, 25), (25, 50), (50, 10**9)]:
        b = [d for d in bots if lo <= d["urank"] < hi]
        h = [d for d in humans if lo <= d["urank"] < hi]
        if not b or not h:
            continue
        mb = st.median([d["followers"] for d in b])
        mh = st.median([d["followers"] for d in h])
        seg = f"{lo}-{hi}" if hi < 10**9 else f"{lo}+"
        print(f"{seg:<12}{len(b):>7}{len(h):>7}{mb:>13,.0f}{mh:>13,.0f}")

    # urank 桶内，粉丝数的 AUC
    print("\n在 urank<15 的集合里，粉丝数还有多少区分力：")
    sub = [d for d in data if d["urank"] < 15]
    pos = [-d["followers"] for d in sub if d["label"] == 1]
    neg = [-d["followers"] for d in sub if d["label"] == 0]
    print(f"  n={len(sub)}（水军 {len(pos)} / 真人 {len(neg)}）· -粉丝数 AUC {auc(pos, neg):.3f}")

    print("\n在 urank>=25 的集合里：")
    sub = [d for d in data if d["urank"] >= 25]
    pos = [-d["followers"] for d in sub if d["label"] == 1]
    neg = [-d["followers"] for d in sub if d["label"] == 0]
    print(f"  n={len(sub)}（水军 {len(pos)} / 真人 {len(neg)}）· -粉丝数 AUC {auc(pos, neg):.3f}")

    # ── 四、我们自己 446 个号的 urank ───────────────────────
    print("\n" + "=" * 78)
    print("四、我们自己 446 个号的 urank 分布（对照）")
    print("=" * 78)
    p = ROOT / "data" / "corpus" / "posts.jsonl"
    uids = {}
    for line in p.read_text(encoding="utf-8", errors="replace").split("\n"):
        if not line.strip():
            continue
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            continue
        u = str(d.get("uid") or "")
        if u and u not in uids:
            uids[u] = parse_count(d.get("urank"))
    vals = list(uids.values())
    if vals:
        v = sorted(vals)
        n = len(v)
        print(f"  n={n} 唯一账号 · p10 {v[int(.1*n)]} · p25 {v[int(.25*n)]} · "
              f"p50 {v[int(.5*n)]} · p75 {v[int(.75*n)]} · p90 {v[int(.9*n)]} · max {v[-1]}")
        c = Counter(v)
        print(f"  取值 Top10: {c.most_common(10)}")
        print(f"  urank=0 占 {c.get(0,0)/n:.1%} · >=25 占 {sum(1 for x in vals if x>=25)/n:.1%}")

    # ── 五、结论用的数字 ────────────────────────────────────
    print("\n" + "=" * 78)
    print("五、如果只用 urank<15 做判据（全量 568）")
    print("=" * 78)
    tp = sum(1 for d in bots if d["urank"] < 15)
    fp = sum(1 for d in humans if d["urank"] < 15)
    print(f"  召回 {tp/len(bots):.3f} · 精确 {tp/max(1,tp+fp):.3f} · 误伤 {fp} · 命中 {tp}")
    print("\n与「粉丝<20万」组合（且/或）：")
    for name, fn in [
        ("urank<15 且 粉丝<20万", lambda d: d["urank"] < 15 and d["followers"] < 200_000),
        ("urank<15 或 粉丝<20万", lambda d: d["urank"] < 15 or d["followers"] < 200_000),
    ]:
        tp = sum(1 for d in bots if fn(d))
        fp = sum(1 for d in humans if fn(d))
        print(f"  {name:<24} 召回 {tp/len(bots):.3f} · 精确 {tp/max(1,tp+fp):.3f} · 误伤 {fp}")


if __name__ == "__main__":
    main()
