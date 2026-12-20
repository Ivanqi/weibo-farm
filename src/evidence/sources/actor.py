"""账号档案卡（actor）：一张卡 = 一个号在我们库里的全部行为。

为什么要有这个卡型（2026-11-28 定的方向）：现有三张卡的主语都是「议题 / 词条 / 说法」，
读者看完仍不知道「谁在推」。domain 卡更糟 —— 主语换成了「域」，离人更远。
这张卡把主语换回 **uid**，跨议题、跨事件累积，回答四个问题：

1. 它在哪些议题/词条出现过（广度）
2. 每次做了什么（原文 + 时间 + 是否同骨架 / 同批注册 / 齐发）
3. 它平时是什么号（领域画像、粉丝与互动是否背离）
4. 它和哪些号一起出现过（同批、同骨架、同 seed）

数据全部来自已有集合，**零额外请求**（领域画像走缓存，缺就留空不说假话）。
"""

from __future__ import annotations
from src.endpoints import E

from src import nums as NU

import time
from collections import Counter
from datetime import datetime, timedelta, timezone

from src import account_kind as AK
from src import generator as SK
from src.evidence import demog as DG
from src import safe

CST = timezone(timedelta(hours=8))
DAYS_DEFAULT = 30
MAX_POSTS = 200


def _ts(v) -> float:
    if isinstance(v, (int, float)):
        return float(v) if v > 1e9 else 0.0
    s = str(v or "").strip()
    if s.isdigit() and len(s) >= 10:
        return float(s)
    for fmt in ("%a %b %d %H:%M:%S %z %Y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt).timestamp()
        except Exception as e:
            safe.skip(__file__, e)
            continue
    return 0.0


def _t(ts: float) -> str:
    return datetime.fromtimestamp(ts, CST).strftime("%m-%d %H:%M") if ts else "—"


def gather(db, uid: str, days: int = DAYS_DEFAULT) -> dict:
    """把一个号的行捞出来（posts + hot_posts + 检测行里的批次证据）。"""
    uid = str(uid)
    cut = time.time() - days * 86400
    rows: list[dict] = []
    for name, key in (("posts", "posts"), ("hot_posts", "hot_posts")):
        for r in db[key].find({"uid": uid}).limit(MAX_POSTS * 2):
            ts = _ts(r.get("when_ts") or r.get("t") or r.get("ts") or r.get("when"))
            if ts and ts < cut:
                continue
            rows.append({
                "mid": str(r.get("mid") or ""), "uid": uid,
                "name": r.get("name") or r.get("screen_name") or "",
                "text": (r.get("text") or "").strip(), "t": ts,
                "topic": r.get("topic") or r.get("word") or "",
                "likes": int(r.get("likes") or 0),
                "reposts": int(r.get("reposts") or 0),
                "comments": int(r.get("comments") or 0),
                "fans": NU.to_int(r.get("followers") or r.get("fans")),
                "src": r.get("src") or "",
                "seed": str(r.get("seed") or ""),
                "verified": int(r.get("verified_type") or -1),
            })
    rows.sort(key=lambda r: -(r["t"] or 0))
    return {"uid": uid, "rows": rows, "days": days}


def analyse(db, uid: str, days: int = DAYS_DEFAULT, cache: dict | None = None) -> dict:
    g = gather(db, uid, days)
    rows = g["rows"]
    if not rows:
        return {"uid": uid, "rows": [], "n": 0}

    topics = Counter(r["topic"] for r in rows if r["topic"])
    seeds = Counter(r["seed"] for r in rows if r["seed"])
    skels = Counter(SK.skeleton(r["text"]) for r in rows if len(r["text"]) >= 20)
    name = next((r["name"] for r in rows if r["name"]), "")
    fans = max((r["fans"] for r in rows), default=0)

    # 粉丝 × 互动背离：帖量不少但赞几乎为 0
    likes = [r["likes"] for r in rows]
    zero_like = sum(1 for x in likes if x == 0) / max(1, len(likes))

    p = {}
    cache = cache if cache is not None else DG.load_cache()
    row0 = cache.get("p:" + uid) or {}
    if isinstance(row0, dict) and row0.get("top"):
        p = row0

    out = {
        "uid": uid, "name": name, "kind": AK.label(AK.kind_of(name)),
        "n": len(rows), "n_topics": len(topics), "topics": topics.most_common(8),
        "seeds": seeds.most_common(5), "zero_like": round(zero_like, 3),
        "fans": fans, "likes_med": sorted(likes)[len(likes) // 2] if likes else 0,
        "skel_top": skels.most_common(3), "rows": rows, "days": days,
        "domain": (p.get("top") or ""), "domain_share": p.get("share") or 0.0,
        "domain_n": p.get("ns") or 0,
    }
    return out


def _peers(db, a: dict, cap: int = 8) -> list[tuple[str, int]]:
    """跟它一起出现过的号：同 seed 的转发伙伴（按共同 seed 数排）。"""
    uids = [s for s, _ in a["seeds"][:3] if s]
    if not uids:
        return []
    c: Counter = Counter()
    for s in uids:
        for r in db["posts"].find({"seed": s}, {"uid": 1}).limit(400):
            u = str(r.get("uid") or "")
            if u and u != a["uid"]:
                c[u] += 1
    return c.most_common(cap)


def render(a: dict, peers: list[tuple[str, int]]) -> str:
    L: list[str] = []
    A = L.append
    if not a.get("n"):
        A("## 0. 结论")
        A("这个号在近 %d 天里没有出现在我们的采集范围（0 条帖）。可能是：没被采集到、"
          "或者它只评论不发言。" % a.get("days", DAYS_DEFAULT))
        return "\n".join(L)
    A("## 0. 结论")
    A("**%s**（uid `%s`）· %s · 近 %d 天出现 **%d 条帖**、跨 **%d 个议题/词条**。"
      % (a["name"] or "（无名）", a["uid"], a["kind"], a["days"], a["n"], a["n_topics"]))
    A("")
    if a["n_topics"] >= 3:
        A("> 它出现在 3 个以上议题里 —— 这类号要么是真·跨界用户，要么是被同一批人"
          "反复派到不同议题下。区分靠下面第 3 段（同骨架/同 seed）。")
    else:
        A("> 它只在 %d 个议题里出现 —— 更像该议题的常规参与者，不是跨议题作业。" % a["n_topics"])
    A("")
    A("## 1. 它在哪些议题出现")
    A("| 议题/词条 | 帖数 |")
    A("|---|---|")
    for t, n in a["topics"]:
        A("| %s | %d |" % (t, n))
    A("")
    A("## 2. 它做了什么（按时间，最多 20 条）")
    A("| 时间 | 议题 | 原文 | 赞/转/评 | 链接 |")
    A("|---|---|---|---|---|")
    for r in a["rows"][:20]:
        txt = " ".join((r["text"] or "").split())[:70].replace("|", "/")
        A(('| %s | %s | %s | %d/%d/%d | [原帖](' + E.base.m + '/detail/%s) |')
          % (_t(r["t"]), r["topic"][:10], txt or "（空）", r["likes"], r["reposts"],
             r["comments"], r["mid"]))
    A("")
    A("## 3. 它是不是在跟别人用同一套东西")
    if a["skel_top"]:
        A("| 骨架（前 40 字） | 它用了几次 |")
        A("|---|---|")
        for s, n in a["skel_top"]:
            A("| %s | %d |" % ((" ".join(s.split())[:40].replace("|", "/")), n))
        A("")
        A("> 同一骨架被它自己用多次 = 模板化发言；下面第 4 段看这套模板别人是不是也在用。")
    if a["seeds"]:
        A("")
        A("| 它转的原帖 | 次数 |")
        A("|---|---|")
        for s, n in a["seeds"]:
            A(('| [%s](' + E.base.m + '/detail/%s) | %d |') % (s, s, n))
    if peers:
        A("")
        A("## 4. 跟它一起出现的号")
        A("| uid | 一起出现过（同 seed 条数） |")
        A("|---|---|")
        for u, n in peers:
            A("| `%s` | %d |" % (u, n))
        A("")
        A("> 这批号不是「关注关系」，是**同一个原帖下一起转发**的关系。")
    A("")
    A("## 5. 它平时是什么号")
    A("| 项 | 值 |")
    A("|---|---|")
    A("| 账号名 | %s（判为 %s） |" % (a["name"] or "—", a["kind"]))
    A("| 粉丝 | %d |" % a["fans"])
    A("| 帖均赞 | %d（零赞帖占 %.0f%%） |" % (a["likes_med"], 100 * a["zero_like"]))
    if a["domain"]:
        A("| 平时发什么（领域） | %s（%.0f%%，样本 %d 条） |"
          % (a["domain"], 100 * a["domain_share"], a["domain_n"]))
    else:
        A("| 平时发什么（领域） | 没核到（缓存里没有这个号的博文样本） |")
    A("")
    A("## 6. 怎么复核 + 局限")
    A("```bash")
    A("bash mongo.sh actor %s --days %d        # 重出这张卡" % (a["uid"], a["days"]))
    A("bash mongo.sh uidtime --uid %s          # 看它的时间线" % a["uid"])
    A("```")
    A("局限：①只统计我们采到的那部分（议题线 + 热搜线），不是它的全部微博；"
      "②领域画像靠最近博文，**点赞列表他人不可见**（接口回落成他的微博，已验证）；"
      "③「一起出现」只算同 seed 转发，评论区的互动没算进来。")
    return "\n".join(L)
