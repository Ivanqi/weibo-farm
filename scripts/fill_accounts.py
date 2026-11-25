"""把图库里「有转发但没画像」的账号补齐（名字 / 注册时间 / 属地 / 客户端 / 粉丝数）。

图库 8.3 万个账号里，只有 1,019 个来自 normal 数据集，其余是从转发链顺带建出来的空壳。
但空壳并非全都无用：**有转发记录的号加起来 2,099 个**（`first_seen = 0` 且有
`REPOSTED` 边），这些才是共转/同批判据真正用到的。

每号 2 个请求（`profile/detail` + 时间线取客户端名），2,099 个按默认
`workers=8 / rps=6.0` 约 6~7 分钟。

用法：
    python -m scripts.fill_accounts --limit 0        # 0 = 全部
    python -m scripts.fill_accounts --min-degree 5   # 只补转发多的
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import src.profile as P  # noqa: E402
from src import fingerprint as F  # noqa: E402
from src.config import load  # noqa: E402
from src.graphdb import GraphDB  # noqa: E402
from src.session import Session  # noqa: E402
from src.antiban import AccountStore  # noqa: E402

Q_PENDING = """
MATCH (a:Account)-[:REPOSTED]->(p:Post)
WHERE a.first_seen = 0 OR a.followers = 0
RETURN a.uid AS uid, count(DISTINCT p.mid) AS n
"""

SET_FIELDS = ("a.name = $n, a.region = $g, a.client = $c, "
              "a.first_seen = {ts}, a.followers = {fo}")


def pending(db: GraphDB, min_degree: int = 1, limit: int = 0) -> list[tuple[str, int]]:
    rows = [(str(u), int(n)) for u, n in db.q(Q_PENDING)]
    rows = [r for r in rows if r[1] >= min_degree]
    rows.sort(key=lambda x: -x[1])
    if limit:
        rows = rows[:limit]
    return rows


def write_back(db: GraphDB, sigs: list[F.AccountSig]) -> int:
    """委托给 `graphpool.save_sigs`。

    它只写**拿到值的字段**，不会把已有的粉丝数抹成 0；而早先这里的
    `SET a.followers = {fo}` 是无条件覆盖，拉不到就写 0 —— 重跑一次
    会把 85 个有粉丝数的号清掉。跳过的规则见那个函数的 docstring。
    """
    from src import graphpool as G

    return G.save_sigs(db, sigs)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-degree", type=int, default=1)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--rps", type=float, default=6.0)
    args = ap.parse_args(argv)

    cfg = load()
    db = GraphDB(cfg.path("data/graph.kuzu"))
    st = db.stats()
    print(f"图库 {st.accounts:,} 账号 / {st.posts:,} 帖 / {st.reposts:,} 边")

    todo = pending(db, args.min_degree, args.limit)
    print(f"待补 {len(todo):,} 个号（first_seen=0 且有转发，按度数降序）")
    if not todo:
        db.close()
        return 0

    store = AccountStore(cfg.path(cfg.get("storage.accounts_file")))
    act = store.active()
    if not act:
        print("没有可用账号")
        db.close()
        return 2
    s = Session(cfg, {"uid": act[0].uid, "cookies": act[0].cookies,
                      "fingerprint": act[0].fingerprint})
    cache = P.ProfileCache(cfg.path("data/profile/cache_email.jsonl"))

    uids = [u for u, _ in todo]
    t0 = time.time()
    sigs = F.build_sigs(s, uids, cache=None, workers=args.workers, rps=args.rps,
                        log=lambda x: print(x, flush=True))
    got = [x for x in sigs if x.reg_ts]
    print(f"\n拉到 {len(got):,}/{len(uids):,} 个号的注册时间（{time.time()-t0:.1f}s）")
    n = write_back(db, sigs)
    print(f"写回 {n:,} 个号")
    db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
