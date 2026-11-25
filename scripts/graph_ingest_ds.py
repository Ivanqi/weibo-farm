"""把 `normal/` 里的转发关系灌进 Kùzu 图库 —— 不用抓微博。

## 为什么这条路一直没被发现

之前要算「同一批账号转了同一批帖子」，唯一的来源是 `repostTimeline`，
一次 20 条、一条帖要几十页。12.8 万转的帖子抓 10 页只得 59~89 个转发者（0.05%），
所以「共转」永远算不出来 —— 图库 504 条边，4634 组账号对里只有 13 组共同转发 ≥2 条。

**但 `events/*.json` 里有 `retweeted_status`。** 抽 360 条看，12.5% 带它，
字段 44 个，`mid` / `user.id` / `created_at` / `reposts_count` 全都在。

前 20 个号实测 **53%** 带它（那 20 个是资源号），全量 1019 个号估约 **50 万条转发边**，
全部在本地，一条网络请求都不用发。

## 灌什么

    Account(uid) ──REPOSTED{ts}──> Post(mid)     转发者 → 原帖
    Account(uid) ──POSTED{ts}────> Post(mid)     作者 → 自己的帖子

`POSTED` 是 `src/graphdb.py` 新增的边。没有它的话，原帖的「作者是谁」只能从
`Post.author_uid` 字段读，而算「作者和转发者是不是同一批」需要边上的 ts。

## 两阶段，不是流式

第一版边扫边写，`--limit 100` 跑 6 分钟没出第一行进度 —— 每条边要 4 次
`execute`（补转发者 / 补作者 / 补帖子 / 建边），5 万边 = 20 万次单条事务。
改成：先扫完收进内存（54 万边 ≈ 120 MB），再分三批写（账号 / 帖子 / 边）。

## 用法

    python -m scripts.graph_ingest_ds --workers 8          # 全量
    python -m scripts.graph_ingest_ds --limit 50 --dry     # 只统计不写库
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import zipfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DATA = Path(r"D:\代码\talk\normal")
PARSE = ("%a %b %d %H:%M:%S %z %Y", "%Y-%m-%d %H:%M:%S")


def _ts(s: str) -> int:
    for f in PARSE:
        try:
            return int(datetime.strptime(s, f).timestamp())
        except Exception:
            continue
    return 0


def _ok_mid(m: str) -> bool:
    """微博 mid 是 64 位。超出 JS 安全整数时接口给 -1，这种接不上。"""
    return bool(m) and m.isdigit() and len(m) >= 10


def scan_zip(zp: str) -> dict:
    """一个号 → 边清单。纯 Python 类型，pickle 便宜。"""
    posts: list[tuple[str, int, int, str, int]] = []  # (mid, author_uid, ts, text, reposts)
    edges: list[tuple[int, str, int, int]] = []  # (转发者, 原帖mid, ts, 原作者)
    me: dict = {}
    n_ev = n_rt = 0
    try:
        with zipfile.ZipFile(zp) as z:
            for nm in z.namelist():
                if not (nm.startswith("events/") and nm.endswith(".json")):
                    continue
                try:
                    o = json.loads(z.read(nm))
                except Exception:
                    continue
                n_ev += 1
                u = (o.get("user") or {}).get("id")
                if u and not me:
                    uu = o.get("user") or {}
                    me = {"uid": int(u), "name": (uu.get("screen_name") or "")[:40],
                          "followers": int(uu.get("followers_count") or 0),
                          "statuses": int(uu.get("statuses_count") or 0),
                          "verified_type": int(uu.get("verified_type", -9))}
                mid = str(o.get("mid") or o.get("idstr") or "")
                ts = _ts(o.get("created_at") or "")
                if u and _ok_mid(mid):
                    posts.append((mid, int(u), ts,
                                  (o.get("text_raw") or "").replace("\n", " ")[:120],
                                  int(o.get("reposts_count") or 0)))
                r = o.get("retweeted_status")
                if not r or not u:
                    continue
                n_rt += 1
                rmid = str(r.get("mid") or r.get("idstr") or "")
                if not _ok_mid(rmid):
                    continue
                ru = (r.get("user") or {}).get("id")
                edges.append((int(u), rmid, ts, int(ru) if ru else 0))
                # 原帖本身也要有 Post 行（带正文和时间），否则一边孤悬
                if ru:
                    posts.append((rmid, int(ru), _ts(r.get("created_at") or ""),
                                  (r.get("text_raw") or "").replace("\n", " ")[:120],
                                  int(r.get("reposts_count") or 0)))
    except Exception:
        pass
    return {"uid": Path(zp).stem, "me": me, "posts": posts, "edges": edges,
            "n_ev": n_ev, "n_rt": n_rt}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--copy", action="store_true", help="用 COPY FROM 批量导入")
    ap.add_argument("--db", default="data/graph.kuzu")
    args = ap.parse_args()

    zs = sorted(DATA.glob("*.zip"))
    if args.limit and args.limit < len(zs):
        zs = zs[:args.limit]
    print(f"待扫 {len(zs)} 个号", flush=True)

    # ── 阶段一：扫描，全收进内存
    accs: dict[int, tuple[str, int, int, int]] = {}   # uid -> (name, followers, statuses, vt)
    posts: dict[str, tuple[int, int, str, int]] = {}  # mid -> (author, ts, text, reposts)
    edges: list[tuple[int, str, int]] = []
    n_ev = n_rt = 0
    rmid_counter: Counter = Counter()

    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        for i, r in enumerate(ex.map(scan_zip, [str(p) for p in zs], chunksize=4), 1):
            n_ev += r["n_ev"]
            n_rt += r["n_rt"]
            me = r.get("me") or {}
            if me.get("uid"):
                accs.setdefault(int(me["uid"]),
                                (me.get("name", ""), me.get("followers", 0),
                                 me.get("statuses", 0), me.get("verified_type", -9)))
            for mid, au, ts, text, rp in r["posts"]:
                if au not in accs:
                    accs[au] = ("", 0, 0, -9)
                old = posts.get(mid)
                if old is None or (not old[2] and text):
                    posts[mid] = (au, ts or (old[1] if old else 0), text,
                                  rp or (old[3] if old else 0))
            for u, rmid, ts, ru in r["edges"]:
                accs.setdefault(u, ("", 0, 0, -9))
                if ru:
                    accs.setdefault(ru, ("", 0, 0, -9))
                posts.setdefault(rmid, (ru, 0, "", 0))
                edges.append((u, rmid, ts))
                rmid_counter[rmid] += 1
            if i % 100 == 0:
                print(f"  扫描 {i}/{len(zs)}  帖 {len(posts):,}  边 {len(edges):,}", flush=True)

    print(f"\n扫描完成：{len(zs)} 个号 / 事件 {n_ev:,} / 帖 {len(posts):,} / "
          f"转发边 {len(edges):,}（{n_rt:,} 条带 retweeted_status）", flush=True)
    print(f"账号 {len(accs):,} · 被转发原帖 {len(rmid_counter):,}", flush=True)

    if args.dry:
        print("\n（--dry 不写库）")
        for mid, c in rmid_counter.most_common(10):
            print(f"  {mid}  被 {c:,} 个号转发")
        return

    # ── 阶段二：写库
    # 单条 execute 灌 91 万边 = 273 万次事务，实测 6 分钟不出第一行。走 COPY。
    #
    # 只灌**被转发的**帖子（73.9 万），不灌全部 568 万原创帖 ——
    # 原创帖在共现分析里没有用（它连的是作者自己，不是这批号之间的关系），
    # 灌进去库会大 6 倍（实测 85 万帖 = 106 MB，568 万帖 ≈ 700 MB）。
    posts = {k: v for k, v in posts.items() if k in rmid_counter}
    print(f"只保留被转发原帖 {len(posts):,} 条", flush=True)

    from src.graphdb import GraphDB
    db = GraphDB(ROOT / args.db)
    print(f"灌库前 {db.stats()}", flush=True)

    if args.copy:
        # COPY 是**追加**，撞上已有主键就抛
        # `Found duplicated primary key value ...` —— 之前 L2 往
        # data/graph.kuzu 灌过 1002 个账号，直接 COPY 必炸。
        # 全量重灌时把五张表都清掉（依赖顺序：边 → 节点）。
        for t in ("REPOSTED", "MENTIONED", "POSTED", "Post", "Account"):
            db.conn.execute(f"DROP TABLE IF EXISTS {t}")
        for stmt in db.SCHEMA:
            db.conn.execute(stmt)
        print("已清空五张表，重建 schema", flush=True)
        # Kùzu 的 COPY 只认正斜杠路径，反斜杠会被当转义
        def posix(x): return str(x).replace("\\", "/")
        csvdir = ROOT / "data" / "graphcsv"
        csvdir.mkdir(parents=True, exist_ok=True)
        t = time.time()
        print("  写 CSV …", end="", flush=True)
        # Account 十列：uid,name,urank,mbrank,followers,follow,statuses,verified_type,first_seen,last_seen
        with (csvdir / "account.csv").open("w", encoding="utf-8", newline="") as f:
            for uid, (nm, fol, st_, vt) in accs.items():
                nm = (nm or "").replace(",", " ").replace('"', "'")
                f.write(f"{uid},{nm},0,0,{fol},0,{st_},{vt},0,0\n")
        # Post 七列：mid,author_uid,ts,reposts,comments,likes,text
        with (csvdir / "post.csv").open("w", encoding="utf-8", newline="") as f:
            for mid, (au, ts, text, rp) in posts.items():
                tx = (text or "").replace(",", " ").replace('"', "'").replace("\n", " ")
                f.write(f'{mid},{au},{ts},{rp},0,0,"{tx}"\n')
        # REPOSTED 三列：from,to,ts
        with (csvdir / "reposted.csv").open("w", encoding="utf-8", newline="") as f:
            for u, mid, ts in edges:
                f.write(f"{u},{mid},{ts}\n")
        print(f" {time.time() - t:.1f}s", flush=True)

        for tbl, fn in (("Account", "account.csv"), ("Post", "post.csv")):
            t = time.time()
            print(f"  COPY {tbl} …", end="", flush=True)
            db.conn.execute(f'COPY {tbl} FROM "{posix(csvdir / fn)}" (HEADER=false)')
            print(f" {time.time() - t:.1f}s", flush=True)

        t = time.time()
        print("  COPY REPOSTED …", end="", flush=True)
        db.conn.execute(
            f'COPY REPOSTED FROM "{posix(csvdir / "reposted.csv")}" '
            f'(FROM="Account", TO="Post", HEADER=false)')
        print(f" {time.time() - t:.1f}s", flush=True)

        print(f"\n灌库后 {db.stats()}", flush=True)
        db.close()
        return

    t = time.time()
    print(f"  账号 {len(accs):,} …", end="", flush=True)
    for uid, ts in accs.items():
        db.upsert_account(str(uid), ts=ts or None)
    print(f" {time.time() - t:.1f}s", flush=True)

    t = time.time()
    print(f"  帖子 {len(posts):,} …", end="", flush=True)
    for mid, (au, ts) in posts.items():
        db.upsert_post(mid, str(au) if au else "", ts=ts)
    print(f" {time.time() - t:.1f}s", flush=True)

    t = time.time()
    print(f"  转发边 {len(edges):,} …", end="", flush=True)
    for u, mid, ts in edges:
        db.link_repost(str(u), mid, ts)
    print(f" {time.time() - t:.1f}s", flush=True)

    print(f"\n灌库后 {db.stats()}", flush=True)
    db.close()

    print("\n被转发最多的 10 条原帖（这批号内部）：")
    for mid, c in rmid_counter.most_common(10):
        print(f"  {mid}  被 {c:,} 个号转发")


if __name__ == "__main__":
    main()
