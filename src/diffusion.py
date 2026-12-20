"""传播边：把「谁转了这条」落成一张表，而不是每次出卡现抓一次。

## 为什么要落库

以前转发链是 `buzz` 卡里现抓的：抓 1~2 页、用完就扔。结果是
①同一个帖每次出卡数字都不一样（转发在涨）；
②「谁最先转、谁在放大」根本算不出来——那需要**按时间排的全部转发者**，
而不只是最近一页；
③昨天的链今天查不到，任何结论都不可复核。

`diffusion_edges` 每行是一次转发：`{seed_mid, uid, name, fans, gender, at, text}`。
`uid` 是转发者，`seed_mid` 是他转的原帖——**边就是 (seed_mid → uid)**。
转发链是星形（所有人都直接转原帖），所以不需要 `to_uid`；
真要区分「转的是转发的转发」，信息在 `text` 里的 `//@` 链上。

## 采集纪律

- 按页抓，抓到「这一页全是已见过的 uid+at」为止（不再新增 = 到底了）；
- 单个帖最多 `MAX_PAGES` 页 / `MAX_EDGES` 条，防 6 万转的帖把配额吃光；
- 落库用 (seed_mid, uid, at) 做唯一键——同一个人转两次是两条边，同一页重抓不会重复。
"""
from __future__ import annotations
from src.endpoints import E

import time
from src import safe

COLL = "diffusion_edges"
MAX_PAGES = 25
MAX_EDGES = 2500
PAGE_SIZE = 20          # repostTimeline 一页 20 条
PAGE_CAP = 500          # 实测第 500 页还有数据、第 3000+ 页返回 None（接口截断）


