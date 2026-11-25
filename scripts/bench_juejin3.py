"""在粉丝可比的子集上重算 —— 这是唯一不被人群偏斜污染的口径。

## 为什么

全量 568 样本里，真人粉丝中位 78.9 万、水军 126，差 6264 倍。
任何特征在这个集上都会显得准，因为两组根本不是一个物种。

真实场景是「粉丝 5 万的营销号 vs 粉丝 5 万的买量号」。
所以要看：**粉丝规模相近时，还剩多少区分力。**
"""
from __future__ import annotations

import ast
import csv
import io
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import archetype as A
from src.profile import parse_count

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "data" / "botset" / "weibo_dataset.csv"

RE_CODE = re.compile(r"[a-zA-Z]{1,6}\d{1,3}\s*$")
RE_CODE_NUM = re.compile(r"[\u4e00-\u9fa5]{2,}\d{2,4}\s*$")


def load() -> list[dict]:
    raw = SRC.read_text(encoding="utf-8-sig", errors="replace")
    rows = list(csv.DictReader(io.StringIO(raw)))
    out = []
    for r in rows:
        try:
            weibos = ast.literal_eval(r.get("n_weibos") or "[]")
        except (ValueError, SyntaxError):
            weibos = []
        if not isinstance(weibos, list):
            weibos = []
        out.append({
            "uid": str(r.get("uid") or "").strip(),
            "label": int(r.get("label") or 0),
            "weibos": [str(w) for w in weibos if isinstance(w, str)],
            "follow": parse_count(r.get("follow_count")),
            "followers": parse_count(r.get("followers_count")),
            "statuses": parse_count(r.get("statuses_count")),
            "urank": parse_count(r.get("urank")),
            "vtype": parse_count(r.get("verified_type")),
        })
    return out


def code_any(d: dict) -> bool:
    return any(RE_CODE.search(w) or RE_CODE_NUM.search(w) for w in d["weibos"])


def report_subset(data: list[dict], cap: int) -> None:
    sub = [d for d in data if d["followers"] < cap]
    bots = [d for d in sub if d["label"] == 1]
    humans = [d for d in sub if d["label"] == 0]
    print(f"\n{'='*78}")
    print(f"粉丝 < {cap:,} 的子集：{len(sub)} 条（水军 {len(bots)} / 真人 {len(humans)}）")
    print("=" * 78)
    if not bots or not humans:
        print("  一组为空，跳过")
        return

    def ev(name, fn):
        tp = sum(1 for d in bots if fn(d))
        fp = sum(1 for d in humans if fn(d))
        prec = tp / max(1, tp + fp)
        rec = tp / len(bots)
        f1 = 2 * prec * rec / max(1e-9, prec + rec)
        acc = (tp + len(humans) - fp) / len(sub)
        print(f"  {name:<30} 召回 {rec:.3f} 精确 {prec:.3f} F1 {f1:.3f} 准确 {acc:.3f}"
              f"（命中 {tp} 误伤 {fp}）")

    ev("编号后缀（单条即算）", code_any)
    ev("类型学已归类", lambda d: bool(A.classify(
        d["uid"], d["weibos"], d["vtype"], followers=d["followers"]).kinds))
    ev("类型学未归类", lambda d: not A.classify(
        d["uid"], d["weibos"], d["vtype"], followers=d["followers"]).kinds)
    ev("粉丝<1万", lambda d: d["followers"] < 10000)
    ev("urank<15", lambda d: d["urank"] < 15)
    ev("微博数<500", lambda d: d["statuses"] < 500)
    ev("编号 或 未归类", lambda d: code_any(d) or not A.classify(
        d["uid"], d["weibos"], d["vtype"], followers=d["followers"]).kinds)


def main() -> None:
    data = load()
    for cap in (200_000, 50_000, 10_000):
        report_subset(data, cap)

    # 粉丝分布对照
    print(f"\n{'='*78}")
    print("粉丝数分布（看两组到底有多少重叠）")
    print("=" * 78)
    bots = sorted(d["followers"] for d in data if d["label"] == 1)
    humans = sorted(d["followers"] for d in data if d["label"] == 0)
    for name, v in (("水军", bots), ("真人", humans)):
        n = len(v)
        print(f"  {name} n={n}: "
              f"min {v[0]} · p10 {v[int(.1*n)]} · p25 {v[int(.25*n)]} · "
              f"p50 {v[int(.5*n)]} · p75 {v[int(.75*n)]} · p90 {v[int(.9*n)]} · max {v[-1]}")

    # 重叠区间
    b_lo, b_hi = bots[0], bots[-1]
    h_lo, h_hi = humans[0], humans[-1]
    ov_lo, ov_hi = max(b_lo, h_lo), min(b_hi, h_hi)
    print(f"\n  重叠区间 [{ov_lo:,}, {ov_hi:,}]")
    if ov_hi > ov_lo:
        nb = sum(1 for x in bots if ov_lo <= x <= ov_hi)
        nh = sum(1 for x in humans if ov_lo <= x <= ov_hi)
        print(f"  落在这个区间：水军 {nb} 个 / 真人 {nh} 个")
        print(f"  区间内水军占比 {nb/(nb+nh):.1%}（若接近 50% 说明完全不可分）")


if __name__ == "__main__":
    main()
