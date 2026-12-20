"""抓关注关系：3,079 个号 × N 页。

## 为什么不用 `profile.fetch_follows`（weibo.com 那条路）

     GET https://weibo.com/ajax/friendships/friends?uid={host}&page=N

字段最全（`created_at` / `bi_followers_count` / `favourites_count`），但**有硬门槛**：

    {"ok":0,"msg":"博主设置仅针对粉丝展示全部关注","relation_display":1,"error_type":"none"}

实测 3 个号里有 2 个被这么挡回来。要用这条路，得先让我们自己的号成为对方的粉丝 ——
那是「关注别人」的写操作，不做。

## 走 m.weibo.cn 的 container

     GET https://m.weibo.cn/api/container/getIndex?containerid=231051_-_friends_-_{uid}
     GET ... 同上 &since_id={上一页返回的 since_id}

同一个号（`3732488010`）在 weibo.com 被挡，在这里拿到 11 个；`3911617807` 拿 44 个。
**21 个字段，没有 `created_at`、没有 `bi_followers_count`** —— 只有边、昵称、粉丝数、
认证类型、`following` / `follow_me`（互关状态）。

注册时间不进这条路：图库里已经有 2,963 个号的 `reg_ts`（`graph_fill_profile` 灌的），
关注关系只需要边。

## 翻页只能用 `since_id`

`&page=N` **不翻页** —— 实测 page=1/2/3/4 返回的 11 个 id 逐页完全相同。
必须拿上一页响应里的 `cardlistInfo.since_id`：

    page=1              → 11 个, since_id=42
    &since_id=42        → 12 个, since_id=122
    &since_id=122       → …

## 产物

`data/follow/edges.jsonl`，一行一条边：

    {"h": 宿主uid, "f": 被关注uid, "n": 昵称, "fo": 粉丝数, "v": 认证类型,
     "fw": 对方是否关注宿主(follow_me), "d": 抓取时间}

`data/follow/done.txt`：已抓完的 host，断点续跑用。

## 用法

    python -m scripts.fetch_follow --pages 3 --workers 8 --rps 6.0
    python -m scripts.fetch_follow --limit 50          # 试跑
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src.endpoints import E

from src.antiban import AccountStore              # noqa: E402
from src.config import load as load_cfg            # noqa: E402
from src.session import Session                    # noqa: E402

DATA = Path("data/follow")
EDGES = DATA / "edges.jsonl"
DONE = DATA / "done.txt"

CONTAINER_API = ((E.base.m + '/api/container/getIndex?containerid=231051_-_friends_-_{uid}'))
DEFAULT_PAGES = 3
DEFAULT_WORKERS = 8
DEFAULT_RPS = 6.0


def parse_count(v) -> int:
    """`"24.3万"` / `"1.2亿"` / `12345` → 整数。"""
    if isinstance(v, (int, float)):
        return int(v)
    s = str(v or "").strip()
    if not s:
        return 0
    mult = 1
    if s.endswith("万"):
        mult, s = 10_000, s[:-1]
    elif s.endswith("亿"):
        mult, s = 100_000_000, s[:-1]
    try:
        return int(float(s.replace(",", "")) * mult)
    except ValueError:
        return 0


def load_done() -> set[str]:
    if not DONE.exists():
        return set()
    return {x.strip() for x in DONE.read_text(encoding="utf-8").splitlines() if x.strip()}


def mark_done(uid: str) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    with DONE.open("a", encoding="utf-8") as fh:
        fh.write(uid + "\n")


def hosts_from_db(db_path: str, min_degree: int = 1) -> list[str]:
    """库里「动过一次」的号 —— 只有这些值得花请求。

    80,640 个「转发 0 条」的号只有一行 uid（被 @ 的目标、转发链里的原帖作者），
    没有行为，抓来也用不上（见 README「3.6% 是分母虚高」）。
    """
    from src import graphdb as G
    db = G.GraphDB(db_path, read_only=True)
    try:
        rows = db.q("MATCH (a:Account)-[r:REPOSTED]->() RETURN a.uid, count(r) AS deg")
    finally:
        db.close()
    return [str(u) for u, deg in rows if u and int(deg or 0) >= min_degree]


def friends_page(session, uid: str, since_id: str = "") -> tuple[list[dict], str]:
    """一页关注列表。返回 (边列表, 下一页的 since_id)。"""
    url = CONTAINER_API.format(uid=uid)
    if since_id:
        url += f"&since_id={since_id}"
    r = session.request("GET", url, allow_retry=False)
    j = json.loads((getattr(r, "text", "") or "") or "{}")
    data = j.get("data") or {}
    now = time.time()
    out: list[dict] = []
    for c in data.get("cards") or []:
        for g in (c.get("card_group") or []):
            u = g.get("user") or {}
            fid = str(u.get("id") or "")
            if not fid or fid == uid:
                continue
            out.append({
                "h": uid, "f": fid,
                "n": (u.get("screen_name") or "")[:40],
                "fo": parse_count(u.get("followers_count")),
                "v": int(u.get("verified_type") or 0),
                "fw": bool(u.get("follow_me")),
                "d": round(now, 1),
            })
    return out, str((data.get("cardlistInfo") or {}).get("since_id") or "")


def one_host(session, host: str, pages: int) -> tuple[str, list[dict], str]:
    rows: list[dict] = []
    seen: set[str] = set()
    since = ""
    err = ""
    for _ in range(pages):
        try:
            us, nxt = friends_page(session, host, since)
        except Exception as e:                    # noqa: BLE001
            err = f"{type(e).__name__}: {e}"[:120]
            break
        fresh = [x for x in us if x["f"] not in seen]
        for x in fresh:
            seen.add(x["f"])
        rows.extend(fresh)
        if not nxt or nxt == since or not fresh:
            break
        since = nxt
    return host, rows, err


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/graph.kuzu")
    ap.add_argument("--pages", type=int, default=DEFAULT_PAGES)
    ap.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    ap.add_argument("--rps", type=float, default=DEFAULT_RPS)
    ap.add_argument("--limit", type=int, default=0, help="只跑前 N 个 host")
    ap.add_argument("--min-degree", type=int, default=1)
    ap.add_argument("--out", default=str(EDGES))
    args = ap.parse_args()

    cfg = load_cfg()
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    DATA.mkdir(parents=True, exist_ok=True)
    out_path = Path(args.out)

    hosts = hosts_from_db(args.db, args.min_degree)
    done = load_done()
    todo = [h for h in hosts if h not in done]
    if args.limit:
        todo = todo[:args.limit]

    print(f"库里有行为的号 {len(hosts):,} 个 · 已抓 {len(done):,} · 待抓 {len(todo):,}")
    print(f"每号最多 {args.pages} 页 → 约 {len(todo) * args.pages:,} 请求")
    if not todo:
        print("没有待抓的。")
        return

    s = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                      "fingerprint": st.fingerprint})
    s.rate_limit_rps = args.rps

    t0 = time.time()
    n_edges = 0
    n_ok = 0
    n_empty = 0
    with out_path.open("a", encoding="utf-8") as fh, \
            ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(one_host, s, h, args.pages): h for h in todo}
        for i, fut in enumerate(as_completed(futs), 1):
            host, rows, err = fut.result()
            if rows:
                for r in rows:
                    fh.write(json.dumps(r, ensure_ascii=False) + "\n")
                n_edges += len(rows)
                n_ok += 1
            else:
                n_empty += 1
                if err:
                    print(f"  ✗ {host} {err}", flush=True)
            mark_done(host)
            if i % 50 == 0 or i == len(todo):
                el = time.time() - t0
                fh.flush()
                print(f"  {i:,}/{len(todo):,} · 边 {n_edges:,} · 有 {n_ok:,} · "
                      f"空 {n_empty:,} · {el:.0f}s · {i / max(el, 1):.2f} 号/s", flush=True)
    print(f"=== 完成 === {n_edges:,} 条边 → {out_path}")


if __name__ == "__main__":
    main()
