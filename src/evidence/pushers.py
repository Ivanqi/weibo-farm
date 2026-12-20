"""「谁在推」：把一个说法簇里出现的账号，变成**能点开复核**的名单。

为什么单独一段（而不是塞进 §4 转发者画像）：
- §4 答的是「转发的人长什么样」（统计口径：粉丝档、性别、属地分布）；
- 这一段答的是「具体是哪几个号在推，他们平时还干什么」——读者要能点开微博核对。

只用库里已有的数据（零额外请求）：
- `rows` 里的帖子（uid/name/followers/when_ts）
- `monitor.posts` 里该 uid 出现过多少个不同议题（跨议题 = 惯犯线索）
"""
from __future__ import annotations
from src.endpoints import E

import datetime as dt
from collections import defaultdict

from src import nums as NU
from src import times as T
from src.account_kind import kind_of

CACHE: dict[str, dict] = {}


def _db(db):
    """兼容 MongoStore 与 pymongo Database。"""
    c = getattr(db, "client", None)
    return db.client["monitor"] if c is not None else db


def build(db, rows, top: int = 8) -> dict:
    """按「发了多少帖」排序，取前 top 个号，补上跨议题次数。"""
    agg = defaultdict(lambda: {"uid": "", "name": "", "n": 0, "fans": None,
                               "first": None, "last": None})
    for r in rows:
        uid = str(r.get("uid") or "")
        if not uid:
            continue
        a = agg[uid]
        a["uid"] = uid
        a["name"] = a["name"] or (r.get("name") or "")
        a["n"] += 1
        f = NU.to_int(r.get("followers"), None)
        if f is not None and f > 0:
            a["fans"] = f if a["fans"] is None else max(a["fans"], f)
        t = T.pub_ts(r)
        if t:
            a["first"] = t if a["first"] is None else min(a["first"], t)
            a["last"] = t if a["last"] is None else max(a["last"], t)

    out = sorted(agg.values(), key=lambda a: (-a["n"], -(a["fans"] or 0)))[:top]

    # 跨议题次数：这些号在 monitor.posts 里出现在几个不同议题
    d = _db(db)
    uids = [a["uid"] for a in out]
    seen = defaultdict(set)
    if uids:
        for p in d["posts"].find({"uid": {"$in": uids}}, {"uid": 1, "topic": 1}):
            if p.get("topic"):
                seen[str(p["uid"])].add(p["topic"])
    for a in out:
        a["topics"] = len(seen.get(a["uid"], ()))
        a["kind"] = kind_of(a["name"])

    # 谁先发：按发布时间取最早的三条（同一号只算一次）
    timed = [r for r in rows if T.pub_ts(r)]
    timed.sort(key=lambda r: T.pub_ts(r))
    firsts, seen_uid = [], set()
    for r in timed:
        u = str(r.get("uid") or "")
        if not u or u in seen_uid:
            continue
        seen_uid.add(u)
        firsts.append({"uid": u, "name": r.get("name") or "", "t": T.pub_ts(r),
                       "fans": NU.to_int(r.get("followers"), None)})
        if len(firsts) >= 3:
            break

    # 同一分钟共发：按分钟分桶，取 ≥2 个不同号的桶
    buckets = defaultdict(set)
    for r in timed:
        m = int(T.pub_ts(r) // 60)
        buckets[m].add(str(r.get("uid") or ""))
    bursts = sorted(((m, len(u)) for m, u in buckets.items() if len(u) >= 2),
                    key=lambda x: -x[1])[:3]

    return {"rows": out, "n_uids": len(agg), "shown": len(out),
            "firsts": firsts,
            "bursts": [{"t": m * 60, "n": n} for m, n in bursts]}


def _fans(v) -> str:
    if v is None:
        return "未知"
    if v >= 10000:
        return "%.1f万" % (v / 10000.0)
    return str(v)


KIND_CN = {"gov": "政务", "media": "媒体", "org": "机构", "person": "个人"}


def lines(p: dict) -> list[str]:
    if not p or not p.get("rows"):
        return ["- **谁在推**：没有可指认的账号（样本里 uid 为空）"]

    out = ["- **谁在推**：样本里共 %d 个号，按发帖数取前 %d 个（都能点开复核）："
           % (p["n_uids"], p["shown"]), ""]
    out.append("| 账号 | 粉丝 | 类型 | 帖数 | 首发 | 出现在几个议题 |")
    out.append("|---|---|---|---|---|---|")
    for a in p["rows"]:
        out.append(('| [%s](' + E.base.w + '/u/%s) | %s | %s | %d | %s | %d |')
                   % (a["name"] or a["uid"], a["uid"], _fans(a["fans"]),
                      KIND_CN.get(a["kind"], a["kind"]), a["n"],
                      T.fmt(a["first"]) if a["first"] else "?", a["topics"]))

    # 谁先发
    fs = p.get("firsts") or []
    if fs:
        out.append("")
        out.append("**谁先发的**（按发布时间，同一号只取最早一条）：")
        out.append("")
        for a in fs:
            out.append(('- %s —— [%s](' + E.base.w + '/u/%s)（粉丝 %s）')
                       % (T.fmt(a["t"]), a["name"] or a["uid"], a["uid"], _fans(a["fans"])))
    bs = p.get("bursts") or []
    if bs:
        out.append("")
        out.append("**同一分钟内 ≥2 个号发同一说法**（分钟 / 号数）：")
        out.append("")
        for b in bs:
            out.append("- %s —— **%d 个号**" % (T.fmt(b["t"]), b["n"]))
    else:
        out.append("")
        out.append("**同一分钟内 ≥2 个号发同一说法**：没有 —— 这一批是分散发的，不是同时齐发。")

    # 一句判读：只指向「可复核的事实」，不下定性
    multi = [a for a in p["rows"] if a["topics"] >= 3]
    low = [a for a in p["rows"] if (a["fans"] or 0) < 100]
    if multi:
        out.append("")
        out.append("- 其中 **%d 个号在 ≥3 个议题里出现过**（%s）——这类跨议题活跃是惯犯线索，"
                   "不构成定性：媒体号、营销号也会这样。"
                   % (len(multi), "、".join((a["name"] or a["uid"])[:12] for a in multi[:4])))
    if low:
        out.append("- 前 %d 个号里有 **%d 个粉丝 <100**；粉丝缺失记为「未知」，不当 0（R7）。"
                   % (p["shown"], len(low)))
    return out
