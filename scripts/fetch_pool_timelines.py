"""把达人池从 352 扩到全库 2,588：按粉丝数抓时间线。

## 为什么要这个

`data/experts/pool.jsonl` 那 234 个号是从**本地已有 zip**里挑的（`normal/*.zip`），
库里有粉丝数的 131,070 个号中 >= 10 万的 2,588 个里，只有 352 个本地有正文。
剩下 2,236 个的「谈什么」是不知道的 —— 那才是达人池的主体。

## 判据沿用上一轮

```python
followers >= 100_000        # 用户定义：10 万粉以上就是达人
ACT_MIN_EVENTS / PER_DAY / SINCE   # 活跃度
```

`n_events` 是采样数，本地没有 zip 的号**算不出活跃度** —— 所以这一轮只按粉丝数抓，
活跃度等拿到帖子后从帖子的时间戳自己算（`posts_of` 返回的 `when` 字段）。

## 产物

```
data/experts/pool_posts.jsonl   每行 {uid, name, mid, text, reposts, likes, when}
data/experts/pool2.jsonl        每行画像（建完立刻写，断点续跑靠它）
data/experts/pool_done.json     已抓的 uid
```
"""

from __future__ import annotations

import json
import sys
import time
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import expert as E  # noqa: E402
from src.graphdb import GraphDB  # noqa: E402

OUT = ROOT / "data" / "experts"
GRAPH = ROOT / "data" / "graph.kuzu"
NORMAL = ROOT.parent / "normal"
MIN_FOLLOWERS = 100_000
PAGES = 6
SLEEP = 2.0
MIN_POSTS = 12          # 少于 12 条建不出画像

_C = None               # 每进程一个 client


def client():
    global _C
    if _C is not None:
        return _C
    from scripts.fetch_experts import make_client
    _C = make_client()
    return _C


def one(args: tuple[str, str, int]) -> dict:
    """抓一个号。返回 {uid, name, followers, posts, err}。"""
    uid, name, followers = args
    from scripts.fetch_experts import posts_of
    try:
        rows = posts_of(client(), uid, pages=PAGES, sleep=SLEEP)
    except Exception as exc:  # noqa: BLE001
        return {"uid": uid, "name": name, "followers": followers,
                "posts": [], "err": f"{type(exc).__name__}: {exc}"}
    for r in rows:
        r["uid"], r["name"] = uid, name
    return {"uid": uid, "name": name, "followers": followers, "posts": rows, "err": ""}


def targets() -> list[tuple[str, str, int]]:
    done_f = OUT / "pool_done.json"
    done: set[str] = set()
    if done_f.exists():
        try:
            done = set(json.loads(done_f.read_text(encoding="utf-8")).keys())
        except Exception:  # noqa: BLE001
            done = set()

    local = {p.stem for p in NORMAL.glob("*.zip")}
    db = GraphDB(GRAPH, read_only=True)
    rows = db.q("MATCH (a:Account) WHERE a.followers >= $m "
                "RETURN a.uid, a.name, a.followers",
                {"m": MIN_FOLLOWERS})
    out: list[tuple[str, str, int]] = []
    for uid, nm, fo in rows:
        uid = str(uid)
        if uid in local or uid in done:
            continue
        out.append((uid, nm or "", int(fo)))
    out.sort(key=lambda t: -t[2])
    return out


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    todo = targets()
    if args.limit:
        todo = todo[:args.limit]
    print(f"待抓 {len(todo):,} 个 · {args.workers} 进程 · 每号 {PAGES} 页 "
          f"· 预计 {len(todo) * PAGES * SLEEP / max(1, args.workers) / 60:.0f} 分钟")
    if not todo:
        return 0

    posts_f = OUT / "pool_posts.jsonl"
    prof_f = OUT / "pool2.jsonl"
    done_f = OUT / "pool_done.json"
    done: dict = {}
    if done_f.exists():
        try:
            done = json.loads(done_f.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            done = {}

    t0 = time.time()
    ok = bad = 0
    with posts_f.open("a", encoding="utf-8", newline="\n") as fp, \
         prof_f.open("a", encoding="utf-8", newline="\n") as gp, \
         Pool(args.workers) as pool:
        for k, got in enumerate(pool.imap_unordered(one, todo, chunksize=1), 1):
            uid, nm, fo = got["uid"], got["name"], got["followers"]
            rows = got["posts"]
            if len(rows) < MIN_POSTS:
                bad += 1
                done[uid] = {"name": nm, "followers": fo, "n": len(rows),
                             "err": got["err"] or ("too_few" if not got["err"] else "")}
                print(f"[{k}/{len(todo)}] ✗ {nm or uid} · {len(rows)} 条 "
                      f"{got['err'][:60] if got['err'] else ''}")
            else:
                ok += 1
                for r in rows:
                    fp.write(json.dumps(r, ensure_ascii=False) + "\n")
                prof = E.build_profile(uid, [r["text"] for r in rows],
                                       name=nm, followers=fo)
                gp.write(json.dumps({
                    "uid": uid, "name": nm, "followers": fo,
                    "n_posts": prof.n_posts, "terms": sorted(prof.terms),
                    "coverage": prof.coverage, "self_med": prof.self_med,
                    "self_p90": prof.self_p90, "is_expert": prof.is_expert,
                }, ensure_ascii=False) + "\n")
                done[uid] = {"name": nm, "followers": fo, "n": len(rows),
                             "cov": prof.coverage}
                print(f"[{k}/{len(todo)}] ✓ {nm or uid} · {fo:,} 粉 · {len(rows)} 条 "
                      f"· 术语 {len(prof.terms)} · cov {prof.coverage:.2f}")
            if k % 20 == 0 or k == len(todo):
                fp.flush()
                gp.flush()
                done_f.write_text(json.dumps(done, ensure_ascii=False), encoding="utf-8")
                el = time.time() - t0
                eta = el / k * (len(todo) - k) / 60
                print(f"  --- {k}/{len(todo)} · 成功 {ok} 失败 {bad} · "
                      f"{el/60:.1f}min · 剩约 {eta:.0f}min")

    fp = posts_f
    done_f.write_text(json.dumps(done, ensure_ascii=False), encoding="utf-8")
    print(f"\n完成 · 成功 {ok} / 失败 {bad} · 画像 {prof_f} # {prof_f} ## {fp}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
