"""用「跨源配对集」评估引擎：这 49 条已被辟的断言，引擎能不能认出来。

## 为什么这个评估和之前的不同

之前的 golden 集（84 条）是人工标的「谣言 / 正常」，评的是**判定准确率**。
这里评的是**同一件事的两个方向**：同一条断言，有一批帖在传、有一批帖在辟，
引擎**能不能看出「这里有两拨人在说相反的话」**。

这比 golden 更接近真实使用场景——真实世界里你看到的从来不是「一条帖」，
而是「围绕一条断言的一批帖」。

## 判据

对每条断言的 `rumor` 帖构造 `Post` 列表，喂 `EarlyDetector.scan`，看：

    refuted / conflicting  → 引擎发现了矛盾（正确，因为确实有辟谣帖存在）
    unverified / plausible → 没发现（漏报）

对照组：只有传谣没有辟谣的 6 条，**应该判不出来**（没有矛盾可发现）。

## 一个必须说清的局限

`scan` 的事实库（`data/factlib/facts.json`）里本来就装着这些断言——
piyao 的断言和这里的断言是同一批。所以「refuted」有可能只是
**事实库命中**，不是引擎自己算出来的。所以下面把「命中哪个信号」也打出来。

用法：
    python -m scripts.eval_pairs
    python -m scripts.eval_pairs --limit 20
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.config import load  # noqa: E402
from src.early import EarlyDetector, FactBase  # noqa: E402
from src.rumor import Post  # noqa: E402

PAIRS = ROOT / "data" / "source_pair" / "pairs.jsonl"


def to_posts(rows: list[dict]) -> list[Post]:
    out = []
    for r in rows:
        out.append(Post(
            mid=r.get("mid") or "",
            uid=r.get("uid") or "",
            name=r.get("name") or "",
            verified_type=-1,
            text=r.get("text") or "",
            raw_time="",
            ts=0.0,
            reposts=int(r.get("reposts") or 0),
            comments=int(r.get("comments") or 0),
            likes=int(r.get("likes") or 0),
        ))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--min-rumor", type=int, default=1)
    args = ap.parse_args()

    if not PAIRS.exists():
        print(f"没有 {PAIRS}，先跑 python -m scripts.pair_sources")
        return
    rows = []
    with PAIRS.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
    both = [r for r in rows if r["rumor"] and r["debunk"]]
    rumor_only = [r for r in rows if r["rumor"] and not r["debunk"]]
    if args.limit:
        both = both[: args.limit]
        rumor_only = rumor_only[: args.limit]
    print(f"成对 {len(both)} 条 · 只有传谣 {len(rumor_only)} 条")

    cfg = load(str(ROOT / "config.yaml"))
    # `EarlyDetector` 的第一个参数是 **cfg 不是 FactBase** —— 传错不报错但
    # 会进 `cfg.path(...)` 分支，抛 `TypeError: 'WindowsPath' object is not callable`。
    det = EarlyDetector(cfg, FactBase(cfg.path("data/facts.yaml")))

    def run(rows_, label: str) -> Counter:
        c: Counter = Counter()
        detail = []
        for r in rows_:
            posts = to_posts(r["rumor"])
            if len(posts) < args.min_rumor:
                continue
            try:
                v = det.scan(posts, slug=r["claim"][:30], claim=r["claim"],
                             subject=r["claim"][:20])
            except Exception as e:  # noqa: BLE001
                c["error"] += 1
                continue
            c[v.stance] += 1
            keys = sorted({s.key for s in getattr(v, "signals", []) if getattr(s, "hit", False)})
            detail.append({
                "claim": r["claim"][:48], "stance": v.stance,
                "priority": round(v.priority, 2), "hits": keys,
                "n_rumor": r["n_rumor"], "n_debunk": r["n_debunk"],
            })
        print(f"\n[{label}] n={sum(c.values())}  {dict(c)}")
        if detail:
            cd = Counter(tuple(d["hits"]) for d in detail)
            print("  命中的信号组合：")
            for k, n in cd.most_common(6):
                print(f"    {n:>3}  {k or '(零命中)'}")
        return c, detail

    ca, da = run(both, "成对（只喂传谣帖）")

    # 关键对照组：**把辟谣帖也喂进去**。
    # L2 的现实输入是「围绕一条断言的一批帖」，里面既有传的也有辟的。
    # 如果只喂传谣帖就要求引擎「看出有辟谣」是不讲理的 —— 那部分信息不在输入里。
    mixed = []
    for r in both:
        mixed.append({**r, "rumor": (r["rumor"] + r["debunk"])[:16]})
    cc, dc = run(mixed, "成对（传谣 + 辟谣一起喂）")

    cb, db = run(rumor_only, "只有传谣（无辟谣）")

    n_a = sum(ca.values()) or 1
    caught = ca.get("refuted", 0) + ca.get("conflicting", 0)
    print(f"\n=== 结论 ===")
    print(f"只喂传谣帖：认出矛盾 {caught}/{n_a}（{caught / n_a * 100:.0f}%）")
    n_c = sum(cc.values()) or 1
    caught_c = cc.get("refuted", 0) + cc.get("conflicting", 0)
    print(f"辟谣帖也喂进去：认出矛盾 {caught_c}/{n_c}（{caught_c / n_c * 100:.0f}%）"
          f"  ← 这才是 L2 的真实输入")
    n_b = sum(cb.values()) or 1
    quiet_b = cb.get("unverified", 0) + cb.get("plausible", 0)
    print(f"对照组（无辟谣）：判成没证据 {quiet_b}/{n_b}（{quiet_b / n_b * 100:.0f}%）")

    out = ROOT / "data" / "source_pair" / "eval.json"
    out.write_text(json.dumps({"rumor_only_input": da, "mixed_input": dc,
                               "control": db, "counts": {
                                   "rumor_only_input": dict(ca),
                                   "mixed_input": dict(cc),
                                   "control": dict(cb)}},
                              ensure_ascii=False, indent=1),
                   encoding="utf-8", newline="\n")
    print(f"→ {out}")

    print("\n认出矛盾的样例：")
    for d in dc:
        if d["stance"] in ("refuted", "conflicting"):
            print(f"  {d['stance']:<12} {d['priority']:.2f}  [{d['claim']}]")
            print(f"      命中 {d['hits']}  （传 {d['n_rumor']} / 辟 {d['n_debunk']}）")
            break


if __name__ == "__main__":
    main()
