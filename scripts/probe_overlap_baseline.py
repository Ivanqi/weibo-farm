"""用 502 万条真人微博校准 early.py 的 4-gram 重叠阈值。

## 为什么校准这个

`early.py:542 _heavy_overlap` 的判据是「4-gram 重叠 ≥ 0.40 就算同源」。
这个 0.40 是拍的 —— 当时手上没有任何能算分母的东西。

现在有了：`normal/` 1019 个号、502 万条真人微博。三件事可以直接算：

1. **无关帖**随机配对 —— 重叠率应该是 0，这是「不误伤」的下界
2. **同账号不同帖** —— 一个人重复自己写的话，重叠率有多高
3. **同话题不同账号** —— 同一件事被不同人描述，重叠率有多高

如果无关帖的 p99 就已经 0.30，0.40 这个阈值站得住；
如果无关帖能到 0.50，那现在的判据在正常语料上就会误报。

## 为什么用 4-gram 而不是 2/3-gram

`_heavy_overlap` 用的是 4-gram（`n=4`），校准就得用同一个口径。
3-gram 太容易撞（「今天天气」这种），4-gram 才开始有「一句话」的味道。

## 用法

    python -m scripts.probe_overlap_baseline --posts 6000 --pairs 30000
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.early import NG_STOP, strip_topics  # noqa: E402

DATA = Path(r"D:\代码\talk\normal")
OUT = ROOT / "data" / "imperative" / "overlap_baseline.json"

RE_CJK = re.compile(r"[^一-龥]")


def grams4(text: str) -> set[str]:
    """和 `early._heavy_overlap` 完全同一口径。"""
    body = RE_CJK.sub("", strip_topics(text or ""))
    gs = {body[i:i + 4] for i in range(len(body) - 3)}
    return {g for g in gs if not any(s in g for s in NG_STOP)}


def ratio(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


def pct(vals: list[float], q: float) -> float:
    if not vals:
        return 0.0
    vs = sorted(vals)
    return vs[min(len(vs) - 1, max(0, int(q * (len(vs) - 1))))]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--users", type=int, default=60)
    ap.add_argument("--per-user", type=int, default=120)
    ap.add_argument("--pairs", type=int, default=30000)
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    zs = sorted(DATA.glob("*.zip"))
    if args.limit:
        zs = zs[:args.limit]
    print(f"抽 {args.users} 个号 · 每号 {args.per_user} 条", flush=True)

    random.seed(20261108)
    picked = random.sample(zs, min(args.users, len(zs)))

    by_user: dict[str, list[str]] = {}
    for zp in picked:
        uid = zp.stem
        texts: list[str] = []
        try:
            with zipfile.ZipFile(zp) as z:
                names = [n for n in z.namelist()
                         if n.startswith("events/") and n.endswith(".json")]
                random.shuffle(names)
                for nm in names[:args.per_user]:
                    try:
                        o = json.loads(z.read(nm))
                    except Exception:
                        continue
                    t = o.get("text_raw") or ""
                    if len(t) >= 20:
                        texts.append(t)
        except Exception:
            continue
        if texts:
            by_user[uid] = texts

    all_texts = [t for ts in by_user.values() for t in ts]
    print(f"拿到 {len(by_user)} 个号 / {len(all_texts)} 条", flush=True)

    cache = {t: grams4(t) for t in all_texts}
    cache = {t: g for t, g in cache.items() if g}
    keys = list(cache)
    print(f"有效 {len(keys)} 条（4-gram 非空）\n", flush=True)

    # ---- 1. 无关帖
    rs: list[float] = []
    for _ in range(args.pairs):
        a, b = random.sample(keys, 2)
        rs.append(ratio(cache[a], cache[b]))
    print("=== 无关帖（随机配对）===")
    print(f"  n={len(rs)}  中位 {pct(rs,.5):.4f}  p90 {pct(rs,.9):.4f}  "
          f"p99 {pct(rs,.99):.4f}  p999 {pct(rs,.999):.4f}  max {max(rs):.4f}")
    print(f"  ≥0.40 {sum(1 for r in rs if r>=.4):,} 对  "
          f"({sum(1 for r in rs if r>=.4)/len(rs)*100:.4f}%)")

    # ---- 2. 同账号不同帖
    same: list[float] = []
    for uid, ts in by_user.items():
        ts = [t for t in ts if t in cache]
        if len(ts) < 2:
            continue
        for _ in range(min(40, len(ts) * 3)):
            a, b = random.sample(ts, 2)
            same.append(ratio(cache[a], cache[b]))
    print("\n=== 同账号不同帖（一个人重复自己）===")
    print(f"  n={len(same)}  中位 {pct(same,.5):.4f}  p90 {pct(same,.9):.4f}  "
          f"p99 {pct(same,.99):.4f}  max {max(same):.4f}")
    print(f"  ≥0.40 {sum(1 for r in same if r>=.4):,} 对  "
          f"({sum(1 for r in same if r>=.4)/max(len(same),1)*100:.2f}%)")

    # ---- 3. 跨账号但同一话题（用 #话题# 抽）
    RE_TAG = re.compile(r"#([^#\n]{3,30})#")
    by_tag: dict[str, list[str]] = {}
    for t in keys:
        for tag in RE_TAG.findall(t)[:2]:
            by_tag.setdefault(tag, []).append(t)
    cross: list[float] = []
    for tag, ts in by_tag.items():
        if len(ts) < 2:
            continue
        for _ in range(min(20, len(ts) * 2)):
            a, b = random.sample(ts, 2)
            cross.append(ratio(cache[a], cache[b]))
    print("\n=== 同话题不同帖（同一件事被不同人写）===")
    if cross:
        print(f"  n={len(cross)}  中位 {pct(cross,.5):.4f}  p90 {pct(cross,.9):.4f}  "
              f"p99 {pct(cross,.99):.4f}  max {max(cross):.4f}")
        print(f"  ≥0.40 {sum(1 for r in cross if r>=.4):,} 对  "
              f"({sum(1 for r in cross if r>=.4)/len(cross)*100:.2f}%)")
    else:
        print("  样本不足")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({
        "n_posts": len(keys),
        "unrelated": {"n": len(rs), "median": pct(rs, .5), "p99": pct(rs, .99),
                      "max": max(rs), "ge_040": sum(1 for r in rs if r >= .4)},
        "same_user": {"n": len(same), "median": pct(same, .5), "p99": pct(same, .99),
                      "max": max(same), "ge_040": sum(1 for r in same if r >= .4)},
        "same_topic": {"n": len(cross), "median": pct(cross, .5),
                       "p99": pct(cross, .99), "max": max(cross) if cross else 0,
                       "ge_040": sum(1 for r in cross if r >= .4)},
    }, ensure_ascii=False), encoding="utf-8")
    print(f"\n→ {OUT}")


if __name__ == "__main__":
    main()
