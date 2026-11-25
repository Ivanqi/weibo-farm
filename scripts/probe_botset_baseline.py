"""现成标注集能不能用来大规模测 —— 先把它的天花板量出来

## 手上有三个带标签的东西

    data/botset/weibo_dataset.csv   568 个微博号 · 274 水军 / 294 正常 · 16 个特征
    data/botset/z_label.csv         582,064 行，但只有 1,708 human + 292 bot 有标签
    data/botset/cresci/             Cresci 2017：genuine 3,475 号 / spambots 992 号
                                    —— **Twitter**，不是微博

## 这个脚本只做两件事

1. **单个特征的 AUC**：这 16 个特征里，哪一个自己就能分开 274 vs 294？
   如果没有一个能到 0.8，那这批数据本身就不适合当「大规模测试集」——
   我们的判据再准，也没法在一个线性不可分的特征空间里证明自己。

2. **命中率**：这 568 个 uid 里有几个在我们的图库（83,719 号）里。
   不在库里的号，账号层判据（注册时间 / 连转 / 重复转发）根本跑不了。

## 为什么不用 sklearn

本机没装。AUC 就是「正样本得分高于负样本的对数 / 总对数」，秩和公式
`AUC = (sum_ranks - n1(n1+1)/2) / (n1*n2)` 十行就写完，且不需要阈值。

用法：
    python -m scripts.probe_botset_baseline
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

CSV_PATH = ROOT / "data" / "botset" / "weibo_dataset.csv"
OUT = ROOT / "data" / "botset" / "baseline.json"

NUM_COLS = ["follow_count", "followers_count", "interact", "mbrank", "mbtype",
            "n_retwefeatuers", "n_topics", "n_weibo_infos", "n_weibos",
            "statuses_count", "urank", "verified", "verified_type",
            "verified_type_ext"]


def auc(pos: list[float], neg: list[float]) -> float:
    """秩和法的 AUC。0.5 = 随机，1.0 = 完全分开，<0.5 = 方向相反。"""
    if not pos or not neg:
        return 0.5
    combined = sorted([(v, 1) for v in pos] + [(v, 0) for v in neg])
    # 并列值取平均秩
    ranks: list[float] = [0.0] * len(combined)
    i = 0
    while i < len(combined):
        j = i
        while j + 1 < len(combined) and combined[j + 1][0] == combined[i][0]:
            j += 1
        avg = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[k] = avg
        i = j + 1
    r_pos = sum(r for r, (_, lab) in zip(ranks, combined) if lab == 1)
    n1, n2 = len(pos), len(neg)
    return (r_pos - n1 * (n1 + 1) / 2) / (n1 * n2)


def _f(s: str) -> float | None:
    s = (s or "").strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default=str(CSV_PATH))
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()

    p = Path(args.csv)
    if not p.exists():
        print(f"没有 {p}")
        return 1

    rows: list[dict] = []
    with p.open(encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            lab = (r.get("label") or "").strip()
            if lab not in ("0", "1"):
                continue
            rows.append(r)
    pos = [r for r in rows if r["label"].strip() == "1"]
    neg = [r for r in rows if r["label"].strip() == "0"]
    print(f"{p.name}: {len(rows)} 号 · 水军 {len(pos)} · 正常 {len(neg)}\n")

    print(f"{'特征':24} {'AUC':>7} {'水军中位':>12} {'正常中位':>12}  方向")
    print("-" * 68)
    res = {}
    for col in NUM_COLS:
        a = [_f(r.get(col)) for r in pos]
        b = [_f(r.get(col)) for r in neg]
        av = [x for x in a if x is not None]
        bv = [x for x in b if x is not None]
        if len(av) < 10 or len(bv) < 10:
            continue
        v = auc(av, bv)
        av.sort()
        bv.sort()
        ma, mb = av[len(av) // 2], bv[len(bv) // 2]
        arrow = "水军更大" if v > 0.55 else ("正常更大" if v < 0.45 else "—")
        res[col] = {"auc": v, "med_bot": ma, "med_human": mb}
        print(f"{col:24} {v:7.3f} {ma:12.1f} {mb:12.1f}  {arrow}")

    if res:
        best = max(res.items(), key=lambda kv: max(kv[1]["auc"], 1 - kv[1]["auc"]))
        raw = best[1]["auc"]
        v = max(raw, 1 - raw)
        print(f"\n最强单特征：{best[0]}  AUC {v:.3f}"
              f"（{'水军偏大' if raw > 0.5 else '正常偏大'}）")
        strong = [k for k, d in res.items() if max(d["auc"], 1 - d["auc"]) >= 0.80]
        print(f"AUC >= 0.80 的特征：{strong or '一个都没有'}")

    Path(args.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n→ {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
