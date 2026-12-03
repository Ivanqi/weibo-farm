"""回填账号属性：把「粉丝数缺失」当成「未知」补上，而不是当成 0 粉。

为什么必须做
------------
`posts.followers` 里有 24% 是缺失或 0。所有依赖「低粉新号」的判据都在吃这份脏数据：

* `low_fan_ratio`（狗哨线的靶子样本结构）
* `cross_signal` / `odd_accounts`（水军线的跨帖号、异常号）
* `batch_signal` 的 `kinds.low`（批次投放的低粉分档）

真实情况是反的 —— 三个被判「低粉」的号（6573835617 / 6573835873 / 6573837753）
主页上分别是 **10.9 万 / 18.9 万 / 15.1 万粉**。也就是说「低粉」判据不是在
识别水军，而是在识别「采集端没拿到粉丝数」。

三个跨领域的参照
----------------
1. **数据仓库的慢变维（SCD）**：账号属性是维度，帖子是事实。现在把维度快照存进
   事实表，一处缺失就得在十几个判据里各自兜底。正解是 `monitor.users` 维表
   （uid 为主键、记 `followers`/`posts_count`/`kind`/`vet_at`/`src`），事实表只留 uid。
2. **缺失数据理论（Rubin）**：缺失分 MCAR / MAR / MNAR。我们的缺失是 MNAR ——
   「没采集到」与「粉丝确实少」相关（搜索页卡片不全时更容易漏）。把 None 当 0
   是典型的机制误判，会把 missing 混进 low 档。
3. **搜索引擎的 crawl / index 分离**：回填不是「重跑采集」，是一次独立的
   rebuild。所以这里单独成脚本、可断点续跑、按影响面排序，不动采集主循环。

用法
----
    "$PY" -u -m scripts.backfill_followers --dry --limit 30
    "$PY" -u -m scripts.backfill_followers --write --limit 300

候选排序按「影响面」= 该 uid 在 `posts` 里的帖数（一个号影响多条判据），
其次按缺失次数。默认只处理 `followers` 缺失 / 0 / None 的号。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import vetting as V  # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri  # noqa: E402

CACHE = Path("data/vet/users.json")
THROTTLE = float(os.environ.get("VET_THROTTLE", "1.2"))


def missing_filter() -> dict:
    return {"$or": [{"followers": {"$exists": False}},
                    {"followers": None},
                    {"followers": 0}]}


def candidates(db, days: float, limit: int) -> list[dict]:
    since = time.time() - days * 86400
    pipe = [
        {"$match": {"fetched_at": {"$gte": since}, **missing_filter()}},
        {"$group": {"_id": "$uid", "n": {"$sum": 1},
                    "name": {"$last": "$name"}}},
        {"$sort": {"n": -1}},
        {"$limit": limit},
    ]
    return [{"uid": str(r["_id"]), "n": r["n"], "name": r.get("name") or ""}
            for r in db.posts.aggregate(pipe) if r["_id"]]


def coverage(db, days: float) -> tuple[int, int]:
    since = time.time() - days * 86400
    total = db.posts.count_documents({"fetched_at": {"$gte": since}})
    miss = db.posts.count_documents({"fetched_at": {"$gte": since}, **missing_filter()})
    return total, miss


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=7.0, help="只回填这段时间里出现过的号")
    ap.add_argument("--limit", type=int, default=200, help="最多核验多少个号")
    ap.add_argument("--write", action="store_true", help="真的写库（默认只打印）")
    ap.add_argument("--dry", action="store_true", help="只打印候选，不发请求")
    args = ap.parse_args()

    store = MongoStore(default_uri(), default_db())
    db = store.db
    total0, miss0 = coverage(db, args.days)
    print(f"起点：近 {args.days:g} 天 {total0} 帖，其中粉丝缺失/为 0 的 {miss0} 帖"
          f"（{100.0 * miss0 / max(1, total0):.1f}%）")

    cands = candidates(db, args.days, args.limit)
    print(f"候选账号 {len(cands)} 个（按帖数排序，前 5："
          + "、".join(f"{c['name'][:8] or c['uid']}({c['n']})" for c in cands[:5]) + "）")
    if args.dry or not cands:
        return 0

    # 用采集号（crawl=True）去问主页 —— 与 monitor 用的是同一个号，避免多号并发触发风控
    from src.antiban import AccountStore
    from src.client import WeiboClient
    from src.config import load as load_cfg
    from src.session import Session
    from src import envfile  # noqa: F401  (确保 .env 已加载)

    accs = AccountStore(Path("data/accounts.json"))
    crawl = [a for a in accs.active() if getattr(a, "crawl", True)]
    if not crawl:
        print("没有 crawl=True 的账号，先登录")
        return 2
    st = crawl[0]
    cfg = load_cfg("config.yaml")
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()
    c = WeiboClient(sess)
    print(f"核验账号：{st.uid} {st.nickname}")

    def fetch(uid: str):
        try:
            return c.user_timeline(uid, 1)
        except Exception as e:  # noqa: BLE001
            print(f"    {uid} 请求失败 {type(e).__name__}: {e}")
            return []

    cache = V.load_cache(CACHE)
    out, n_set, n_posts = [], 0, 0
    for i, cd in enumerate(cands, 1):
        uid = cd["uid"]
        v = cache.get(uid)
        if not v:
            v = V.vet(fetch, uid)
            cache[uid] = v
            time.sleep(THROTTLE)
        if not v.get("ok"):
            print(f"  [{i}/{len(cands)}] {uid} 核验失败：{v.get('why')}")
            continue
        out.append(v)
        fans = v.get("fans")
        print(f"  [{i}/{len(cands)}] {uid} {v.get('kind'):<9} 粉 {fans} 帖 {v.get('posts')} "
              f"间隔 {v.get('gap_median_s')}")
        if args.write and isinstance(fans, int) and fans >= 0:
            # 只修「缺失/0」，不动已有真实值（我们采集到的可能更接近当时）
            r = db.posts.update_many({"uid": uid, **missing_filter()},
                                     {"$set": {"followers": fans, "followers_src": "vet"}})
            n_posts += r.modified_count
            n_set += 1
            # 同时写进**粉丝主数据**（uid→fans）：只修 posts 的话，hot_posts 里
            # 那 5 万多行缺失照样是 0，下一次出卡还是「未知」。
            try:
                from src import fans as FS
                FS.remember(uid, fans)
            except Exception as e:                            # noqa: BLE001
                print("     （写粉丝主数据失败：%s）" % str(e)[:60])
            _upsert_user(db, v)

    try:
        from src import fans as FS2
        FS2.save()
    except Exception:                                         # noqa: BLE001
        pass

    V.save_cache(cache, CACHE)
    total1, miss1 = coverage(db, args.days)
    print(f"\n核验 {len(out)} 号；写入维表 {n_set} 个；修帖 {n_posts} 条")
    print(f"覆盖率：{total0 - miss0}/{total0} → {total1 - miss1}/{total1}"
          f"（缺失率 {100.0 * miss0 / max(1, total0):.1f}% → {100.0 * miss1 / max(1, total1):.1f}%）")
    kinds = {}
    for v in out:
        kinds[v.get("kind")] = kinds.get(v.get("kind"), 0) + 1
    print("档位分布：" + json.dumps(kinds, ensure_ascii=False))
    return 0


def _upsert_user(db, v: dict) -> None:
    """写 `monitor.users` 维表，沿用 `src/user_profile.py` 的 `profile.*` 结构。

    同一个集合被两条线共用：`user_profile.profile_of()` 写 `profile.{name,followers,
    following,posts,verified,desc}`，这里补 `kind`/`gap_median_s`/`src` —— 都是
    「这个号的行为特征」，不该各开一套字段。历史行的 `_id` 是 ObjectId 字符串，
    所以按 `uid` 查、不要去构造 `_id`。
    """
    prof = {"name": v.get("name"), "followers": v.get("fans"),
            "posts": v.get("posts"), "verified": bool(v.get("verified"))}
    db["users"].update_one(
        {"uid": str(v["uid"])},
        {"$set": {"uid": str(v["uid"]), "profile": prof, "kind": v.get("kind"),
                  "gap_median_s": v.get("gap_median_s"), "vet_at": time.time(),
                  "src": "vet"}},
        upsert=True,
    )


if __name__ == "__main__":
    raise SystemExit(main())
