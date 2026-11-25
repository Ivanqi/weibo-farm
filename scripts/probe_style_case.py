"""样式漂移抽查：把漂移最大和最小的账号正文打出来，看是不是真「换人」。

只看数字没有意义 —— 0.53 这个中位数是你自己的基线，
不知道 2.5 是「换了个人写」还是「他那天开始用 iPhone 发博」。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.probe_style import (  # noqa: E402
    FEATS, _ts, halves, drift, feats_of, split_halves, vector,
)

ACC = Path("data/corpus/accounts.jsonl")


def load() -> list[dict]:
    out = []
    raw = ACC.read_text(encoding="utf-8", errors="replace").split("\n")
    for line in raw:
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        texts = [t for t in (r.get("texts") or []) if (t or "").strip()]
        if len(texts) < 10:
            continue
        out.append({"uid": str(r.get("uid")), "texts": texts,
                    "times": r.get("times") or []})
    return out


def strip_tags(t: str) -> str:
    import re
    t = re.sub(r"<[^>]+>", "", t or "")
    t = re.sub(r"#[^#]{1,40}#", "", t)
    t = re.sub(r"https?://\S+", "", t)
    return re.sub(r"\s+", " ", t).strip()


def show(r: dict, d: dict, n: int = 4) -> None:
    """`split_halves` 返回的两半已按时间排好，直接取头尾即可。"""
    a, b = split_halves(r["texts"], r["times"])
    print(f"\n{'=' * 74}")
    print(f"uid {r['uid']}  z距 {d['dist']:.3f}  跨度 {d['span']:.0f} 天  "
          f"前后 {len(a)}/{len(b)} 条  主变 {d['top_dim']}")
    print(f"\n  ── 前半（最早 {n} 条）──")
    for t in a[:n]:
        print(f"   {strip_tags(t)[:110]}")
    print(f"\n  ── 后半（最晚 {n} 条）──")
    for t in b[-n:]:
        print(f"   {strip_tags(t)[:110]}")
    va, vb = vector(a), vector(b)
    print(f"\n  ── 10 个特征（前半 → 后半）──")
    for k in FEATS:
        if k in va and k in vb:
            mark = "  ←" if k == d["top_dim"] else ""
            print(f"   {k:<8}{va[k][0]:>12.4f} → {vb[k][0]:>12.4f}{mark}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=4, help="看几个（最大 + 最小各一半）")
    ap.add_argument("--min-span", type=float, default=30.0)
    ap.add_argument("--texts", type=int, default=4, help="每半段打印几条正文")
    a = ap.parse_args()

    rows = load()
    stage, mu, sd = [], {}, {}
    for r in rows:
        va, vb, na, nb, span = halves(r["texts"], r["times"])
        if not va or not vb or span < a.min_span:
            continue
        stage.append({"r": r, "va": va, "vb": vb, "span": span})
    if not stage:
        print("没有可用账号")
        return 1
    import math
    for k in FEATS:
        vals = ([x["va"][k][0] for x in stage if k in x["va"]]
                + [x["vb"][k][0] for x in stage if k in x["vb"]])
        if not vals:
            continue
        m = sum(vals) / len(vals)
        mu[k] = m
        sd[k] = math.sqrt(sum((v - m) ** 2 for v in vals) / len(vals)) or 1.0

    scored = []
    for x in stage:
        d = drift(x["va"], x["vb"], mu, sd)
        if not d:
            continue
        d["span"] = x["span"]
        scored.append((d["dist"], x["r"], d))
    scored.sort(key=lambda z: -z[0])

    print(f"可用账号 {len(scored)} 个（跨度 ≥{a.min_span:g} 天）")
    half = max(1, a.n // 2)
    print(f"\n{'#' * 74}\n# 漂移最大 {half} 个\n{'#' * 74}")
    for _, r, d in scored[:half]:
        show(r, d, a.texts)
    print(f"\n\n{'#' * 74}\n# 漂移最小 {half} 个（对照组）\n{'#' * 74}")
    for _, r, d in scored[-half:]:
        show(r, d, a.texts)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
