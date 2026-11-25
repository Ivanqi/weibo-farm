"""建图跑批：给一条帖子抓「转发链 + 每个参与账号的时间线」，出特征画像。

用法：
    bash scripts/env.sh
    "$PY" -u scripts/graph_build.py --mid 5362038593552808 --accounts 12 --pages 3
    "$PY" -u scripts/graph_build.py --mid ... --report-only

设计取舍：
- 默认只抓前 N 个参与账号（`--accounts`，默认 12）。一条爆帖可能几百个转发者，
  全抓不现实（限速 1.2s/请求）。12 个够看分布，也够判断「要不要继续挖」。
- 抓过的账号 12 小时内复用（`GraphStore.has_account`），不在同一轮里重复打接口。
- 落盘 `data/graph/`，可反复 `--report-only` 重算，不打接口。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src import graph as G                       # noqa: E402
from src.antiban import AccountStore             # noqa: E402
from src.client import WeiboClient               # noqa: E402
from src.config import load                      # noqa: E402
from src.session import Session                  # noqa: E402


def build_client(cfg) -> WeiboClient:
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    sess = Session(cfg, {"uid": st.uid, "nickname": st.nickname,
                         "cookies": st.cookies, "fingerprint": st.fingerprint})
    return WeiboClient(sess)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mid", action="append", default=[], help="帖子 mid，可多次")
    ap.add_argument("--accounts", type=int, default=12, help="每条帖子抓多少个账号的时间线")
    ap.add_argument("--pages", type=int, default=3, help="每号抓几页博文")
    ap.add_argument("--repost-pages", type=int, default=3, help="转发链抓几页")
    ap.add_argument("--report-only", action="store_true", help="不抓，只重算并打印")
    ap.add_argument("--out", default="data/graph")
    a = ap.parse_args()

    cfg = load()
    store = G.GraphStore(ROOT / a.out)
    print(f"图存储 {ROOT / a.out}：账号 {len(store.accounts)} 帖子 {len(store.posts)} "
          f"边 {len(store.edges)}")

    client = None if a.report_only else build_client(cfg)
    t_start = time.time()

    for mid in a.mid:
        print(f"\n=== {mid} ===")
        if not a.report_only:
            post, raw = G.fetch_post(client, mid, pages=a.repost_pages)
            if not post:
                print("  取不到帖子，跳过")
                continue
            store.put_post(post)
            # 转发边
            for r in raw:
                u = r.get("user") or {}
                uid = str(u.get("id") or "")
                if not uid:
                    continue
                t = None
                try:
                    from src.rumor import parse_time
                    pt = parse_time(r.get("created_at") or "")
                    t = pt.timestamp() if pt else 0.0
                except Exception:  # noqa: BLE001
                    t = 0.0
                store.add_edge(G.Edge(kind="repost", src=uid,
                                      dst=post.author_uid, mid=mid, ts=t or 0.0))
            print(f"  帖子 @{post.author} 传播量 {post.spread}，转发者 {len(post.reposters)} 个")

            todo = [u for u in post.reposters[: a.accounts] if not store.has_account(u)]
            print(f"  要抓 {len(todo)} 个账号的时间线（已有 {len(post.reposters[:a.accounts]) - len(todo)} 个缓存）")
            for i, uid in enumerate(todo, 1):
                acc = G.fetch_account(client, uid, pages=a.pages, log=print)
                if acc:
                    store.put_account(acc)
                    print(f"    [{i}/{len(todo)}] {acc.name[:14]:<16} "
                          f"{acc.n} 条 转发占比 {acc.repost_ratio:.0%} urank {acc.urank}")
                else:
                    print(f"    [{i}/{len(todo)}] {uid} 无数据")

        p = G.profile(store, mid)
        print()
        print(G.report(p))
        post = store.posts.get(mid)
        if post:
            print()
            print(G.timeline_text(post, store, limit=20))
        outp = ROOT / a.out / f"profile_{mid}.json"
        outp.write_text(json.dumps(p, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n落盘 {outp}")

    print(f"\n总耗时 {time.time() - t_start:.0f} 秒")
    return 0


if __name__ == "__main__":
    sys.exit(main())
