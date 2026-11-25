"""六个狗哨话题的尖峰全查一遍：涨了的那几个月，到底是什么事。

上一轮只查了「月经 2024-11」（卫生巾塌房）。这一轮把六个话题的**所有**尖峰
都拉出来，逐个看按天分布 + 高频片段 + 账号集中度，回答一个问题：

    涨了 = 水军，这个等式成不成立？

做法：
  1. 扫 data/spammersd/texts.txt（485 万条，ts 是 epoch 秒 —— 不是日期字符串）
  2. 每个话题按 src/dogwhistle.match() 命中
  3. 算月度份额（每万帖）、中位、peaks()
  4. 对每个尖峰：按天分布 / 高频 4-gram / 通稿率
  5. 落 data/dogwhistle/spikes.json

用法：
  python -m scripts.probe_spikes_all
  python -m scripts.probe_spikes_all --group 月经 --top 12
  python -m scripts.probe_spikes_all --min-posts 50
"""

from __future__ import annotations

import argparse
import json
import time
from collections import Counter, defaultdict
from pathlib import Path

from src import dogwhistle as D

ROOT = Path(__file__).resolve().parents[1]
TEXTS = ROOT / "data/spammersd/texts.txt"
OUT = ROOT / "data/dogwhistle/spikes.json"

OVERLAP = 0.50   # 4-gram 重叠 >= 它算一对「疑似通稿」。dogwhistle 里没有这个常量，
               # measure() 是写死 0.5 的，这里复制一份而不是去 import 一个不存在的名字


def iter_texts():
    """mid \t ts(epoch 秒) \t text"""
    with TEXTS.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            parts = line.rstrip("\n").split("\t", 2)
            if len(parts) < 3:
                continue
            yield parts[0], parts[1], parts[2]


def month_of(ts: str) -> str:
    """epoch 秒 → 'YYYY-MM'。写成 ts[:4] 会永远得空串（这是上一轮踩的坑）。"""
    try:
        t = int(float(ts))
    except (TypeError, ValueError):
        return ""
    if t <= 0:
        return ""
    return time.strftime("%Y-%m", time.localtime(t))


def day_of(ts: str) -> str:
    try:
        return time.strftime("%Y-%m-%d", time.localtime(int(float(ts))))
    except (TypeError, ValueError, OSError):
        return ""


def scan(groups: list[str]) -> tuple[dict, dict]:
    """一次扫完所有组。返回 (month_hits, month_all)。"""
    month_all: Counter = Counter()
    hits: dict[str, dict[str, list[dict]]] = {g: defaultdict(list) for g in groups}
    n = 0
    t0 = time.time()
    for mid, ts, text in iter_texts():
        if len(text) < 10:
            continue
        mo = month_of(ts)
        if not mo:
            continue
        month_all[mo] += 1
        n += 1
        if n % 500_000 == 0:
            print(f"  已扫 {n:,} 条 · {time.time() - t0:.0f}s", flush=True)
        body = D.clean(text)
        for g in groups:
            if D.match(body, g) == "hit":
                hits[g][mo].append({"mid": mid, "ts": ts, "day": day_of(ts), "text": body})
    return {g: dict(hits[g]) for g in groups}, dict(month_all)


def top_grams(rows: list[dict], n: int = 14) -> list[tuple[str, int]]:
    c: Counter = Counter()
    for r in rows:
        c.update(D.grams(r["text"], 4))
    return c.most_common(n)


def by_day(rows: list[dict]) -> list[tuple[str, int]]:
    c: Counter = Counter(r["day"] for r in rows if r["day"])
    return sorted(c.items())


def concentration(rows: list[dict]) -> dict:
    """通稿率。texts.txt 只有 mid 没有 uid，所以这里数不了账号数。"""
    dup = 0
    pairs = 0
    rs = rows[:300]
    gs = [D.grams(r["text"], 4) for r in rs]
    for i in range(len(gs)):
        if not gs[i]:
            continue
        for j in range(i + 1, len(gs)):
            if not gs[j]:
                continue
            pairs += 1
            if len(gs[i] & gs[j]) / min(len(gs[i]), len(gs[j])) >= OVERLAP:
                dup += 1
    return {"posts": len(rows), "sampled": len(rs), "dup_pairs": dup,
            "pairs": pairs, "dup_ratio": round(dup / pairs, 5) if pairs else 0.0}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--group", default="", help="只跑一组；默认全跑")
    ap.add_argument("--top", type=int, default=14)
    ap.add_argument("--min-posts", type=int, default=D.MIN_PEAK_POSTS)
    ap.add_argument("--sample", type=int, default=4, help="每个尖峰抽几条原文")
    args = ap.parse_args()

    groups = [args.group] if args.group else list(D.GROUPS)
    print(f"扫 {TEXTS.name} · {len(groups)} 组：{' '.join(groups)}", flush=True)
    hits, month_all = scan(groups)
    print(f"扫完 · 帖={sum(month_all.values()):,} 月={len(month_all)}", flush=True)

    out: dict = {"generated": time.strftime("%Y-%m-%d %H:%M:%S"),
                 "months": len(month_all), "groups": {}}

    for g in groups:
        mh = hits[g]
        ts = D.TopicSeries(g, {m: len(v) for m, v in mh.items()}, month_all)
        pk = ts.peaks(min_posts=args.min_posts)
        print(f"\n【{g}】命中 {sum(len(v) for v in mh.values()):,} · "
              f"份额中位 {ts.median():.2f}/万 · 尖峰 {len(pk)} 个", flush=True)
        entry = {"hits": sum(len(v) for v in mh.values()),
                 "median_per_10k": round(ts.median(), 3), "peaks": []}
        for p in pk[:20]:
            rows = mh.get(p.month, [])
            info = {
                "month": p.month,
                "posts": p.posts,
                "rate_per_10k": round(p.rate, 2),
                "ratio": round(p.ratio, 2),
                "days": by_day(rows),
                "top_grams": top_grams(rows, args.top),
                "conc": concentration(rows),
                "sample": [r["text"][:120] for r in rows[: args.sample]],
            }
            entry["peaks"].append(info)
            print(f"  {p.month}  {p.posts:>4} 条 · {p.rate:5.2f}/万 · ×{p.ratio:.1f} · "
                  f"{len(info['days'])} 天 · 通稿 {info['conc']['dup_ratio']:.2%}", flush=True)
            print(f"    片段: {' / '.join(w for w, _ in info['top_grams'][:8])}", flush=True)
        out["groups"][g] = entry

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n→ {OUT}", flush=True)


if __name__ == "__main__":
    main()
