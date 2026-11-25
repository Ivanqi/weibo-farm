"""分层验证：控制粉丝规模后，各特征还剩多少区分力。

这是判断「一个特征是不是只是粉丝数的代理变量」的唯一办法。

做法：按粉丝数分桶，在每个桶内部算特征命中率。
如果桶内两组命中率相近 → 该特征只是粉丝数的代理，零独立信息。
如果桶内仍有差异 → 该特征有独立信号。

再算一个更硬的量：**桶内 AUC**。AUC 0.5 = 零区分力，0.7 以上才算有。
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
        d = {
            "uid": str(r.get("uid") or "").strip(),
            "label": int(r.get("label") or 0),
            "weibos": [str(w) for w in weibos if isinstance(w, str)],
            "follow": parse_count(r.get("follow_count")),
            "followers": parse_count(r.get("followers_count")),
            "statuses": parse_count(r.get("statuses_count")),
            "urank": parse_count(r.get("urank")),
            "vtype": parse_count(r.get("verified_type")),
        }
        v = A.classify(d["uid"], d["weibos"], d["vtype"], followers=d["followers"])
        d["labelled"] = bool(v.kinds)
        d["code"] = any(RE_CODE.search(w) or RE_CODE_NUM.search(w) for w in d["weibos"])
        out.append(d)
    return out


BUCKETS = [(0, 100), (100, 1000), (1000, 10000), (10000, 100000), (100000, 10**9)]


def auc(pos: list[float], neg: list[float]) -> float:
    """Mann-Whitney U / AUC。0.5 = 随机。"""
    if not pos or not neg:
        return 0.5
    wins = 0.0
    for p in pos:
        for n in neg:
            if p > n:
                wins += 1
            elif p == n:
                wins += 0.5
    return wins / (len(pos) * len(neg))


def main() -> None:
    data = load()
    print(f"样本 {len(data)}\n")

    feats = {
        "类型学已归类": lambda d: 1.0 if d["labelled"] else 0.0,
        "编号后缀": lambda d: 1.0 if d["code"] else 0.0,
        "urank<15": lambda d: 1.0 if d["urank"] < 15 else 0.0,
        "微博数<500": lambda d: 1.0 if d["statuses"] < 500 else 0.0,
        "关注数<300": lambda d: 1.0 if d["follow"] < 300 else 0.0,
    }

    print("=" * 92)
    print("分层：每个粉丝桶内，特征命中率（水军 | 真人）与桶内 AUC")
    print("=" * 92)
    hdr = f"{'特征':<14}"
    for lo, hi in BUCKETS:
        lbl = f"{lo}-{hi}" if hi < 10**9 else f"{lo}+"
        hdr += f"{lbl:>20}"
    print(hdr)
    print("-" * 92)

    for fname, fn in feats.items():
        line = f"{fname:<14}"
        for lo, hi in BUCKETS:
            sub = [d for d in data if lo <= d["followers"] < hi]
            bots = [fn(d) for d in sub if d["label"] == 1]
            humans = [fn(d) for d in sub if d["label"] == 0]
            if len(bots) < 5 or len(humans) < 5:
                line += f"{'—':>20}"
                continue
            a = sum(bots) / len(bots)
            b = sum(humans) / len(humans)
            u = auc(bots, humans)
            line += f"{a:>7.0%}|{b:>6.0%}|{u:>4.2f}  "
        print(line)
    print("\n（每格：水军命中 | 真人命中 | 桶内 AUC）")

    # 全局 AUC（不分层）
    print("\n" + "=" * 92)
    print("全局 AUC（不做分层，也就是论文口径）")
    print("=" * 92)
    for fname, fn in feats.items():
        pos = [fn(d) for d in data if d["label"] == 1]
        neg = [fn(d) for d in data if d["label"] == 0]
        print(f"  {fname:<14} AUC {auc(pos, neg):.3f}")

    print("\n" + "=" * 92)
    print("对照：粉丝数本身的 AUC")
    print("=" * 92)
    pos = [-d["followers"] for d in data if d["label"] == 1]
    neg = [-d["followers"] for d in data if d["label"] == 0]
    print(f"  -粉丝数 AUC {auc(pos, neg):.3f}（粉丝越少越像水军）")

    # 只看粉丝 <20 万的子集
    sub = [d for d in data if d["followers"] < 200_000]
    print(f"\n  粉丝<20万子集 n={len(sub)}：")
    for fname, fn in feats.items():
        pos = [fn(d) for d in sub if d["label"] == 1]
        neg = [fn(d) for d in sub if d["label"] == 0]
        print(f"    {fname:<14} AUC {auc(pos, neg):.3f}")

    # 组合：编号 或 未归类
    print("\n" + "=" * 92)
    print("组合 AUC（粉丝<20万子集）")
    print("=" * 92)
    for name, fn in [
        ("编号 或 未归类", lambda d: 1.0 if (d["code"] or not d["labelled"]) else 0.0),
        ("编号 且 未归类", lambda d: 1.0 if (d["code"] and not d["labelled"]) else 0.0),
        ("编号 或 urank<15", lambda d: 1.0 if (d["code"] or d["urank"] < 15) else 0.0),
    ]:
        pos = [fn(d) for d in sub if d["label"] == 1]
        neg = [fn(d) for d in sub if d["label"] == 0]
        tp = sum(pos); fp = sum(neg)
        prec = tp / max(1, tp + fp); rec = tp / max(1, len(pos))
        print(f"  {name:<18} AUC {auc(pos, neg):.3f} · 召回 {rec:.3f} · 精确 {prec:.3f}")


if __name__ == "__main__":
    main()
