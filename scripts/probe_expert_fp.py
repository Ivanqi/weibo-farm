"""越界判据的误报率 —— 拿自己的帖跑 check()。

判据的语义是「这条帖不像这个人写的」。所以：
- 喂他自己的帖 → 命中率就是**误报率**（他写的东西被判成不像他）
- 喂别人的帖 → 命中率是**检出率**

这两个数必须一起看。只有检出率高、误报率低，判据才成立。

设计要点：**用留出的那半（tail）跑**，不能用建词的那半（head）。
用 head 跑会把误报率算成 0（术语就是从那些帖里挑的），那是自证。
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path
from typing import Any

from src import expert as X

ROOT = Path(__file__).resolve().parents[1]


def load_jsonl(p: Path) -> list[dict[str, Any]]:
    rows = []
    if not p.exists():
        return rows
    for ln in p.read_text(encoding="utf-8", errors="replace").splitlines():
        if not ln.strip():
            continue
        try:
            rows.append(json.loads(ln))
        except json.JSONDecodeError:
            continue
    return rows


def group_posts(path: Path, min_len: int = 12) -> dict[str, list[str]]:
    """uid -> 正文列表（按原始顺序，后面靠切片分 head/tail）。"""
    out: dict[str, list[str]] = {}
    for r in load_jsonl(path):
        uid = str(r.get("uid") or "")
        text = r.get("text") or ""
        if not uid or len(X.clean(text)) < min_len:
            continue
        out.setdefault(uid, []).append(text)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pool", default="data/experts/pool2.jsonl")
    ap.add_argument("--pool1", default="data/experts/pool.jsonl")
    ap.add_argument("--posts", default="data/experts/pool_posts.jsonl")
    ap.add_argument("--local", default="data/experts/posts.jsonl")
    ap.add_argument("--cross", type=int, default=400,
                    help="做跨号对照时抽几个号")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out", default="data/experts/fp.json")
    args = ap.parse_args(argv)

    profs: dict[str, X.ExpertProfile] = {}
    for p in (ROOT / args.pool1, ROOT / args.pool):
        for r in load_jsonl(p):
            try:
                pr = X.ExpertProfile(
                    uid=str(r["uid"]), name=r.get("name") or "",
                    followers=int(r.get("followers") or 0),
                    terms=frozenset(r.get("terms") or []),
                    self_med=float(r.get("self_med") or 0.0),
                    self_p90=float(r.get("self_p90") or 0.0),
                    coverage=float(r.get("coverage") or 0.0),
                    n_posts=int(r.get("n_posts") or 0),
                )
            except (KeyError, TypeError, ValueError):
                continue
            if pr.is_expert:
                profs[pr.uid] = pr
    print(f"可用画像 {len(profs)} 个")

    posts = group_posts(ROOT / args.posts)
    for uid, texts in group_posts(ROOT / args.local).items():
        posts.setdefault(uid, []).extend(texts)

    hit_own = 0
    n_own = 0
    reasons: dict[str, int] = {}
    samples: list[dict[str, Any]] = []
    per_uid: list[tuple[str, int, int]] = []

    for uid, pr in profs.items():
        texts = posts.get(uid) or []
        if len(texts) < 8:
            continue
        half = max(1, len(texts) // 2)
        tail = texts[half:] or texts[:half]
        c_uid = 0
        for t in tail:
            cx = X.check(t, pr)
            n_own += 1
            if cx.crossed:
                hit_own += 1
                c_uid += 1
                for a in cx.alerts:
                    reasons[a] = reasons.get(a, 0) + 1
                if len(samples) < 40:
                    samples.append({
                        "uid": uid, "name": pr.name, "text": X.clean(t)[:160],
                        "hit": round(cx.hit, 3), "base": round(cx.base, 3),
                        "drop": round(cx.drop, 2), "alerts": cx.alerts,
                        "cov": round(pr.coverage, 2),
                    })
        per_uid.append((uid, c_uid, len(tail)))

    print("")
    print("=== 自己的帖（判据说「不像他写的」，全是误报）===")
    if n_own:
        print(f"帖 {n_own:,} · 命中 {hit_own:,} = **{hit_own/n_own:.3%}**")
    print(f"有命中帖的号 {sum(1 for _, c, _ in per_uid if c)} / {len(per_uid)}")
    if reasons:
        print("触发的断言类型:", dict(sorted(reasons.items(), key=lambda kv: -kv[1])))

    rnd = random.Random(args.seed)
    uids = [u for u, _, _ in per_uid]
    rnd.shuffle(uids)
    hit_cross = 0
    n_cross = 0
    for uid in uids[: args.cross]:
        pr = profs[uid]
        others = [u for u in uids if u != uid]
        if not others:
            continue
        other = profs[rnd.choice(others)]
        texts = (posts.get(other.uid) or [])[:10]
        for t in texts:
            cx = X.check(t, pr)
            n_cross += 1
            if cx.crossed:
                hit_cross += 1

    print("")
    print("=== 别人的帖（判据说「不像他写的」，是检出）===")
    if n_cross:
        print(f"帖 {n_cross:,} · 命中 {hit_cross:,} = **{hit_cross/n_cross:.3%}**")

    if n_own and hit_own:
        print("")
        print("=== 误报抽样 ===")
        for s in samples[:14]:
            print(f"  [{s['name'][:14]:14} cov={s['cov']:.2f}] hit={s['hit']} drop={s['drop']} "
                  f"{s['alerts']} | {s['text']}")

    data = {
        "n_profiles": len(profs), "n_own": n_own, "hit_own": hit_own,
        "fp_rate": round(hit_own / n_own, 6) if n_own else 0.0,
        "n_cross": n_cross, "hit_cross": hit_cross,
        "detect_rate": round(hit_cross / n_cross, 6) if n_cross else 0.0,
        "reasons": reasons, "samples": samples,
    }
    (ROOT / args.out).write_text(json.dumps(data, ensure_ascii=False, indent=1),
                                encoding="utf-8")
    print("")
    print(f"→ {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
