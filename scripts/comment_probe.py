"""评论区观测常驻：把「热搜帖的前排评论」变成库里的数据，而不是出卡时现抓一次。

## 为什么需要它

2026-11-26 核出来的结构性事实：`monitor.comments` 只覆盖 49 个 mid，与当天热搜
**交集 0** —— 因为评论只有出卡那一下现抓（`src/evidence/sources/comments.py`），
用完就扔。于是「水军在评论区」这句话我们从来没验过：不是判据不行，是**没看过**。

这个进程每 `--interval` 秒挑几条高热帖，抓 1~2 页前排评论，按 `(mid, cid)` 幂等
落 `monitor.comments`（字段与已有文档一致：mid/cid/at/fans/fetched_at/likes/
name/text/topic/uid）。控评形态（同一句 + 多号 + 10 分钟内 + 零赞）在抓完当场算，
结果写 `monitor.comment_probe`（每 mid 一条），供卡片与查询复用。

## 口径

- `at` 是**评论时间**（微博给的 `created_at`），`fetched_at` 是我们抓到的时刻，两者分列（R6）。
- `fans` 缺失记 0 并在统计里单列「未知」，不当成「0 粉」（R7）。
- 控评组要求 ≥3 个**不同 uid** 发同一句（去表情去标点后 4-gram 包含率 ≥0.8）
  且这些评论时间跨度 ≤10 分钟 —— 真人不会在 10 分钟内齐刷刷说同一句。
- 只用 1 页（20 条）作为默认：前排才是控评的位置，深翻页拿的是别人的对话。
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import hashlib
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from src.endpoints import E

from pymongo import MongoClient                                    # noqa: E402

from src import heartbeat as HB                                    # noqa: E402
from src.mongo_store import plain_text as _pt          # noqa: F401  (旧调用保留)
from src.mongo_store import text_pair as _pair
from src.mongo_store import parse_when                             # noqa: E402
from src import safe

COMMENTS = "comments"
PROBE = "comment_probe"
MIN_COMMENTS = int(os.environ.get("CP_MIN_COMMENTS", "50"))
# 水军锚点帖的评论门槛：案卷挑的是「齐发」，不是「热帖」，评论数常常只有个位数。
ANCHOR_MIN_COMMENTS = int(os.environ.get("CP_ANCHOR_MIN_COMMENTS", "3"))
COOLDOWN_H = float(os.environ.get("CP_COOLDOWN_H", "6"))
PER_ROUND = int(os.environ.get("CP_PER_ROUND", "3"))
PAGES = int(os.environ.get("CP_PAGES", "3"))  # 2026-12-07: 1→3（每帖 20→60 条）；20 条时 Wilson CI ±18 点，任何比例都撑不住
HOT_WINDOW_H = float(os.environ.get("CP_HOT_WINDOW_H", "12"))
TOPIC_WINDOW_H = float(os.environ.get("CP_TOPIC_WINDOW_H", "24"))
PROF_BUDGET = int(os.environ.get("CP_PROF_BUDGET", "6"))   # 每帖核几个评论者的主页
TIER_MIN = tuple(int(x) for x in os.environ.get("CP_TIER_MIN", "50,20,8").split(","))
# 带货/控评/游戏这三层的帖子评论数天然低（券码就在评论区，但总共只有几条），
# 用热搜那套 50 条门槛等于永远看不见它们。所以按 dom 字段单独放宽。
DOM_MIN_COMMENTS = int(os.environ.get("CP_DOM_MIN_COMMENTS", "3"))
DOM_WINDOW_H = float(os.environ.get("CP_DOM_WINDOW_H", "48"))
DOMS = ("电商带货", "影视控评", "游戏营销")
NAME = "cprobe"


def _db():
    uri = os.environ.get("MONGO_URI", "mongodb://127.0.0.1:27017")
    return MongoClient(uri)["monitor"]


def _client():
    """拿一个登录态可用的客户端（复用采集号）。"""
    from src.antiban import AccountStore
    from src.client import WeiboClient
    from src.config import load
    from src.session import Session

    cfg = load()
    store = AccountStore(ROOT / "data" / "accounts.json")
    cands = [a for a in store.active() if getattr(a, "crawl", False)] + list(store.active())
    for st in cands:
        sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                             "fingerprint": st.fingerprint})
        sess.ensure_m_weibo()
        c = WeiboClient(sess)
        try:
            if (c.api_config().get("data") or {}).get("login"):
                return c
        except Exception as e:
            safe.skip(__file__, e)
            continue
    return None


def _norm(s: str) -> str:
    """去表情、@、话题、标点，只留字与数字。"""
    import re
    s = re.sub(r"\[[^\]]{1,8}\]", "", s or "")
    s = re.sub(r"@[\w\-\u4e00-\u9fa5]{1,20}", "", s)
    s = re.sub(r"#([^#]{1,30})#", r"\1", s)
    s = re.sub(r"https?://\S+", "", s)
    s = re.sub(r"[^\w\u4e00-\u9fa5]+", "", s)
    return s


def _utc(ts: float) -> dt.datetime:
    """epoch → naive UTC datetime（时序集合统一存 naive UTC，读出再加 8 小时）。"""
    return dt.datetime.fromtimestamp(ts, dt.UTC).replace(tzinfo=None)


def _ts(at: str) -> float:
    w = parse_when(at or "")
    return w.timestamp() if w else 0.0


def _cands(db, limit: int) -> list:
    """挑「评论多、还没抓过」的帖：热搜帖优先，不够再补议题帖（`posts`）。

    议题帖的字段与热搜帖不同（`when` 而不是 `ts`、`topic` 而不是 `words`），
    这里统一成同一形状再交给 `probe_one` —— 否则控评观测永远只覆盖热搜那一路，
    而「议题帖底下更可能有组织化评论」恰恰是这个进程想验的假设。
    """
    now = time.time()
    recent = db[COMMENTS].distinct("mid", {"fetched_at": {
        "$gte": _utc(now - COOLDOWN_H * 3600)}})
    seen = set(recent)
    out, dedup = [], set()

    def _take(rows, keep):
        for r in rows:
            m = str(r.get("mid") or "")
            if not m or m in dedup or m in seen:
                continue
            dedup.add(m)
            out.append(keep(r))
            if len(out) >= limit:
                return True
        return False

    # 0) 水军判据点过名的锚点帖优先：那张帖底下才是「有组织评论」最可能出现的地方。
    #    它们的评论数常常不高（案卷挑的是齐发，不是热帖），所以门槛单独放宽到 ANCHOR_MIN_COMMENTS。
    try:
        # 锚点存在**检测线库**里（`spam.<day>`），不是 monitor 库 —— 早先写成
        # `db["spam." + day]`（db 是 monitor）→ 永远 0 行，锚点来源一天都没生效过。
        from src.mongo_store import line_of
        sdb = db.client[line_of("spam")]
        _anch, _days = [], []
        for _d in (0, 1):                       # 今天的案卷 + 昨天跨零点的案卷
            _days.append(time.strftime("%Y%m%d", time.localtime(now - _d * 86400)))
        for _day in _days:
            if _day not in sdb.list_collection_names():
                continue
            for r in sdb[_day].find(
                    {"module": "spam", "detail.anchor.seed": {"$exists": True}},
                    {"detail.anchor": 1, "_id": 0}).limit(60):
                _a = (r.get("detail") or {}).get("anchor") or {}
                if _a.get("seed"):
                    _anch.append(str(_a["seed"]))
        _anch = list(dict.fromkeys(_anch))
        if _anch:
            # 锚点帖多数来自热搜那一路（`hot_posts`），议题线（`posts`）常常没有它。
            arows, _seen_mid = [], set()
            for _coll in ("posts", "hot_posts"):
                for r in db[_coll].find(
                        {"mid": {"$in": _anch}, "comments": {"$gte": ANCHOR_MIN_COMMENTS}},
                        {"_id": 0, "mid": 1, "topic": 1, "words": 1, "word": 1,
                         "name": 1, "text": 1, "comments": 1, "likes": 1,
                         "when": 1, "when_ts": 1}).limit(limit * 6):
                    _m = str(r.get("mid") or "")
                    if not _m or _m in _seen_mid:
                        continue
                    _seen_mid.add(_m)
                    _w = r.get("topic") or r.get("word") or ""
                    arows.append(dict(r, words=[_w], src="anchor"))
            if arows and _take(arows, lambda r: r):
                return out
    except Exception as e:
        safe.skip(__file__, e)

    # 1) 三个「投放不为曝光」的域：券帖/短评/福利帖。它们的评论区就是券码与口径的落点，
    #    但评论数很低，所以用独立的低门槛（DOM_MIN_COMMENTS）与长窗口（DOM_WINDOW_H）。
    try:
        drows = list(db["hot_posts"].find(
            {"dom": {"$in": list(DOMS)}, "comments": {"$gte": DOM_MIN_COMMENTS},
             "ts": {"$gte": now - DOM_WINDOW_H * 3600}},
            {"_id": 0, "mid": 1, "words": 1, "word": 1, "dom": 1, "name": 1,
             "text": 1, "comments": 1, "likes": 1})
            .sort("comments", -1).limit(limit * 6))
        if drows:
            for r in drows:
                r.setdefault("words", [r.get("word") or r.get("dom") or ""])
            if _take(drows, lambda r: dict(r, src="domain")):
                return out
    except Exception as e:
        safe.skip(__file__, e)
        pass

    q = {"comments": {"$gte": MIN_COMMENTS},
         "ts": {"$gte": now - HOT_WINDOW_H * 3600}}
    rows = list(db["hot_posts"].find(q, {"_id": 0, "mid": 1, "words": 1, "name": 1,
                                         "text": 1, "comments": 1, "likes": 1})
                .sort("comments", -1).limit(limit * 6))
    if _take(rows, lambda r: dict(r, src="hot")):
        return out

    # 议题帖：posts 只有 when（发布时间字符串），按发布时间近 TOPIC_WINDOW_H 小时挑。
    # 门槛逐级下调（50 → 20 → 8）：高热帖一天只有二三十条，6 小时冷却一过就没候选了，
    # 而「评论少但组织化」恰恰是小号控评更常见的形态，宁可多看几条低评论量的。
    for floor in TIER_MIN:
        pcut = now - TOPIC_WINDOW_H * 3600
        # `posts` 的时间字段是 `when_ts`（epoch）/`when`（字符串）/`fetched_at`（抓取），
        # 没有 `ts` —— 用 when_ts 在服务端筛，否则按 comments 排序取前几十条全是老爆帖，
        # 一进 Python 就被 24 小时窗口全部滤掉（第一版就是这样恒返回 0 候选）。
        prows = list(db["posts"].find(
            {"comments": {"$gte": min(floor, MIN_COMMENTS)},
             "when_ts": {"$gte": pcut}},
            {"_id": 0, "mid": 1, "topic": 1, "name": 1, "text": 1,
             "comments": 1, "likes": 1, "when": 1, "when_ts": 1})
            .sort("comments", -1).limit(limit * 12))
        fresh = []
        for r in prows:
            if int(r.get("comments") or 0) < floor:
                continue
            w = parse_when(r.get("when") or "")
            if not w or w.timestamp() < pcut:
                continue
            fresh.append(dict(r, words=[r.get("topic") or ""], src="topic"))
        if fresh and _take(fresh, lambda r: r):
            return out
    return out


def _dups(rows: list) -> list:
    """控评组：同一句 + ≥3 个号 + 10 分钟内。"""
    g = collections.defaultdict(list)
    for r in rows:
        k = _norm(r["text"])
        if len(k) >= 6:
            g[k].append(r)
    out = []
    for k, v in g.items():
        uids = {x["uid"] for x in v}
        if len(uids) < 3:
            continue
        ts = sorted(x["t"] for x in v if x.get("t"))
        span = (ts[-1] - ts[0]) / 60.0 if len(ts) >= 2 else 999.0
        if span > 10:
            continue
        out.append({"text": k[:40], "n_uids": len(uids), "n": len(v),
                    "span_min": round(span, 1),
                    "likes_max": max(x["likes"] for x in v),
                    "uids": sorted(uids)[:10]})
    out.sort(key=lambda x: (-x["n_uids"], -x["n"]))
    return out


def _profiles(cli, rows: list, cap: int) -> dict:
    """核几个评论者的主页：性别 / 属地 / 注册日。零结果也要能说清「问了几个人」。

    `demog.detail` 走 `weibo.com/ajax/profile/detail`，**必须带 `Referer: https://weibo.com/`**
    （不带就 403，与账号无关）。这里优先问「高赞 + 出现在控评组里的号」——普通路人的
    画像对判断「是不是组织化」没有信息量，先问最可能是水军的那些。
    """
    if cap <= 0 or not rows:
        return {"n_prof": 0, "n_det": 0}
    from src.evidence import demog as DG

    hot_uids = []
    for g in _dups(rows):
        hot_uids.extend(g.get("uids") or [])
    for r in sorted(rows, key=lambda x: -(x.get("likes") or 0)):
        hot_uids.append(r.get("uid"))
    uids = [u for u in dict.fromkeys(hot_uids) if u]

    gj = getattr(getattr(cli, "s", None), "get_json", None) or getattr(cli, "get_json", None)
    if gj is None:
        return {"n_prof": 0, "n_det": 0, "why": "no get_json"}

    def _gj(url):
        # 注意 kwargs 名：`Session.request()` 收的是 `referer=` / `extra_headers=`，
        # 传 `headers=` 会 TypeError（src/vetting.py 里同款注释，踩过一次）。
        return gj(url, referer=(E.base.w + '/'))

    cache = DG.load_cache()
    try:
        profs = DG.harvest(_gj, uids, cap=cap, cache=cache, throttle=1.2)
        dets = DG.harvest_details(_gj, [p["uid"] for p in profs if p.get("ok")],
                                  cap=cap, cache=cache, throttle=1.2)
    except Exception as e:                                        # noqa: BLE001
        return {"n_prof": 0, "n_det": 0, "why": "%s: %s" % (type(e).__name__, e)}
    finally:
        DG.save_cache(cache)

    s = DG.summarize(profs, dets)
    ips = collections.Counter(d.get("ip") for d in dets if d.get("ip"))
    days = collections.Counter(d.get("reg_day") for d in dets if d.get("reg_day"))
    return {"n_prof": s.get("n", 0), "n_tried": s.get("n_tried", 0),
            "n_det": sum(1 for d in dets if d.get("ok")),
            "female_share": s.get("female_share"),
            "fans_median": s.get("fans_median"),
            "default_avatar": sum(1 for p in profs if p.get("default_avatar")),
            "ip_top": ips.most_common(5),
            "reg_day_top": days.most_common(3),
            "ages": s.get("age")}


def probe_one(db, cli, post: dict, pages: int = PAGES, prof: int = PROF_BUDGET) -> dict:
    mid = str(post["mid"])
    rows, max_id = [], None
    for _ in range(max(1, pages)):
        try:
            d = cli.comments_web(mid, max_id=max_id, count=20)
        except Exception as e:                                     # noqa: BLE001
            print("  ! %s 抓评论失败 %s: %s" % (mid, type(e).__name__, e))
            break
        for c in (d.get("data") or []):
            u = c.get("user") or {}
            rows.append({"mid": mid, "cid": str(c.get("id") or ""),
                         "uid": str(u.get("id") or ""),
                         "name": u.get("screen_name") or "",
                         "text": c.get("text") or "",
                         "text_raw": c.get("text") or "",
                         "likes": int(c.get("like_count") or 0),
                         "fans": int(u.get("followers_count") or 0),
                         "at": _ts(c.get("created_at")),
                         "t": _ts(c.get("created_at"))})
        max_id = d.get("max_id")
        if not max_id or not (d.get("data") or []):
            break
        time.sleep(1.5)
    if not rows:
        return {"mid": mid, "n": 0}
    now = _utc(time.time())
    ops = []
    for r in rows:
        if not r["cid"]:
            continue
        key = hashlib.sha1(("%s|%s" % (mid, r["cid"])).encode()).hexdigest()[:16]
        ops.append({
            "filter": {"_id": key},
            "update": {"$set": {
                "mid": mid, "cid": r["cid"], "uid": r["uid"], "name": r["name"],
                **_pair(r["text"]), "likes": r["likes"], "fans": r["fans"],
                "at": _utc(r["at"]) if r["at"] else None,
                "fetched_at": now,
                "topic": (post.get("words") or [""])[0] if isinstance(post.get("words"), list) else "",
            }},
            "upsert": True,
        })
    if ops:
        db[COMMENTS].bulk_write([_b(s) for s in ops], ordered=False)
    dup = _dups(rows)
    prof_s = _profiles(cli, rows, prof)
    summ = {"mid": mid, "at": now, "n": len(rows),
            "n_uids": len({r["uid"] for r in rows if r["uid"]}),
            "fans_unknown": sum(1 for r in rows if not r["fans"]),
            "fans_median": _median([r["fans"] for r in rows if r["fans"]]),
            "zero_like_share": round(sum(1 for r in rows if r["likes"] <= 0) / len(rows), 3),
            "dup_groups": dup, "n_dup": len(dup),
            "words": post.get("words") if isinstance(post.get("words"), list) else [],
            "src": post.get("src") or "hot",
            "post_comments": int(post.get("comments") or 0),
            "post_likes": int(post.get("likes") or 0),
            "profiles": prof_s}
    db[PROBE].update_one({"mid": mid}, {"$set": summ}, upsert=True)
    return summ


def _b(spec):
    from pymongo import UpdateOne
    return UpdateOne(spec["filter"], spec["update"], upsert=spec["upsert"])


def _median(xs: list) -> float:
    xs = sorted(xs)
    if not xs:
        return 0.0
    n = len(xs)
    return float(xs[n // 2]) if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2.0


def round_once(db, cli, n: int = PER_ROUND, pages: int = PAGES,
               prof: int = PROF_BUDGET) -> dict:
    cands = _cands(db, n)
    got, failed = 0, 0
    for p in cands:
        s = probe_one(db, cli, p, pages=pages, prof=prof)
        if s.get("n"):
            got += 1
            print("  %s · %s · 评论 %d 条 · %d 号 · 控评组 %d · 零赞 %s%% · 画像 %d" % (
                s["mid"], " ".join(s["words"])[:18], s["n"], s["n_uids"],
                s["n_dup"], round(100 * s["zero_like_share"]),
                (s.get("profiles") or {}).get("n_prof", 0)))
        else:
            failed += 1
        time.sleep(2.0)
    HB.beat(NAME, items_out=got, extra={"failed": failed, "cands": len(cands)})
    return {"cands": len(cands), "got": got, "failed": failed}


def mark(db, spec: str) -> int:
    """人工判定一条观测：`<mid>=0|1`。0=不是控评，1=是。"""
    if "=" not in spec:
        print("用法：--mark <mid>=0|1")
        return 2
    mid, val = spec.split("=", 1)
    v = 1 if val.strip() in ("1", "true", "yes", "是") else 0
    r = db[PROBE].update_one({"mid": mid.strip()},
                             {"$set": {"label": v, "labeled_at": _utc(time.time())}})
    print("已标记 %s = %d（%s）" % (mid.strip(), v, "命中" if r.matched_count else "库里没有这条观测"))
    return 0


def labels(db) -> int:
    """人工标签 vs 自动判定：只看标过的，给一张 2×2 与一句话结论。"""
    rows = list(db[PROBE].find({"label": {"$exists": True}}))
    if not rows:
        print("还没有人工标签。用 --mark <mid>=0|1 标几条，再回来看。")
        return 0
    tp = sum(1 for r in rows if r.get("label") == 1 and (r.get("n_dup") or 0) > 0)
    fp = sum(1 for r in rows if r.get("label") == 0 and (r.get("n_dup") or 0) > 0)
    fn = sum(1 for r in rows if r.get("label") == 1 and not (r.get("n_dup") or 0))
    tn = sum(1 for r in rows if r.get("label") == 0 and not (r.get("n_dup") or 0))
    print("人工标了 %d 条（控评 %d / 非控评 %d）" % (len(rows), tp + fn, fp + tn))
    print("自动判（n_dup>0）与人工一致：命中 %d · 误报 %d · 漏报 %d · 正确否定 %d"
          % (tp, fp, fn, tn))
    if tp + fp:
        print("精确率 %d/%d = %.0f%%" % (tp, tp + fp, 100 * tp / (tp + fp)))
    if tp + fn:
        print("召回 %d/%d = %.0f%%" % (tp, tp + fn, 100 * tp / (tp + fn)))
    return 0


def _show(db, n: int) -> int:
    """看最近 n 条观测：每条一首行，控评组单独列出。"""
    Cst = dt.timezone(dt.timedelta(hours=8))
    rows = list(db[PROBE].find({}).sort("at", -1).limit(n))
    if not rows:
        print("还没有评论观测（先跑一轮）")
        return 0
    print("%-16s %-16s %-14s %5s %5s %5s %6s %7s %4s %s" % (
        "mid", "抓取时刻", "词条", "评论", "号", "控评", "零赞", "粉丝中位", "画像", "标"))
    for r in rows:
        at = r.get("at")
        t = at.replace(tzinfo=dt.UTC).astimezone(Cst).strftime("%m-%d %H:%M") if at else "?"
        print("%-16s %-16s %-14s %5d %5d %5d %5.0f%% %7.0f %4d %s" % (
            str(r.get("mid"))[:16], t, " ".join(r.get("words") or [])[:12],
            r.get("n", 0), r.get("n_uids", 0), r.get("n_dup", 0),
            100 * float(r.get("zero_like_share") or 0), float(r.get("fans_median") or 0),
            int((r.get("profiles") or {}).get("n_prof") or 0),
            {0: "否", 1: "控评"}.get(r.get("label"), "-")))
        pf = r.get("profiles") or {}
        if pf.get("n_prof"):
            ips = " / ".join("%s %d" % (k, v) for k, v in (pf.get("ip_top") or [])[:3])
            print("    · 画像 %d 人：女 %s · 粉丝中位 %s · 默认头像 %d · 属地 %s" % (
                pf["n_prof"],
                ("%.0f%%" % (100 * pf["female_share"])) if pf.get("female_share") is not None else "?",
                pf.get("fans_median"), pf.get("default_avatar") or 0, ips or "?"))
        for g in (r.get("dup_groups") or [])[:2]:
            print("    · 控评组 %d 号/%d 条/跨度 %s 分/最高赞 %d：「%s…」" % (
                g["n_uids"], g["n"], g["span_min"], g["likes_max"], g["text"][:26]))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="评论区观测（常驻）")
    ap.add_argument("--loop", action="store_true")
    ap.add_argument("--interval", type=int, default=600)
    ap.add_argument("--n", type=int, default=PER_ROUND)
    ap.add_argument("--pages", type=int, default=PAGES,
                    help="每帖抓几页评论（默认 1；前排才是控评的位置，深翻页是别人的对话）")
    ap.add_argument("--prof", type=int, default=PROF_BUDGET,
                    help="每帖核几个评论者主页（性别/属地/注册日），0=不核")
    ap.add_argument("--show", type=int, default=0, help="只看最近 N 条观测，不抓")
    ap.add_argument("--mark", default="", help="人工判定一条观测：<mid>=0|1")
    ap.add_argument("--labels", action="store_true", help="看人工标签与自动判定的一致度")
    a = ap.parse_args(argv)
    db = _db()
    if a.mark:
        return mark(db, a.mark)
    if a.labels:
        return labels(db)
    if a.show:
        return _show(db, a.show)
    while True:
        cli = _client()
        if cli is None:
            print("没有可用登录态，等下一轮")
            HB.beat(NAME, items_out=0, ok=False, err="no-login")
        else:
            r = round_once(db, cli, a.n, pages=a.pages, prof=a.prof)
            print("%s 本轮 候选 %d · 成功 %d · 失败 %d" % (
                dt.datetime.now().strftime("%H:%M:%S"), r["cands"], r["got"], r["failed"]))
        if not a.loop:
            return 0
        time.sleep(a.interval)


if __name__ == "__main__":
    raise SystemExit(main())
