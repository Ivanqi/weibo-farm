"""把 `data/graph/` 里抓过的账号汇总成分布，用来定阈值。

这个脚本存在的理由：上一轮（README「拿 Cresci-2017 验证」那节）我拿 5 个微博
账号量 CV，其中一个是「媒体号样本 27 条 / 跨度 0.4 天 / CV 1.14」——那 27 条是
10 小时内连着发的，根本不是正常节奏，是个坏样本。就凭它我下了「阈值搬不过来」
的结论。

现在按 Cresci 的口径（每号最近 30 条）抓多了，重算一遍。

用法：
    bash scripts/env.sh
    "$PY" -u scripts/graph_summary.py
"""
from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src import graph as G     # noqa: E402

# Cresci-2017 实测（scripts/probe_botrhythm.py，窗口 = 每号最后 30 条）
CRESCI = {
    "human": {"n": 1082, "p25": 1.44, "median": 1.78, "p75": 2.24, "lt_13": 0.169, "lt_17": 0.459},
    "bot":   {"n": 991,  "p25": 0.94, "median": 1.05, "p75": 1.19, "lt_13": 0.869, "lt_17": 0.971},
}


def q(arr, p):
    if not arr:
        return None
    s = sorted(arr)
    return round(s[min(len(s) - 1, int(p * len(s)))], 3)


def share(arr, fn):
    return round(sum(1 for v in arr if fn(v)) / len(arr), 3) if arr else None


def main() -> int:
    store = G.GraphStore(ROOT / "data" / "graph")
    accts = [a for a in store.accounts.values() if a.n >= 4]
    print(f"图存储里有 {len(store.accounts)} 个账号，其中 {len(accts)} 个能算 CV\n")
    if not accts:
        print("先去跑 scripts/graph_build.py 抓几个账号")
        return 2

    cvs, unis, rrs, urs = [], [], [], []
    print(f"{'账号':<20}{'条数':>5}{'跨度天':>7}{'CV':>7}{'全转发':>7}{'文案重复':>9}{'urank':>6}")
    print("-" * 72)
    for a in sorted(accts, key=lambda x: G.cadence_cv(x.posts) or 99):
        cv = G.cadence_cv(a.posts)
        span = (max(a.posts) - min(a.posts)) / 86400 if a.posts else 0
        uni = G.text_uniformity(a.texts)
        if cv is not None:
            cvs.append(cv)
        if uni is not None:
            unis.append(uni)
        rrs.append(a.repost_ratio)
        if a.urank:
            urs.append(a.urank)
        print(f"{a.name[:18]:<20}{a.n:>5}{span:>7.1f}"
              f"{(cv if cv is not None else 0):>7.2f}"
              f"{'是' if a.repost_ratio >= 0.99 else '否':>7}"
              f"{(f'{uni:.0%}' if uni is not None else '—'):>9}{a.urank:>6}")

    print()
    print("=" * 72)
    print("账号级节奏 CV：微博真人 vs Cresci 两个群体")
    print("-" * 72)
    print(f"{'来源':<22}{'n':>5}{'p25':>8}{'中位':>8}{'p75':>8}{'<1.3':>8}{'<1.7':>8}")
    print(f"{'微博（本轮实测）':<20}{len(cvs):>7}{q(cvs, .25):>8}{q(cvs, .5):>8}"
          f"{q(cvs, .75):>8}{share(cvs, lambda v: v < 1.3):>8.1%}{share(cvs, lambda v: v < 1.7):>8.1%}")
    for g, r in CRESCI.items():
        print(f"{'Cresci ' + g:<22}{r['n']:>5}{r['p25']:>8}{r['median']:>8}{r['p75']:>8}"
              f"{r['lt_13']:>8.1%}{r['lt_17']:>8.1%}")

    print()
    print("=" * 72)
    print("另一组量（微博真人基线，同样没有水军正例对照）")
    print("-" * 72)
    print(f"  纯转发占比     中位 {q(rrs, .5)}｜timeline 全是转发 {share(rrs, lambda v: v >= 0.99):.0%}"
          f"｜≥80% {share(rrs, lambda v: v >= 0.8):.0%}")
    if unis:
        print(f"  文案自重复度   中位 {q(unis, .5)}｜≥50% {share(unis, lambda v: v >= 0.5):.0%}")
    if urs:
        from collections import Counter
        c = Counter(urs)
        print(f"  urank          中位 {q(urs, .5)}｜{len(c)} 个不同取值｜最常见的 {c.most_common(1)[0]}"
              f"（占 {c.most_common(1)[0][1]/len(urs):.0%}）")
        print(f"                 0 占 {sum(1 for u in urs if u == 0)/len(urs):.0%}"
              f"｜48 占 {sum(1 for u in urs if u == 48)/len(urs):.0%}")

    print()
    print("=" * 72)
    print("用 CV 判水军时，这段微博样本会被怎么切")
    print("-" * 72)
    for th in (1.1, 1.3, 1.5, 1.7):
        print(f"  CV < {th:<4} 微博样本命中 {share(cvs, lambda v, t=th: v < t):>6.1%}"
              f"｜Cresci 真人误伤 {[0.104,0.169,0.297,0.459][[1.1,1.3,1.5,1.7].index(th)]:>5.1%}"
              f"｜Cresci 水军召回 {[0.741,0.869,0.941,0.971][[1.1,1.3,1.5,1.7].index(th)]:>5.1%}")

    outp = ROOT / "data" / "graph" / "summary.json"
    outp.write_text(json.dumps({
        "weibo": {"n": len(cvs), "p25": q(cvs, .25), "median": q(cvs, .5), "p75": q(cvs, .75),
                  "lt_13": share(cvs, lambda v: v < 1.3), "lt_17": share(cvs, lambda v: v < 1.7)},
        "repost_ratio": {"median": q(rrs, .5), "all": share(rrs, lambda v: v >= 0.99)},
        "text_uniformity": {"median": q(unis, .5),
                            "ge_50": share(unis, lambda v: v >= 0.5)},
        "urank": {"median": q(urs, .5), "distinct": len(set(urs))},
        "cresci": CRESCI,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n落盘 {outp}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