def fetch_chain(get_json, mid: str, max_pages: int = MAX_PAGES,
                max_edges: int = MAX_EDGES) -> dict:
    """抓一条帖的转发链。返回 `{edges, pages, complete, total}`。

    ## 关键：repostTimeline 是**倒序**的

    第 1 页是**最新**的转发。只想「看现在谁在转」取第 1 页就够；
    但要回答「谁最先转」，必须抓**最后一页** —— 只抓前几页会把「三天后顶帖的人」
    当成首发（2026-11-26 实测：原帖 11-25 09:07 发，抓前 6 页得到的"最早转发"是
    11-26 00:44，延迟算成 957 分钟）。

    所以这里两头都抓：第 1 页拿最新，末页（total/20 向上取整）往前几页拿最早。
    """
    from src.evidence.audience import _ts
    mid = str(mid)
    seen: set[tuple[str, float]] = set()
    edges: list[dict] = []
    total = None
    pages = 0

    def _page(n: int) -> tuple[list[dict], bool]:
        """抓第 n 页，返回 (解析后的行, 是否还有数据)。"""
        nonlocal total
        # 这个接口**会间歇性给空**（同一个帖子，第 8 页有数据、第 3 页却返回空）。
        # 空页重试一次，别把「一次抽风」写成「接口截断」（2026-11-26 实测）。
        for attempt in range(2):
            try:
                r = get_json("%s?id=%s&page=%d"
                             % ((E.base.m + '/api/statuses/repostTimeline'), mid, n)) or {}
            except Exception:                               # noqa: BLE001
                r = {}
            data = r.get("data") or []
            if isinstance(data, dict):
                total = data.get("total_number") or total
                data = data.get("data") or []
            if data:
                return list(data), True
            if attempt == 0:
                time.sleep(1.5)
        return [], False

    head, ok = _page(1)
    if not ok:
        return {"edges": [], "pages": 0, "complete": True, "total": total or 0,
                "reach": 0, "blocked_at": 1, "fetched_at": time.time(),
                "psize": 0, "last": 0, "plan": [], "page_stats": [],
                "reachable": 0, "stop_reason": "no_data"}
    pages = 1
    # 每页实际返回多少条要**量**，不能假设 20：实测 repostTimeline 一页只给 10 条，
    # 按 20 算会把 2 页的帖当成 1 页，于是 `complete=True` 而实际只抓到一半（2026-11-26 修）。
    psize = max(1, len(head))
    last = max(1, -(-int(total or 0) // psize)) if total else 1
    # 大帖（几万转）顺序翻页只能覆盖 0.1%。而且接口**会截断深页**（6.9 万转的帖
    # 第 3457 页返回 None）。所以先二分探出「最深可翻页 M」，再在 [1, M] 里等距抽样——
    # 不探直接取末页，拿到的全是空页，等于只抓了最新那一页（2026-11-26 改）。
    cache: dict[int, list] = {1: head}

    def get(n: int):
        if n not in cache:
            cache[n], _ = _page(n)
        return cache[n]

    top = min(last, PAGE_CAP)
    reachable = 1
    if 1 < top <= 8:
        # 小帖（≤8 页）用指数步进会一步跨过全部页（cur=8 > top 时循环不执行），
        # `reachable` 停在 1、plan 只有 [1] —— 52 条转发只取到 8 条，对账永远重合 0。
        for n in range(2, top + 1):
            if not get(n):
                break
            reachable = n
    elif top > 8:
        cur = 8
        while cur <= top:
            if not get(cur):
                break
            reachable = cur
            cur *= 2
        hi = min(cur, top)
        while reachable + 1 < hi:
            mid = (reachable + hi) // 2
            if get(mid):
                reachable = mid
            else:
                hi = mid
        # 指数步进可能刚好跳过一个非空页，再补一次确认
        if reachable < top and get(min(reachable + 1, top)):
            reachable = min(reachable + 1, top)

    if reachable <= max_pages:
        plan = list(range(1, reachable + 1))
    else:
        step = max(1, reachable // max_pages)
        plan = list(range(1, reachable + 1, step))[:max_pages - 1] + [reachable]
    plan_used: set[int] = set()

    blocked_at = 0
    empty_pages: list[int] = []
    for n in plan:
        if n == 1:
            rows, ok = head, True
        else:
            rows, ok = get(n), bool(cache.get(n))
        if not ok:
            blocked_at = blocked_at or n
            empty_pages.append(n)
            continue
        if n != 1:
            pages += 1
        plan_used.add(n)
        for d in rows:
            u = d.get("user") or {}
            uid = str(u.get("id") or "")
            at = _ts(d.get("created_at"))
            key = (uid, at)
            if not uid or key in seen:
                continue
            seen.add(key)
            edges.append({"uid": uid, "name": u.get("screen_name") or "",
                          "fans": _fans(u), "gender": u.get("gender") or "",
                          "at": at, "text": (d.get("text") or "")[:200],
                          "page": n})
        if len(edges) >= max_edges:
            break

    covered = len(edges) >= min(int(total or 0), MAX_EDGES) if total else False
    complete = (not blocked_at) and (last in plan_used or covered)
    # 截断原因要能写进卡里，别让读者猜「为什么只有 11 条」（2026-11-26 用户要求）
    if complete:
        reason = "ok"
    elif blocked_at:
        reason = "blocked"
    elif last not in plan_used and not covered:
        reason = "sampled"
    elif reachable < last:
        reason = "page_cap"
    elif len(edges) >= max_edges:
        reason = "max_edges"
    else:
        reason = "unknown"
    page_stats = []
    for n in sorted(plan_used):
        rows = [e for e in edges if e.get("page") == n]
        if rows:
            page_stats.append({"page": n, "n": len(rows),
                               "n_small": sum(1 for e in rows
                                              if (e.get("fans") or 0) < 500)})
    return {"edges": edges, "pages": pages, "complete": bool(complete),
            "total": total, "reach": len(edges), "blocked_at": blocked_at,
            "reachable": reachable, "empty_pages": empty_pages,
            "psize": psize, "last": last, "plan": list(plan),
            "page_stats": page_stats, "stop_reason": reason,
            "fetched_at": time.time()}


def _fans(u: dict):
    from src.evidence.audience import _fans as f
    return f(u)


def _dbh(db):
    """接受 `MongoStore` 或 pymongo 的 database —— 两种传法都有人用（R4 之外的必要妥协：
    调用方有的拿着 store（要读 posts），有的拿着库句柄），统一在这里归一。"""
    if db is None:
        return None
    return db.client["monitor"] if hasattr(db, "client") else db


def save(db, mid: str, chain: dict, claim: str = "") -> int:
    """落库（幂等）。返回新写入的条数。"""
    db = _dbh(db)
    if db is None or not chain.get("edges"):
        return 0
    from pymongo import UpdateOne
    mid = str(mid)
    ops = []
    for e in chain["edges"]:
        ops.append(UpdateOne(
            {"seed_mid": mid, "uid": e["uid"], "at": e["at"]},
            {"$set": {"name": e["name"], "fans": e["fans"], "gender": e["gender"],
                      "text": e["text"], "claim": claim or ""},
             "$setOnInsert": {"first_seen": time.time()}},
            upsert=True))
    if not ops:
        return 0
    r = db[COLL].bulk_write(ops, ordered=False)
    try:
        db[COLL].create_index([("seed_mid", 1), ("at", 1)])
        db[COLL].create_index([("uid", 1)])
        db[COLL].create_index([("claim", 1)])
    except Exception as e:
        safe.skip(__file__, e)
        pass
    return (r.upserted_count or 0)


def load(db, mid: str) -> list[dict]:
    db = _dbh(db)
    if db is None:
        return []
    return list(db[COLL].find({"seed_mid": str(mid)},
                              {"_id": 0, "uid": 1, "name": 1, "fans": 1,
                               "gender": 1, "at": 1, "text": 1}).sort("at", 1))


def stats(edges: list[dict], origin_ts: float, delay_key: str = "") -> dict:
    """把一条链压成卡片要的数字：分层、首发、放大器、结构。"""
    from src.evidence.audience import layers as _layers
    n = len(edges)
    fans = sorted([e["fans"] for e in edges if e.get("fans") is not None])
    tiers = {"<100": 0, "100-499": 0, "500-5k": 0, "5k-50k": 0, "≥50k": 0, "未知": 0}
    for e in edges:
        f = e.get("fans")
        if f is None:
            tiers["未知"] += 1
        elif f < 100:
            tiers["<100"] += 1
        elif f < 500:
            tiers["100-499"] += 1
        elif f < 5000:
            tiers["500-5k"] += 1
        elif f < 50000:
            tiers["5k-50k"] += 1
        else:
            tiers["≥50k"] += 1
    out = {"n": n, "tiers": tiers,
           "fans_median": fans[len(fans) // 2] if fans else None,
           "small_share": round((tiers["<100"] + tiers["100-499"]) / max(1, n), 3),
           "bigv_share": round(tiers["≥50k"] / max(1, n), 3),
           # audience.layers() 读的是 `t`；边表里字段叫 `at`，不映射会得到「整层 0 条」
           "layers": _layers([{"t": (e.get(delay_key) + origin_ts) if delay_key and e.get(delay_key) is not None else e.get("at"),
                               "fans": e.get("fans")} for e in edges],
                             origin_ts) if origin_ts else [],
           "first": edges[:10]}
    # 首发：最早 3 个转发者（时间相同按粉丝升序——同秒时小号先发更可疑）
    # 「首发」= 距原帖最近的那条边（不是绝对时间最早的那条：多个种子帖发布时刻不同）
    if delay_key:
        first = sorted([e for e in edges if e.get(delay_key) is not None],
                       key=lambda e: (e[delay_key], e.get("fans") or 0))[:3]
    else:
        first = sorted(edges, key=lambda e: (e.get("at") or 0, e.get("fans") or 0))[:3]
    out["first3"] = first
    out["t_first"] = first[0]["at"] if first else None
    out["delay_min"] = ((first[0][delay_key] / 60.0) if (first and delay_key)
                        else ((out["t_first"] - origin_ts) / 60.0
                              if (out["t_first"] and origin_ts) else None))
    # 放大器：一个号在这条链里转了 ≥3 次，或它的转发后面 10 分钟内出现 ≥5 条
    by_uid: dict[str, list[dict]] = {}
    for e in edges:
        by_uid.setdefault(e["uid"], []).append(e)
    amps = [{"uid": u, "name": v[0]["name"], "n": len(v), "fans": v[0].get("fans")}
            for u, v in by_uid.items() if len(v) >= 3]
    amps.sort(key=lambda r: -r["n"])
    out["amplifiers"] = amps[:8]
    out["repeat_share"] = round(sum(r["n"] for r in amps) / max(1, n), 3)
    return out


# ── 从 `post_stats` 反推「什么时候开始起量」 ──────────────────────────
# 为什么需要它：6.9 万转的帖，接口只允许翻到最近几十条（覆盖 0.0%），
# 转发边永远答不出「谁先转」。但 `post_stats` 一直在按分钟记转/评/赞，
# 「增量第一次明显高于自身基线」的时刻是**可算的**——它答的不是「谁」，
# 而是「什么时候」：几点几分这条帖从没人理变成被推。
#
# 口径（写进卡片）：
#   * 增量按相邻两点差算，除以间隔分钟数 → 「每分钟转发」；
#   * 基线取所有间隔的**中位数**（不是均值：一次爆发会把均值抬走）；
#   * 起量 = 第一个「每分钟转发 ≥ max(BURST_MIN, 4×基线)」的点，
#     且该点之后的总量 ≥ 全程的 20%（防止单点抖动）；
#   * 采样间隔中位 > 15 分钟时给 `thin=True`——我们看得太稀，别当结论。
BURST_MIN = 0.5          # 每分钟至少 0.5 条才叫起量


def burst_of(series) -> dict:
    """纯函数：从 [(t, reposts)] 找「第一次明显起量」的时刻。

    基线取速率**中位数**（不是均值：一次爆发会把均值抬走），
    阈值 = max(BURST_MIN, 4×基线)；起量点还要求「之后的量 ≥ 全程 20%」，
    否则单点抖动也会被认成起量。
    """
    rows = sorted((float(t), int(n)) for t, n in series if n is not None)
    if len(rows) < 3:
        return {"n": len(rows)}
    gaps = sorted((b[0] - a[0]) for a, b in zip(rows, rows[1:]) if b[0] > a[0])
    gap_med = (gaps[len(gaps) // 2] / 60.0) if gaps else 0.0
    rates = []
    for a, b in zip(rows, rows[1:]):
        dt = (b[0] - a[0]) / 60.0
        if dt > 0:
            rates.append((b[0], max(0, b[1] - a[1]) / dt, b[1] - a[1], a[1]))
    if not rates:
        return {"n": len(rows)}
    base = sorted(r[1] for r in rates)[len(rates) // 2]
    thr = max(BURST_MIN, base * 4.0)
    total = rows[-1][1]
    burst = None
    for t, rate, inc, before in rates:
        if rate < thr:
            continue
        if total >= 20 and (total - before) / max(1, total) < 0.20:
            continue
        burst = {"at": t, "rate_per_min": round(rate, 2), "inc": int(inc)}
        break
    return {"n": len(rows), "t_first": rows[0][0], "t_last": rows[-1][0],
            "gap_med_min": round(gap_med, 1), "thin": bool(gap_med > 15),
            "base_rate": round(base, 3), "thr": round(thr, 2),
            "burst": burst, "reposts_last": total,
            "span_h": round((rows[-1][0] - rows[0][0]) / 3600.0, 1)}


def origin_from_stats(db, mid: str) -> dict:
    from src.cascade import _ts as _c_ts
    if db is None:
        return {}
    S = db.client["monitor"]["post_stats"]
    rows = []
    for r in S.find({"meta.mid": str(mid)}, {"at": 1, "reposts": 1, "likes": 1,
                                             "comments": 1}):
        at = _c_ts(r.get("at"))
        if at > 0:
            rows.append((at, int(r.get("reposts") or 0),
                         int(r.get("comments") or 0), int(r.get("likes") or 0)))
    return burst_of([(r[0], r[1]) for r in rows])


def young_seeds(db, max_age_h: float = 12.0, min_reposts: int = 20,
                max_reposts: int = 400, limit: int = 3) -> list[dict]:
    """发布 ≤max_age_h 小时、转发在 [min_reposts, max_reposts]、还没抓过链的帖。

    为什么只抓「年轻的」：转发少时接口能一次翻到底（几条到几十页），
    那时抓到的边就是**全量**，首发时序是真的「首发」；等它涨到几万转，
    接口就只给最近一小段，永远补不回来。
    """
    import time as _t
    if db is None:
        return []
    P = db.client["monitor"]["posts"]
    H = db.client["monitor"]["hot_posts"]
    E = db.client["monitor"]["diffusion_edges"]
    have = set(x for x in E.distinct("seed_mid"))
    now = _t.time()
    seen: set[str] = set()
    out = []
    q = {"reposts": {"$gte": min_reposts, "$lte": max_reposts}}
    docs = list(P.find(q, {"mid": 1, "reposts": 1, "comments": 1, "likes": 1,
                           "topic": 1, "when": 1, "text": 1, "name": 1}))
    docs += list(H.find(q, {"mid": 1, "reposts": 1, "comments": 1, "likes": 1,
                            "when": 1, "text": 1, "name": 1, "word": 1}))
    for d in docs:
        mid = str(d.get("mid") or "")
        if not mid or mid in have or mid in seen:
            continue
        from src.cascade import _publish_ts
        t0 = _publish_ts(d)
        if t0 <= 0:
            continue
        age_h = (now - t0) / 3600.0
        if age_h < 0 or age_h > max_age_h:
            continue
        seen.add(mid)
        d["mid"] = mid
        d["age_h"] = round(age_h, 2)
        d["t0"] = t0
        d["word"] = d.get("word") or d.get("topic") or ""
        out.append(d)
    # 先抓「刚起量的」：转发少 = 一次能翻到底 = 拿到的边就是全量
    out.sort(key=lambda d: (d["age_h"], -int(d.get("reposts") or 0)))
    return out[:limit]
