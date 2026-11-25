"""用已抓好的帖子离线重建画像（不发请求）。

## 为什么需要这个

`build_profile` / `build_many` 原来是**自证**的：术语从这批帖里挑的高频词，
再拿同一批帖算「覆盖率」—— 必然高。实测未修时 2,539 个号 coverage 中位 0.85、
40.8% 的号 >= 0.90，看起来「人人都是专家」。

修法是分半：**术语用前一半建，命中率用后一半算**。修完 `pool2.jsonl`
那 2,184 个画像全部作废，得重算 —— 但帖子已经在 `pool_posts.jsonl` 里了，
重算不需要再发请求。
"""

from __future__ import annotations

import json
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import expert as E  # noqa: E402

OUT = ROOT / "data" / "experts"


def main() -> int:
    ap_argv = sys.argv[1:]
    src = OUT / "pool_posts.jsonl"
    dst = OUT / "pool2.jsonl"
    for i, a in enumerate(ap_argv):
        if a == "--in" and i + 1 < len(ap_argv):
            src = Path(ap_argv[i + 1])
        if a == "--out" and i + 1 < len(ap_argv):
            dst = Path(ap_argv[i + 1])

    users: dict[str, list[str]] = defaultdict(list)
    meta: dict[str, tuple[str, int]] = {}
    bad = 0
    for line in src.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        # 6 个 worker 并发 append，会把某一行切断（`edges.jsonl` 也踩过同一个坑：
        # 第 14401 行截成 `'59", "f": "7984812568", ...'`）。不接住就整批跑不动。
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            bad += 1
            continue
        uid = str(r.get("uid") or "")
        if not uid:
            continue
        t = (r.get("text") or "").strip()
        if t:
            users[uid].append(t)
        meta.setdefault(uid, (r.get("name") or "", int(r.get("followers") or 0)))

    # pool_posts.jsonl 里没有 followers（`posts_of` 不返回它）——
    # 从图库补，否则画像的 `reach` 全是 log10(10)=1，优先级排序失效。
    try:
        from src.graphdb import GraphDB
        _db = GraphDB(ROOT / "data" / "graph.kuzu", read_only=True)
        _fo = {str(u): int(f) for u, f in
               _db.q("MATCH (a:Account) WHERE a.followers > 0 RETURN a.uid, a.followers")}
        for _u, (_nm, _f) in list(meta.items()):
            if not _f and _u in _fo:
                meta[_u] = (_nm, _fo[_u])
    except Exception as exc:  # noqa: BLE001
        print(f"  补粉丝数失败：{type(exc).__name__}: {exc}")

    print(f"读 {src.name} · {len(users):,} 个号 · {sum(len(v) for v in users.values()):,} 条帖"
          f" · 坏行 {bad}")
    t0 = time.time()
    profs = E.build_many(
        dict(users),
        {u: meta[u][0] for u in users},
        {u: meta[u][1] for u in users},
    )
    print(f"建完 {len(profs):,} 个 · {time.time()-t0:.0f}s")

    with dst.open("w", encoding="utf-8", newline="\n") as f:
        for p in profs:
            f.write(json.dumps({
                "uid": p.uid, "name": p.name, "followers": p.followers,
                "n_posts": p.n_posts, "terms": sorted(p.terms),
                "coverage": p.coverage, "self_med": p.self_med,
                "self_p90": p.self_p90, "is_expert": p.is_expert,
            }, ensure_ascii=False) + "\n")

    covs = sorted(p.coverage for p in profs)
    print(f"coverage: min {covs[0]:.2f} · p25 {covs[len(covs)//4]:.2f} · "
          f"中位 {covs[len(covs)//2]:.2f} · p75 {covs[int(len(covs)*.75)]:.2f} · max {covs[-1]:.2f}")
    for t in (0.20, 0.30, 0.35, 0.50, 0.70):
        n = sum(1 for c in covs if c >= t)
        print(f"  cov >= {t:.2f}: {n:5,} ({n/len(covs):5.1%})")
    print(f"画像可用 {sum(1 for p in profs if p.is_expert):,} "
          f"({sum(1 for p in profs if p.is_expert)/len(profs):.1%})")
    print(E.report(profs, limit=15))
    print(f"\n产物 {dst}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
