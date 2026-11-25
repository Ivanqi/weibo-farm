"""把 data/follow/edges.jsonl（20 万条关注边）灌进 Kùzu

Kùzu 的 COPY 只能往已存在的节点上连边 —— 关注目标里绝大多数不在 Account 表里
（被关注的是明星/媒体/机构，我们的 Account 是 1019 个 zip 主人 + 转发链里出现过的人）。
所以先把「只作为关注目标出现」的号建成 Account 节点，再 COPY 边。

用法：
  python -m scripts.graph_ingest_follow --dry     # 只统计
  python -m scripts.graph_ingest_follow           # 灌

产物：data/graph.kuzu 里的 FOLLOWS 表
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

EDGES = Path("data/follow/edges.jsonl")
TMP = Path("data/follow/_copy")
BATCH = 100_000


def load(path: Path = EDGES) -> tuple[list[tuple[str, str, int]], dict[str, dict]]:
    """返回 (边, 目标账号属性)

    边去重：同一对 (h, f) 只留最早一次。
    """
    seen: set[tuple[str, str]] = set()
    edges: list[tuple[str, str, int]] = []
    people: dict[str, dict] = {}
    bad = 0
    with path.open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                # 4 个 worker 并发 append 时偶尔写坏一行（截断成半条）。
                # 边是可重建的，坏行直接跳。
                bad += 1
                continue
            h, f = str(r.get("h") or ""), str(r.get("f") or "")
            if not h.isdigit() or not f.isdigit():
                continue
            if (h, f) in seen:
                continue
            seen.add((h, f))
            edges.append((h, f, int(r.get("d") or 0)))
            if f not in people:
                people[f] = {
                    "name": (r.get("n") or "")[:60],
                    "followers": int(r.get("fo") or 0),
                    "verified_type": r.get("v", -1),
                }
    if bad:
        print(f"（跳过 {bad} 行坏 json）")
    return edges, people


def existing(db_path: str, uids: set[str]) -> set[str]:
    from src import graphdb as G

    db = G.GraphDB(db_path, read_only=True)
    try:
        have: set[str] = set()
        lst = list(uids)
        for i in range(0, len(lst), 5000):
            chunk = lst[i:i + 5000]
            vals = ",".join(f'"{u}"' for u in chunk)
            for (u,) in db.q(f"MATCH (a:Account) WHERE a.uid IN [{vals}] RETURN a.uid"):
                have.add(str(u))
        return have
    finally:
        db.close()


def _w(path: Path, rows: list[list], header: bool = False) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, quoting=csv.QUOTE_MINIMAL)
        if header:
            # 12 列：graph_fill_profile 之后 Account 多了 region / client
            w.writerow(["uid", "name", "urank", "mbrank", "followers", "follow",
                        "statuses", "verified_type", "first_seen", "last_seen",
                        "region", "client"])
        for r in rows:
            w.writerow(r)
    return str(path).replace("\\", "/")


def run(db_path: str = "data/graph.kuzu", dry: bool = False) -> None:
    edges, people = load()
    print(f"边 {len(edges):,} · 关注目标 {len(people):,}")

    targets = set(people)
    hosts = {h for h, _, _ in edges}
    print(f"host {len(hosts):,} · 目标 {len(targets):,}")

    have = existing(db_path, targets | hosts) if not dry else set()
    new_acc = [u for u in targets - have]
    print(f"库内已有 {len(have):,} · 待新建 {len(new_acc):,}")

    if dry:
        return

    from src import graphdb as G

    TMP.mkdir(parents=True, exist_ok=True)

    # 一个连接干到底。每批开关一次会拿不到锁
    # （RuntimeError: IO exception: Could not set lock on file）——
    # 上一批 close 之后锁在同一个进程里不一定立刻释放。
    db = G.GraphDB(db_path, bulk=True)
    try:
        # 1) 新建「只作为目标出现」的号
        if new_acc:
            rows = []
            n_batch = 0
            for i, u in enumerate(new_acc):
                p = people.get(u, {})
                rows.append([u, p.get("name", ""), 0, 0, p.get("followers", 0), 0, 0,
                             p.get("verified_type", -1), 0, 0, "", ""])
                if len(rows) >= BATCH or i == len(new_acc) - 1:
                    f = _w(TMP / f"acc_{n_batch}.csv", rows, header=True)
                    db.execute(f'COPY Account FROM "{f}" (HEADER=true)')
                    print(f"  Account +{len(rows):,}")
                    rows = []
                    n_batch += 1

        # 2) 灌边
        ok = 0
        for i in range(0, len(edges), BATCH):
            chunk = edges[i:i + BATCH]
            f = _w(TMP / f"edge_{i//BATCH}.csv", [[h, ff, ts] for h, ff, ts in chunk])
            db.execute(
                f'COPY FOLLOWS FROM "{f}" (FROM="Account", TO="Account", HEADER=false)'
            )
            ok += len(chunk)
            print(f"  FOLLOWS {ok:,}/{len(edges):,}")
    finally:
        db.close()

    # 同一个进程里 close 之后立刻 read_only 重开会拿不到锁
    # （Kùzu 的锁释放不强保证），统计另开一次进程跑。


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/graph.kuzu")
    ap.add_argument("--dry", action="store_true")
    args = ap.parse_args()
    run(args.db, args.dry)


if __name__ == "__main__":
    main()
