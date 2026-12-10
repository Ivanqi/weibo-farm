"""框架判定的验收（R30：判据上线前必须报准确率/精确率/召回率）。

```
"$PY" -m scripts.framework_eval                      # 用默认验收集
"$PY" -m scripts.framework_eval --show 8             # 再加每类 8 条错例
```

验收集 = `data/framework/labels.jsonl`（人工标的 200 条，用户 2026-12-10 标完）。
只统计 `label` 在 `framework.LABELS` 里的行；`skip` 不进分母（R7）。
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from src import framework as FW

ROOT = Path(__file__).resolve().parents[1]
GOLD = ROOT / "data" / "framework" / "labels.jsonl"


def load(path: Path) -> list[dict]:
    out = []
    for ln in path.read_text(encoding="utf-8").splitlines():
        ln = ln.strip()
        if not ln:
            continue
        try:
            r = json.loads(ln)
        except json.JSONDecodeError:
            continue
        if str(r.get("label") or "") in FW.LABELS:
            out.append(r)
    return out


def score(rows: list[dict], key: str = "pred") -> dict:
    n = len(rows)
    ok = sum(1 for r in rows if r.get("label") == r.get(key))
    per = {}
    for k in FW.LABELS:
        tp = sum(1 for r in rows if r.get("label") == k and r.get(key) == k)
        fp = sum(1 for r in rows if r.get("label") != k and r.get(key) == k)
        fn = sum(1 for r in rows if r.get("label") == k and r.get(key) != k)
        per[k] = {
            "n": tp + fn,
            "p": round(tp / (tp + fp), 3) if tp + fp else 0.0,
            "r": round(tp / (tp + fn), 3) if tp + fn else 0.0,
            "tp": tp, "fp": fp, "fn": fn,
        }
    return {"n": n, "acc": round(ok / n, 3) if n else 0.0, "per": per}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gold", default=str(GOLD))
    ap.add_argument("--show", type=int, default=0, help="每类打印几条错例")
    a = ap.parse_args(argv)

    rows = load(Path(a.gold))
    if not rows:
        print("验收集为空：%s" % a.gold)
        return 1
    for r in rows:
        r["pred"] = FW.predict(str(r.get("text") or ""))["label"]
    st = score(rows)
    print("验收集 %d 条（人工标）· 规则版准确率 **%.0f%%**" % (st["n"], st["acc"] * 100))
    print("")
    print("| 框架 | 样本 | 精确率 | 召回率 |")
    print("|---|---|---|---|")
    for k in FW.LABELS:
        v = st["per"][k]
        print("| %s | %d | %.2f | %.2f |" % (FW.CN[k], v["n"], v["p"], v["r"]))
    cm = Counter((r["label"], r["pred"]) for r in rows if r["label"] != r["pred"])
    if cm:
        print("")
        print("错得最多的五种（人工 → 规则）：")
        for (h, p), c in cm.most_common(5):
            print("  %s → %s  %d 条" % (FW.CN.get(h, h), FW.CN.get(p, p), c))
    if a.show:
        for k in FW.LABELS:
            bad = [r for r in rows if r["label"] == k and r["pred"] != k][: a.show]
            if not bad:
                continue
            print("")
            print("=== 人工=%s 判错 %d 例 ===" % (FW.CN[k], len(bad)))
            for r in bad:
                t = " ".join(str(r.get("text") or "").split())[:110]
                print("  [%s] %s" % (FW.CN.get(r["pred"], r["pred"]), t))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
