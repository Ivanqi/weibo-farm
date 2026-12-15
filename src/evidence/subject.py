"""证据卡：把一条判定渲染成**别人能复核**的文档。

## 为什么要单独做这一层

现在所有结论都活在 JSON 里：`detail.score=0.6`、`detail.batch.coverage=0.25`。
这种东西没法给别人看 —— 对方要么信你，要么不信，中间没有可检查的空间。
「证据」的判据是：**读者按卡片上的步骤自己点一遍，能得出同样结论**。

所以每张卡必须包含五段，缺一段就不是证据：

1. **结论**：说的是什么，数值多少，用哪个阈值判的
2. **依据**：每条判据的值 / 阈值 / 是否命中（含**未命中**的，那是反证）
3. **原始材料**：具体哪几条微博、哪个账号、多少粉丝、原文摘要、可点开的链接
4. **复核步骤**：读者自己怎么验（一条命令 / 一个 URL）
5. **局限**：这套判据的已知误判方式、样本量、阈值是哪来的

第 3 段是核心。之前用户的原话是「我不知道它原帖说了什么，不能与检测结果做人工校验」——
没有第 3 段的报告，本质上是要读者相信一个黑箱。

## 用法

    from src import evidence as E
    card = E.build(db, day="20261123", topic="彩礼", module="spam")
    print(E.render(card))
"""
from __future__ import annotations
import os
from src import safe as _safe

from src import nums as NU

import time
from datetime import datetime, timedelta, timezone

CST = timezone(timedelta(hours=8))

# 每条判据：给人看的名字 + 单位 + 这一档怎么解释。
# 阈值写在这里而不是引用模块常量，是为了**卡片自己说清楚它用了什么标准** ——
# 阈值一改，旧卡片的解释还是旧的，这是对的：卡片是当时那份证据的快照。
CRIT_LABEL = {
    "formation": ("阵型", "同话题标签 + 同一批号 6 小时内齐发（商单探测器）"),
    "repeater": ("复读号", "同一个号在窗口内反复发高度重合的内容"),
    "cluster": ("共转簇", "≥12 个低粉号共转同一批原帖（养号池）"),
    "odd": ("异常号", "低粉号跨多条原帖出现"),
    "cross": ("跨帖号", "低粉号出现在 ≥3 条不同原帖下"),
    "batch": ("批次", "连号段（同批注册）或跨号同稿"),
    "soft": ("软水军", "个人大号跨号同稿长文（≥60 字，账号外观像真人）"),
}
from src.mongo_store import parse_when

from src.evidence.card import dbref  # 统一 MongoStore / Database
from src import safe
from src import times as T
from src import claims as CL

def _s(v, nd: int = 3) -> str:
    if isinstance(v, float):
        return ("%." + str(nd) + "f") % v
    return str(v)


def _when(ts) -> str:
    """时间戳或微博日期串（`Sat Nov 21 14:35:45 +0800 2026`）都能显示。

    `posts.when` 存的是后者，直接 `float()` 会失败 → 卡片里全是「发布 ?」，
    读者根本没法核对「是不是同一小时发出来的」。
    """
    if isinstance(ts, str) and not ts.strip().replace(".", "").isdigit():
        w = parse_when(ts)
        return w.strftime("%m-%d %H:%M") if w else "?"
    try:
        return datetime.fromtimestamp(float(ts), CST).strftime("%m-%d %H:%M")
    except Exception:                                      # noqa: BLE001
        return "?"


def _load_row(db, day: str, topic: str, module: str):
    """取**最新**的那行判定。

    必须按 `at` 倒序取第一条：一个议题一轮写一行，`find_one` 拿到的是随便一行，
    卡片就会时而显示旧结论、时而显示新结论（实测彩礼那张在修正后又翻出旧行）。
    证据卡的第一要求是「说的是同一条判断」。
    """
    coll = db.client[module if module != "abstract" else "whistle"][day]
    r = list(coll.find({"topic": topic, "module": module}).sort("at", -1).limit(1))
    return r[0] if r else None


SAMPLE_LIMIT = 400          # `_sample_posts` 议题分支的取数上限（卡上要标出来）


def _row_counts(db, day: str, topic: str, module: str, back: int = 3):
    """今日判定行数 + 最近一个有该议题的检测日的行数。

    2026-12-10（用户 D 项）：卡上原来只说「今天有判定」，读者分不清
    「今天只有 5 行判定（帖子少）」和「今天链路断了（0 行）」。
    两个数并列印出来，「行数变少」本身就是信息。
    """
    coll_name = module if module != "abstract" else "whistle"
    try:
        today = db.client[coll_name][day].count_documents(
            {"topic": topic, "module": module})
    except Exception as e:                              # noqa: BLE001
        _safe.skip(__file__, e)
        today = 0
    prev_day, prev_n = None, None
    try:
        d0 = datetime.strptime(day, "%Y%m%d")
        for i in range(1, back + 1):
            nd = (d0 - timedelta(days=i)).strftime("%Y%m%d")
            n = db.client[coll_name][nd].count_documents(
                {"topic": topic, "module": module})
            if n:
                prev_day, prev_n = nd, n
                break
    except Exception as e:                              # noqa: BLE001
        _safe.skip(__file__, e)
    return today, prev_day, prev_n



def _cap_note(n: int) -> str:
    """重取样本数是否被上限截断。

    2026-12-06：卡上印「重取 49 帖」，而该议题库里有 1300+ 帖 —— 那个 49 是
    「判定行记住的 mid 只有这么多」，不是「话题只有这么多」。数字不带口径就是错的。
    """
    return "（上限 %d，已截断）" % SAMPLE_LIMIT if n >= SAMPLE_LIMIT else ""


def _posts_by_mids(db, mids: list[str], limit: int = 400) -> list[dict]:
    """按 mid 精确取回「判定当时用过的那批帖」。

    与 `_sample_posts` 的区别：那个是**按话题重新查**（会受抓取时点、时效闸门影响），
    这个是**同一批 mid**，所以卡面与判定看到的是同一份样本（2026-12-07 修）。
    """
    mids = [str(m) for m in mids if m][:limit]
    if not mids:
        return []
    real = dbref(db)
    rows = list(real["posts"].find({"mid": {"$in": mids}},
                                   {"_id": 0, "mid": 1, "uid": 1, "name": 1, "text": 1,
                                    "followers": 1, "likes": 1, "reposts": 1, "comments": 1,
                                    "when": 1, "when_ts": 1, "fetched_at": 1, "seed": 1,
                                    "topic": 1, "pic_num": 1}))
    rows.sort(key=lambda r: float(r.get("when_ts") or 0))
    return rows


def _sample_posts(db, mids: list[str], uids: list[str], topic: str = "",
                  days: float = 7.0, min_n: int = 20, limit: int = 400) -> list[dict]:
    """按 **mid/uid 优先、议题兜底** 取样本（唯一入口，R4）。

    2026-12-06 之前这里是两个函数（`_posts_of` 按 mid/uid、`_topic_posts` 按议题），
    同一个集合、同一堆字段各查一遍，加字段要改两处。合并后：
      ① 先取命中判定行的帖（顺序：命中的 mid 在最前，其次按粉丝降序）；
      ② 不足 `min_n` 时补「该议题近 window 全量」（带相关性闸门）；
      ③ 两段都不足就如实返回短的 —— **不编**。
    """
    """取「背景样帖」时必须限定 `topic` 与时间窗。

    2026-11-28 事故：这里原来是
        q = {"$or": [{"mid": {"$in": mids}}, {"uid": {"$in": uids}}]}
    —— 按 uid 到**整个库**里捞，于是「留学生」卡的背景样帖里出现了泽连斯基空袭
    （库里 topic=事件·失联）和全女公司（topic=全女）。12 条里只有 1 条正文含「留学」。
    读者当然读不懂：那是这些大V在别的话题下发的帖，跟本案没有任何关系。
    """
    if not mids and not uids:
        return []
    cond = [{"mid": {"$in": mids}}]
    if uids:
        cond.append({"uid": {"$in": uids}})
    q: dict = {"$or": cond}
    if topic:
        q["topic"] = topic
    if days:
        q["fetched_at"] = {"$gte": time.time() - float(days) * 86400}
    rows = list(db.posts.find(q, {"_id": 0, "mid": 1, "uid": 1, "name": 1, "text": 1,
                                  "followers": 1, "likes": 1, "reposts": 1,
                                  "fetched_at": 1, "when": 1, "topic": 1}).limit(200))
    want = set(mids)
    rows.sort(key=lambda r: (0 if r.get("mid") in want else 1,
                             -NU.to_int(r.get("followers"))))
    if len(rows) < min_n and topic:
        _seen = {r.get("mid") for r in rows}
        rows = rows + [r for r in _topic_rows(db, topic, days=days, limit=limit)
                       if r.get("mid") not in _seen]
    return rows


def _topic_rows(db, topic: str, days: float = 7.0, limit: int = 400) -> list[dict]:
    """按**议题名**取近窗全量帖。

    2026-12-06 事故：`兔子如履薄冰` 卡写着「近窗内只 0 帖」，而库里该议题有 21 条
    （含 10-16、11-16 的近期帖）。原因是卡面样本一直取「判定行记住的那几个 mid」——
    那行判定自己就是空着判出来的，于是卡上没有任何样本，读者读到的是「这件事不存在」。
    样本必须由议题名决定，mid 只用来定位锚点。
    """
    if not topic:
        return []
    q = {"topic": topic}
    # 相关性闸门（`src/relevance.py` 写入）：同名不同事的帖不能当样本。
    # 没有这个字段的老数据仍算相关（`$ne False`），与 `posts_of()` 同一口径。
    q["topic_rel"] = {"$ne": False}
    if days:
        q["fetched_at"] = {"$gte": time.time() - float(days) * 86400}
    return list(db.posts.find(q, {"_id": 0, "mid": 1, "uid": 1, "name": 1, "text": 1,
                                  "followers": 1, "likes": 1, "reposts": 1,
                                  "fetched_at": 1, "when": 1, "topic": 1}).limit(limit))


def _one_post(db, mid: str) -> dict:
    """按 mid 取一条帖（posts 优先，热搜帖兜底）。锚点要靠它把「转的是什么」写出来。"""
    if not mid:
        return {}
    try:
        # 注意：db 可能是 MongoStore（不可下标），必须走 dbref 统一成 Database
        real = dbref(db)
        for coll in ("posts", "hot_posts"):
            d = real[coll].find_one({"mid": str(mid)})
            if d:
                return d
    except Exception as e:          # 观测设施不许把出卡搞挂
        import sys as _s2
        print("  ! 读锚点原帖失败 %s: %s" % (type(e).__name__, e), file=_s2.stderr)
    return {}


def _batch_posts(db, uids: list[str], limit: int = 12) -> list[dict]:
    """连号段/同稿组那些号**实际发出来的帖**，带发布时间。

    为什么单独取：卡片原来的「样本微博」是按粉丝排序的热帖，和证据无关 ——
    读者点开看到的是「这个大V 一周发了 7 条不同的话」，而我们要证明的是
    「这 3 个号 4 分钟内发了同一份稿」。证据和样本必须是同一批帖。
    """
    uids = [str(u) for u in uids if str(u or "").isdigit()][:20]
    if not uids:
        return []
    real = dbref(db)
    rows = list(real["posts"].find({"uid": {"$in": uids}},
                              {"_id": 0, "mid": 1, "uid": 1, "name": 1, "text": 1,
                               "followers": 1, "likes": 1, "when": 1, "fetched_at": 1,
                               "seed": 1})
                .sort("fetched_at", -1).limit(limit))
    # 2026-12-07：同一个号可能同时出现在「连号段」和多个「同稿组」里，
    # 拼进 uids 后就不再唯一 —— 表里于是同一行印 3 次（绝区零/阴阳师那两张）。
    # 按 mid 去重（不是按 uid：一个号可能真的发了多条，那是证据不是重复）。
    _seen: set[str] = set()
    rows = [r for r in rows if not (str(r.get("mid")) in _seen or _seen.add(str(r.get("mid"))))]

    # posts 里这批号的 followers 常是 None/0（采集卡片没带出来），
    # 但核验缓存里有真实值 —— 卡片上写「粉 None」等于让读者没法核对。
    try:
        from src import vetting as V
        cache = V.load_cache()
        for r in rows:
            if not r.get("followers"):
                v = cache.get(str(r.get("uid")) or "")
                if v and isinstance(v.get("fans"), (int, float)):
                    r["followers"] = v["fans"]
    except Exception as e:
        safe.skip(__file__, e)
        pass
    rows.sort(key=lambda r: str(r.get("when") or ""))
    return rows


def _campaign_of(db, topic: str, mids: list[str], anchor_text: str = "",
                 seed_mid: str = "") -> dict:
    """这条判定所属的战役（靶子 + 叙事 + 时间窗）。

    为什么卡片里要带战役：同一批证据在「单窗口」和「跨 8 天的一场战役」里
    含义完全不同 —— 前者可能是偶发，后者说明有人持续在推同一版说法。
    读者看到的必须是后者，否则证据是断章取义的。

    取「与证据 mid 重合最多」的那场；没有 mid 或算不出来时退回该议题最大的一场。
    任何异常都吞掉（战役聚类是给证据加背景，不该让整张卡出不来）。
    """
    try:
        from src import campaign as CP
        from src.target_infer import targets_for
        since = time.time() - 7 * 86400
        rows = list(db.posts.find({"topic": topic, "fetched_at": {"$gte": since},
                                   "topic_rel": {"$ne": False}},
                                  {"_id": 0, "mid": 1, "uid": 1, "name": 1, "text": 1,
                                   "topic": 1, "followers": 1, "followers_src": 1,
                                   "fetched_at": 1, "seed": 1,
                                   "when": 1, "when_ts": 1}))
        camps = CP.build(rows, terms=targets_for(topic), min_posts=CP.MIN_POSTS)
        # ── 锚点叙事口径（2026-11-29 修）：战役必须挂在「锚点那条说法」上。
        # 旧口径把话题桶里的每个文本簇都叫一场战役，于是「13 场」其实是 13 件
        # 不同的事（美国华人公园 / 巴黎留学 / 董明珠 / 神舟…），而「相邻两场
        # 账号重合」对不相干的两件事恒为 0 —— 那数字不是发现，是必然。
        _anc = {"anchor_days": 0, "anchor_rounds": [], "anchor_overlap": None,
                "anchor_posts": 0, "anchor_uids": 0, "anchor_skel": ""}
        try:
            from src import generator as G
            # ① 首选：锚点是「原帖」时，重复 = 同一原帖在不同日子被不同批次转发。
            #    这比文本骨架可靠：转发体的正文往往只有「转发微博」四个字，
            #    真正重复的东西是那条原帖本身。
            _same = []
            if seed_mid:
                _same = [pp for pp in rows if str(pp.get("seed") or "") == seed_mid]
                if not any(str(pp.get("mid") or "") == seed_mid for pp in _same):
                    _seed_row = _one_post(db, seed_mid)
                    if _seed_row:
                        _same = _same + [dict(_seed_row, seed=seed_mid)]
            _sk0 = G.skeleton(anchor_text or "")
            if not _same and _sk0:
                _g0 = G.grams(_sk0)
                for _p in rows:
                    _sk = G.skeleton(_p.get("text") or "")
                    if not _sk:
                        continue
                    if G.jac(G.grams(_sk), _g0) >= 0.55:
                        _same.append(_p)
            if _same:
                    _byday: dict[str, list[dict]] = {}
                    for _p in _same:
                        # 用**发布时间**分轮次：抓取日会把几天前发的帖都算成今天。
                        _t = float(_p.get("when_ts") or _p.get("fetched_at") or 0)
                        _d = time.strftime("%m-%d", time.localtime(_t))
                        _byday.setdefault(_d, []).append(_p)
                    _days = sorted(_byday)
                    _rounds, _prev = [], set()
                    for _d in _days:
                        _u = {str(x.get("uid") or "") for x in _byday[_d] if x.get("uid")}
                        _ov = None if not _prev else len(_u & _prev) / max(1, len(_u | _prev))
                        _txts = [(x.get("text") or "") for x in _byday[_d]]
                        _rounds.append({"day": _d, "n_posts": len(_byday[_d]),
                                        "n_uids": len(_u), "overlap_prev": _ov,
                                        "sample": (max(_txts, key=len) if _txts else "")})
                        _prev = _u
                    _anc.update({
                        "anchor_days": len(_days), "anchor_rounds": _rounds,
                        "anchor_posts": len(_same),
                        "anchor_uids": len({str(x.get("uid") or "") for x in _same if x.get("uid")}),
                        "anchor_skel": _sk0,
                        "anchor_overlap": (_rounds[-1].get("overlap_prev") if len(_rounds) >= 2 else None),
                    })
        except Exception as _e:                            # noqa: BLE001
            print("  ! 锚点叙事统计失败 %s: %s" % (type(_e).__name__, _e))
            _safe.skip('subject.py:309', _e)

        if not camps:
            # 没有战役时也要说清「为什么没有」：是候选太少，还是这议题根本没聚出团。
            kept = [p for p in rows if len(CP._body(p.get("text") or "")) >= CP.MIN_CHARS]
            mx = max((len(g) for g in CP._cluster(kept)), default=0)
            return {"n_camps": 0, "max_group": mx, "list": [],
                    "n_kept": len(kept), "n_rows": len(rows), **_anc}
        want = set(mids)

        def overlap(c) -> int:
            return sum(1 for p in c.posts if p.get("mid") in want)

        camps.sort(key=lambda c: (overlap(c), c.n_posts), reverse=True)
        c = camps[0]
        kid = ""
        first_seen = last_seen = ""
        seen_uids = 0
        try:
            # 台账里对一下：这场是第几次出现、累计见过多少号
            sh = CP.key_shingles(c)
            best, best_v = None, 0.0
            for st in db.client[CP.LEDGER[0]][CP.LEDGER[1]].find({}):
                if c.target and st.get("target") and c.target != st["target"]:
                    continue
                v = CP._contain(sh, frozenset(st.get("shingles") or []))
                if v > best_v:
                    best, best_v = st, v
            if best and best_v >= CP.KEY_CONTAIN:
                kid = best.get("kid") or ""
                first_seen = best.get("first_seen") or ""
                last_seen = best.get("last_seen") or ""
                seen_uids = len(best.get("uids") or [])
        except Exception as e:
            safe.skip(__file__, e)
            pass
        # 每一场都留下来：读者要核对「这 12 场是不是同一门生意」，就必须能逐场看。
        # 排序按时间（days 升序），并算「与上一场的账号重合」—— 换号速度就是从这里读的。
        _lst = []
        for _c in sorted(camps, key=lambda x: (x.days[0] if x.days else "", -x.n_posts)):
            _uids = {str(pp.get("uid") or "") for pp in _c.posts if pp.get("uid")}
            _lst.append({
                "target": _c.target, "sample": _c.sample[:40],
                "n_posts": _c.n_posts, "n_uids": _c.n_uids,
                "first_day": _c.days[0] if _c.days else "",
                "last_day": _c.days[-1] if _c.days else "",
                "n_days": len(_c.days), "span_days": _c.span_days,
                "verbatim_share": round(_c.verbatim_share, 3),
                "low_fan_share": round(_c.low_fan_share, 3),
                "_uids": _uids,
            })
        for _i, _it in enumerate(_lst):
            if _i == 0:
                _it["overlap_prev"] = None
            else:
                _a, _b2 = _lst[_i - 1]["_uids"], _it["_uids"]
                _u = len(_a | _b2) or 1
                _it["overlap_prev"] = round(len(_a & _b2) / _u, 3)
        for _it in _lst:
            _it.pop("_uids", None)

        return {
            "target": c.target, "sample": c.sample, "n_posts": c.n_posts,
            "n_uids": c.n_uids, "days": len(c.days), "span_days": c.span_days,
            "uid_jaccard": c.uid_jaccard, "low_fan_share": c.low_fan_share,
            "bot_share": c.bot_share, "media_share": c.media_share,
            "verbatim_share": c.verbatim_share, "n_camps": len(camps),
            "kid": kid, "first_seen": first_seen, "last_seen": last_seen,
            "seen_uids": seen_uids, "overlap": overlap(c),
            "list": _lst,
            # 锚点叙事口径（2026-11-29）：anchor_days/anchor_rounds/anchor_overlap
            **_anc,
        }
    except Exception:                                      # noqa: BLE001
        return {}


def build(db, day: str, topic: str, module: str = "spam") -> dict:
    """组装证据卡。找不到判定行时返回 `{"ok": False}`，不抛异常。"""
    row = _load_row(db, day, topic, module)
    if not row:
        return {"ok": False, "why": f"{module}.{day} 里没有 {topic} 的判定行"}
    d = row.get("detail") or {}
    if isinstance(d, str):
        import json
        try:
            d = json.loads(d)
        except ValueError:
            d = {}

    signals = d.get("signals") or []
    batch = d.get("batch") or {}
    soft = d.get("soft") or {}
    coord = d.get("coordination") or {}
    bots = d.get("bots") or {}

    # --- 原始材料：从 detail 里把"点得到"的东西捞出来
    dup = []
    for g in (batch.get("dup_groups") or [])[:3]:
        dup.append({"names": g.get("names") or [],
                    "uids": g.get("uids") or [],
                    "share": g.get("share"),
                    "n": g.get("n")})
    # 软水军同稿组（个人大号跨号同稿长文）也走同一套「锚点=那段文本+那批号」
    for g in (soft.get("groups") or [])[:3]:
        dup.append({"names": g.get("soft_names") or g.get("names") or [],
                    "uids": g.get("uids") or [],
                    "share": None,
                    "n": g.get("n_uids")})
    # `segments` 在 cohort 里可能是 uid 列表的列表（旧版本）或 dict（新版本），
    # 两种都见过 —— 卡片不该因为内部结构换了就整个崩掉。
    segs = []
    for _s0 in (batch.get("segments") or [])[:3]:
        if isinstance(_s0, (list, tuple)):
            segs.append({"uids": list(_s0)})
        elif isinstance(_s0, dict):
            segs.append(_s0)
    cross = (coord.get("cross") or [])[:5]
    clusters = (coord.get("clusters") or [])[:2]
    bot_hits = (bots.get("uids") or [])[:8]

    mids = [b for b in (batch.get("batch_uids") or [])]
    uids = []
    for g in dup:
        uids.extend(g["uids"])
    for seg in segs:
        uids.extend(seg.get("uids") or [])
    uids.extend(c.get("uid") for c in cross if c.get("uid"))
    uids.extend(bot_hits)
    for c in clusters:
        uids.extend((c.get("uids") or [])[:10])
    uids = [u for u in dict.fromkeys(uids) if u]

    # 判定时的样本量（判定行自己记的），与「卡面重取」的样本量并列印在卡上：
    # 两者不一致时读者能看见，而不是读到「结论说 0 帖、下面列 21 条」（2026-12-06）。
    _judged_n = int(((row.get("detail") or {}).get("n_posts") or 0))
    # 今日/前日判定行数只查一次（build 里两处要用），别每处都 count 一遍。
    _rc_today, _rc_pday, _rc_pn = _row_counts(db, day, topic, module)
    # 2026-12-07：判定行存了 `sample_mids` 就用它（同一份样本），
    # 老行没有这个键 → 回落到按话题重取，并在卡上注明「本卡样本是重取的」。
    _det0 = (row.get("detail") or {})
    _jm = [m for m in (_det0.get("sample_mids") or []) if m]
    sample_src = "judged"
    if ("sample_mids" in _det0) and not _jm:
        # 键存在但为空：判定行被清理/回填丢 mid（与「老行没有这个键」不同）。
        sample_src = "empty"
        posts = _sample_posts(db, mids, uids, topic=topic, days=7.0)
    elif _jm:
        posts = _posts_by_mids(db, _jm) or _sample_posts(db, mids, uids, topic=topic, days=7.0)
        if not posts:
            sample_src = "requery"
    else:
        posts = _sample_posts(db, mids, uids, topic=topic, days=7.0)
        sample_src = "requery"
    b = ((row.get("detail") or {}).get("batch") or {})
    b_uids = list(b.get("batch_uids") or [])
    for g in (b.get("dup_groups") or []):
        b_uids += list(g.get("uids") or [])
    for g in (soft.get("groups") or []):
        b_uids += list(g.get("uids") or [])
    batch_posts = _batch_posts(db, b_uids)
    camp = {}          # 锚点算出来之后再算战役（战役只认锚点那条说法）

    # --- 锚点：这条判定指的是**哪一件事**（2026-11-27 留学生卡事故后加的）
    # 事故：战役写「董明珠谈留学生招聘」、同骨架簇写「南京韩国英烈」、
    # 批次证据点开是「#中剧正在全球吸粉#」——三处证据不是一回事，却印在同一张卡上。
    # 根因是判定对象只有「话题 × 7 天」这一层聚合，没有主键。
    # 现在批次命中时会记下「这批号共同转发的 seed」，卡片所有证据段都必须落在它下面。
    anc_raw = d.get("anchor") or {}
    a_kind = str(anc_raw.get("kind") or "")
    seed_mid = str(anc_raw.get("seed") or "") if a_kind in ("", "seed") else ""
    seed = _one_post(db, seed_mid) if seed_mid else {}
    anchor: dict = {}
    if seed_mid:
        anchor = {
            "kind": "seed",
            "seed": seed_mid,
            "n_uids": int(anc_raw.get("n_uids") or 0),
            "uids": list(anc_raw.get("uids") or []),
            "text": (seed.get("text") or "").strip(),
            "name": seed.get("name") or "",
            "when": seed.get("when") or "",
            "when_ts": _pub_ts(seed) if seed else 0.0,
            "url": "https://m.weibo.cn/detail/%s" % seed_mid,
            "known": bool(seed),
        }
    # 文本锚点：没有共同原帖，但有一个号在反复发同一段（推广号）。
    # 这时锚点是那段文本，证据帖取「发过这段的号」在本窗口里的帖。
    # 同稿组锚点：一批号发同一段话（常见于通稿搬运与荐股话术）。
    # 这类案子**没有原始帖**，所以「锚点」是一段文本 + 那批号；证据帖取「发过这段的那批号」。
    if not seed_mid and a_kind == "dup" and anc_raw.get("text"):
        _txt = str(anc_raw.get("text") or "").strip()
        _sh = CL.shingles(CL.norm(_txt))
        # 2026-12-15：锚点 text 只是同稿组正文的前 50 字，4-gram 的全篇 Jaccard
        # 会被长文稀释（50 字片段对 381 字正文 ≈0.11），旧条件 `uid in _uids or _sim(p)`
        # 实际把「这两个号在本窗口发的所有帖」都算成同稿证据（实测把 11 月旧帖也印进表，
        # 跨度显示 646 小时）。改判**锚点片段被正文包含**（4-gram 覆盖率 ≥0.40），
        # 且只留真正同稿的帖。
        def _sim(p):                       # 锚点片段是否落在帖文里（不是全篇 Jaccard）
            a = CL.shingles(CL.norm(str(p.get("text") or "")))
            return bool(a and _sh) and len(a & _sh) / max(1, len(_sh)) >= 0.40
        _hit = [p for p in batch_posts if _sim(p)]
        anchor = {
            "kind": "dup", "seed": "", "text": _txt,
            "uids": [str(u) for u in (anc_raw.get("uids") or [])],
            "names": list(anc_raw.get("names") or []),
            "n_uids": int(anc_raw.get("n_uids") or 0),
            "n_posts": int(anc_raw.get("n_posts") or 0),
            "name": (list(anc_raw.get("names") or [""]) or [""])[0],
            "url": "", "known": bool(_hit),
        }
        anchor_posts = _hit

    if not seed_mid and a_kind == "text" and anc_raw.get("text"):
        _uids = {str(anc_raw.get("uid") or "")}
        _hit = [p for p in batch_posts if str(p.get("uid") or "") in _uids]
        anchor = {
            "kind": "text",
            "seed": "",
            "text": str(anc_raw.get("text") or "").strip(),
            "name": str(anc_raw.get("name") or ""),
            "uid": str(anc_raw.get("uid") or ""),
            "n_posts": int(anc_raw.get("n_posts") or 0),
            "overlap": float(anc_raw.get("overlap") or 0.0),
            "uids": [str(anc_raw.get("uid") or "")],
            "n_uids": 1,
            "url": ("https://weibo.com/u/%s" % anc_raw.get("uid")) if anc_raw.get("uid") else "",
            "known": bool(_hit),
        }
        anchor_posts = _hit
    if not a_kind or a_kind == "seed":
        anchor_posts = [p for p in batch_posts
                        if anchor and str(p.get("seed") or "") == seed_mid]
    # 战役层要用「锚点正文」当叙事键：只有同一条说法重复出现，才谈得上换号速度。
    camp = _campaign_of(db, topic, [p.get("mid") for p in posts if p.get("mid")] + mids,
                        anchor_text=(anchor.get("text") or ""),
                        seed_mid=str(anchor.get("seed") or ""))
    # 锚点跟本议题是不是一回事？
    # 2026-11-27 的教训：留学生那个词条下，12 个连号号转的是环球时报「中剧出海」的帖，
    # 与留学生毫无关系。判据抓到的「阵型」是真的，但它发生**在另一件事上**。
    # 不做这个判断，读者就会以为「留学生在被有组织地推」。
    _offtopic = False
    if anchor:
        _hay = (str(anchor.get("text") or "") + " " + str(anchor.get("name") or ""))
        _offtopic = bool(_hay.strip()) and (topic not in _hay)
    # 锚点内一簇都没有时，同骨架簇退回整话题（但渲染时会被标成「话题背景」）
    anchor_clusters = _clusters_of(anchor_posts + ([seed] if seed else []))

    # 议题级判定（whistle/rumor/abstract…）的 detail 里没有 n_posts，用的是 n/n_ok。
    # 不兜这一下，卡片会写出「窗口 None 帖 / None 个账号」——读者第一眼就不信了（实测 11-24）。
    n_posts = d.get("n_posts") or d.get("n")
    # 议题级 detail 里可判帖数是 n_ok（n 是窗口总帖），没有 n_uids 这一项
    n_uids = d.get("n_uids") or d.get("n_ok")
    discourse = {k: d.get(k) for k in
                 ("target_share", "neg_ratio", "presup_share", "abstract_ratio",
                  "abstract_upgrade", "shot_share", "shot_n", "shot_pic_n", "n_ok",
                  "n_claims", "n_material", "n_hedge")
                 if k in d}
    _cls = [c0 for c0 in (d.get("clusters") or [])[:3] if isinstance(c0, dict)]
    discourse["clusters"] = _cls
    # 政策库核对（L0/L1）：卡上回答「官方到底有没有文件、什么时候发的」。
    # 只在库里有命中时才挂，没命中就不出现这段（R2：空结果不是结论）。
    _pol = {}
    # 静默降级是这仓库最贵的 bug 类型：`db["comments"]` 不可下标被 except 吞掉，
    # 结果「情绪段」一直在算发帖正文而卡上毫无线索（2026-12-08）。
    # 现在收集起来写到卡上——读卡的人要知道哪一段的数据没取到。
    _warns: list[str] = []
    try:
        from src import policy_ctx as _PC
        from src.mongo_store import as_db as _asdb0
        _pol = _PC.context(_asdb0(db), topic)
    except Exception as _e:                                  # noqa: BLE001
        _warns.append("政策库核对（%s）" % (type(_e).__name__,))
        _safe.skip('subject.py:566', _e)
    # 反应样本（评论）：只挂样本，不挂结论 —— 段本身在 pipeline 里统一注入。
    _rc, _rc_src = [], "评论"
    try:
        _mids = [m for m in (d.get("sample_mids") or [])][:200]
        if _mids:
            from src.mongo_store import as_db as _asdb1
            _c1 = _asdb1(db)["comments"]
            _rc = list(_c1.find({"mid": {"$in": _mids}},
                                           {"text": 1, "likes": 1, "mid": 1})
                       .sort("likes", -1).limit(400))
            if len(_rc) < 3:                      # 评论太少就退回转发自带文字
                _qr = list(_asdb1(db)["posts"].find({"seed": {"$in": _mids}},
                                            {"text": 1, "likes": 1, "mid": 1})
                           .sort("likes", -1).limit(400))
                if len(_qr) > len(_rc):
                    _rc, _rc_src = _qr, "转发自带文字"
    except Exception as _e2:                      # noqa: BLE001
        _warns.append("反应样本/情绪结构（%s）" % (type(_e2).__name__,))
        _safe.skip('subject.py:584', _e2)
    # 情绪段：在这里一次算完（模型推理），同时落 `monitor.mood_hist` 供以后算「本议题常态」。
    # 2026-12-08：基线是让读数从「有」变「有用」的那一步 —— 「负面 66%」不跟过去比没有意义。
    _mood: dict = {}
    _mrow: list = []
    try:
        from src.evidence import reactions as _RC1
        from src.mongo_store import as_db as _asdb2
        _mrow = _RC1.own_rows(_rc) or _rc
        if _mrow:
            _mood = _RC1.mood(_mrow)
            _db2 = _asdb2(db)
            _mood["baseline"] = _RC1.baseline(_db2, topic)
            _RC1.remember(_db2, topic, _mood, day or "")
    except Exception as _e3:                      # noqa: BLE001
        _warns.append("情绪结构（%s）" % (type(_e3).__name__,))
        _safe.skip('subject.py:599', _e3)
        _mood = {}
    return {
        "ok": True,
        "warns": _warns,
        "policy": _pol,
        "reactions": _rc,
        # 情绪段的对象 = 评论（评论 <3 条时退回转发自带文字），与「反应样本」同源。
        # 用户 2026-12-08 的原话就是「对评论信息、有内容的转发做情感分析」——
        # 之前那段算的是发帖正文，对象错了。
        # 2026-12-08 追加：先过 own_rows（丢「6」「支持」「转发微博」这类空壳），
        # 否则短评论会把「有观点」的比例稀释掉。反应样本段仍用未过滤的 _rc。
        "mood_rows": (_mrow or _rc),
        "mood": _mood,
        "reactions_src": _rc_src,
        "campaign": camp,
        "batch": b,
        "batch_posts": batch_posts,
        "anchor": anchor,
        "anchor_offtopic": _offtopic,
        # 判据明细整份留着：台账/案卷都要用它渲染「依据表」。
        # 之前只挑了 discourse 里那十来个数，`batch/coordination/repeaters` 全丢了，
        # 于是新写的依据表渲染成一行都没有（2026-11-28）。
        "detail": d,
        "anchor_posts": anchor_posts,
        "anchor_clusters": anchor_clusters,
        "day": day, "topic": topic, "module": module,
        # 判定文案必须跟总闸走：`judge()` 给的是形态（「疑似批次投放」），
        # 而「算不算报警」由 `signals.gate()` 定。两个来源同时印在一张卡上，
        # 就会出现「结论：疑似批次投放 / 是否报警：否」——读者只会认为卡片自相矛盾
        # （2026-12-01 恋与深空卡实例）。未过闸时把「投放/协同/矩阵」降级成形态描述。
        "verdict": row.get("verdict") or "",
        "score": row.get("score"),
        "at": row.get("at"),
        "hit": bool(row.get("hit")),
        "alarm": bool(d.get("alarm")),
        "n_posts": n_posts,
        "n_uids": n_uids,
        "discourse": discourse,
        "signals": signals,
        "batch": {k: batch.get(k) for k in
                  ("hit", "hit_by", "coverage", "dup_share", "dup_accounts",
                   "n_hit_buckets", "bucket_at", "batch_uids", "span_h",
                   "span_unknown", "long_span") if k in batch},
        "bots": {k: bots.get(k) for k in ("n", "n_uids", "roster", "share", "hit")
                 if k in bots},
        "dup_groups": dup, "segments": segs, "cross": cross, "clusters": clusters,
        "posts": posts,
        # 判定时的样本量（判定行自己记的）。与卡面 `len(posts)` 不同时，
        # 「样本口径」那一行会把两个数都印出来（2026-12-06）。
        "judged_n": _judged_n,
        # 今日/前日判定行数（2026-12-10 用户 D 项）：行数变少本身就是信息，
        # 读者不该把「今天只判了 5 行」误读成「链路断了」。
        "judged_rows": _rc_today,
        "judged_prev": {"day": _rc_pday, "n": _rc_pn},
        # 样本来源：judged=用的就是判定那批 mid（同一份快照）；requery=按话题重取的（老行）。
        "sample_src": sample_src,
        "sample_mids_n": len(_jm),
        "gen_clusters": _gen_clusters(db, topic, posts),
        "profiles": _profiles_from_cache(uids),
        # 「本卡证据涉及的号」= 批次证据表里出现过的号（批次 + 锚点），
        # 和上面那个 uids（跨帖/同段文本/名单内，是关联号池）不是一回事。
        # 2026-11-28 彩礼卡：证据表 3 行、画像核了 27 个号池 → 读者对不上。
        "ev_uids": list(dict.fromkeys(
            [str(x) for x in (list(batch.get("batch_uids") or [])
                              + list((anchor or {}).get("uids") or [])) if x])),
        "link_uids": uids,
        "kinds": _kind_share(uids),
        # 原帖评论者（2026-12-09 用户问「评论者画像怎么没有了」）：
        # 从 monitor.comments 取锚点原帖的评论者 uid，画像仍只读缓存、零请求。
        # 注意锚点字段是 `seed`（原帖 mid）不是 `mid` —— 只有 seed 类锚点才有原帖，
        # dup/text 类锚点是「一段话」，没有评论区可看。
        "commenters": _commenters_of(
            db, (anchor or {}).get("mid") or (anchor or {}).get("seed") or ""),
    }


def _clusters_of(posts: list, top: int = 3, min_uids: int = 3) -> list:
    """对给定的一小撮帖做骨架聚类（锚点内用）。纯本地、不请求。"""
    if not posts:
        return []
    try:
        from src import generator as G
        from src.abstract import own_text
        rows = []
        for p in posts:
            t = own_text(p.get("text") or "")
            if len(t) < 8:
                continue
            rows.append({"text": t, "uid": str(p.get("uid") or ""),
                         "mid": p.get("mid"), "t": _pub_ts(p),
                         "name": p.get("name") or ""})
        if len(rows) < 2:
            return []
        cs = G.cluster(rows, min_uids=min_uids, key_text="text", key_time="t")
        return cs[:top]
    except Exception as e:
        import sys as _s2
        print("  ! 锚点内聚类失败 %s: %s" % (type(e).__name__, e), file=_s2.stderr)
        _safe.skip("subject.py:anchor_clusters", e)
        return []


def _gen_clusters(db, topic: str, posts: list, top: int = 3) -> list:
    """本题材的「同骨架簇」——生成器指纹，用于 §3 的原文证据。

    只在 spam 模块上调（议题级卡才有「批次/投放」的语义），其他模块返回空。
    纯本地计算，不发请求；最坏情况（1,600 帖）耗时约 1~2 秒。
    """
    try:
        from src import generator as G
        from src.evidence.demog import load_cache
        # 必须剥掉 `//@` 引用链：不然最大的簇永远是「一条爆帖被转 20 遍」，
        # 那不是生成器，那是同一条原文（`text` 字段把引用链一起存了）。
        from src.abstract import own_text
        # 卡片的 `posts` 只是「本格证据」那 100~200 条，模板簇要在**整个议题**上找，
        # 否则永远 0 簇（实测：157 条时 0 簇，1,600 条时 3 簇）。
        try:
            from src.mongo_store import as_db
            more = list(as_db(db)["posts"].find({"topic": topic}).limit(1600))
        except Exception as e:                     # noqa: BLE001
            # 不再静默：这里吞掉异常的直接后果是「卡里少一段」，
            # 而现场看到的是「你说加了、我没看到」（2026-11-26 又踩一次）。
            import sys as _sys
            print("  ! 同骨架簇：读 posts 失败 %s: %s" % (type(e).__name__, e), file=_sys.stderr)
            more = []
        seen, pool = set(), []
        for p in list(posts) + more:
            mid = p.get("mid")
            if mid in seen:
                continue
            seen.add(mid)
            pool.append(p)
        cl = G.cluster([{"uid": p.get("uid"), "name": p.get("name") or "",
                         "text": own_text(p.get("text") or ""), "mid": p.get("mid"),
                         "t_pub": _pub_ts(p), "likes": p.get("likes")}
                        for p in pool], min_uids=G.MIN_UIDS)
        cache = load_cache()
        for x in cl:
            x["triage"] = G.triage(x, cache)
        return cl[:top]
    except Exception:                              # noqa: BLE001
        return []


def _pub_ts(p: dict) -> float:
    """发布时间（不是抓取时间）。

    2026-12-01 修：原来 `mktime(...) - 8*3600` 硬扣八小时（mktime 已把字段当本地时间，
    在 +08 机器上是双重扣减），且解析失败时**回落到 `at`（抓取时间）** —— 这正是
    「4 天前的热搜今天还在出卡」的同源错误。现在委托 `times.pub_ts()`，取不到就 0.0。
    """
    return T.pub_ts(p)



def _domain_rows(w, ppl: dict, uids=None, label: str = "批次号", box: dict | None = None) -> None:
    """画像表后面补「这批号平时发什么（领域）」。

    只读缓存、零请求（`src/evidence/domains.py`）。点赞列表接口不公开
    （`m.weibo.cn/api/attitudes/attitudesList` 对他人返回 ok=0），
    所以这里能给的只有「他发什么」，给不了「他赞什么」（2026-11-28 用户提问）。
    """
    # `people.lines()` 走的是全量核验，它已经在 ppl["domains"] 里印过领域表了；
    # 这里只在「缓存路径」（ppl 没有 domains）才补，否则同一张卡会出现两张领域表。
    if ppl.get("domains"):
        return
    # 同一张卡只印一次：标记存在卡对象 `c` 上（不是模块全局 —— 一个进程会打好几张卡）
    if isinstance(box, dict):
        if box.get("_dom_printed"):
            return
        box["_dom_printed"] = True
    try:
        from src.evidence import domains as DMS
        _u = [r.get("uid") for r in (ppl.get("rows") or [])] or list(uids or [])
        _c = DMS.combine(DMS.load(), _u, cap=40)
        if _c.get("n"):
            w("| 维度 | 分布 |")
            w("|---|---|")
            for _ln in DMS.lines(_c, label=label):
                w(_ln)
            w("")
    except Exception as _e:                                # noqa: BLE001
        print("  ! 领域画像渲染失败 %s: %s" % (type(_e).__name__, _e))
        _safe.skip('subject.py:752', _e)


def _commenters_of(db, mid: str, cap: int = 600) -> dict:
    """原帖评论者：谁在接话（不是「说了什么」）。

    2026-12-09 用户问「原博文评论者画像怎么没有了」。之前这张卡只有
    `probe`（cprobe 的前排控评观测）和「评论区实测」，两者都不回答「评论的人是谁」。
    数据早就在库里（`monitor.comments` 已存 uid/name/fans），只是没人读。

    返回 `{n, n_uids, uids, profiles}`，全程零请求（画像来自缓存）。
    """
    out = {"n": 0, "n_uids": 0, "uids": [], "profiles": {}}
    if not mid:
        return out
    try:
        from src.mongo_store import as_db
        rows = list(as_db(db)["comments"].find(
            {"mid": str(mid)}, {"uid": 1, "fans": 1, "name": 1}).limit(cap))
    except Exception as e:                                  # noqa: BLE001
        from src import safe as _sf
        _sf.skip(__file__, e)
        return out
    if not rows:
        return out
    uids = [str(r.get("uid")) for r in rows if r.get("uid")]
    out["n"] = len(rows)
    out["uids"] = list(dict.fromkeys(uids))
    out["n_uids"] = len(out["uids"])
    out["profiles"] = _profiles_from_cache(out["uids"], cap=8, rows=rows)
    out["dg"] = _dg_from_cache(out["uids"])
    return out


def _dg_from_cache(uids: list) -> dict:
    """把缓存里的主页属性拼成 `demog.summarize()` 的入参，好让评论者画像
    和 buzz 卡的「互动者画像」用**同一个渲染器**（R4：一处实现）。

    只读缓存，零请求；缓存里没有的号不编（缺不是 0）。
    """
    if not uids:
        return {}
    try:
        from src.evidence import demog as DG
        cache = DG.load_cache()
    except Exception:                                        # noqa: BLE001
        return {}
    profs, dets = [], []
    for u in dict.fromkeys(str(x) for x in uids if x):
        p = cache.get(u) or {}
        d = cache.get("d:" + u) or {}
        if not p and not d:
            continue
        profs.append({"ok": bool(p), "uid": u, "name": p.get("name"),
                      "gender": p.get("gender"), "fans": p.get("fans")})
        if d:
            _bd = str(d.get("birthday") or "")
            _y = 0
            for _t in _bd.replace("-", " ").split():
                if _t.isdigit() and 1940 <= int(_t) <= 2025:
                    _y = int(_t)
                    break
            dets.append({"ok": True, "uid": u, "birthday": _bd,
                         "ip": d.get("ip"), "created_at": d.get("created_at"),
                         "age": (datetime.now().year - _y) if _y else None,
                         "avatar": d.get("avatar") or p.get("avatar")})
    if not any(x["ok"] for x in profs):
        return {}
    try:
        return DG.summarize(profs, dets) or {}
    except Exception:                                        # noqa: BLE001
        return {}


def _commenter_lines(c: dict) -> list[str]:
    """评论者画像——和 buzz 卡「互动者画像」同一个渲染器（R4）。

    2026-12-09 用户明确：不要「谁在评论区接话」那张自造表，
    要的是 buzz 卡那种「性别 / 年龄 / 属地」画像。
    """
    cm = c.get("commenters") or {}
    n, nu = int(cm.get("n") or 0), int(cm.get("n_uids") or 0)
    if not n:
        return []
    dg = cm.get("dg") or {}
    known = int(dg.get("n") or 0)
    out = ["### 评论者画像（性别 / 年龄 / 属地）", ""]
    out.append("原帖评论 **%d 条 / %d 个账号**，其中 %d 个号能问到主页属性（只读缓存，零请求）。"
               % (n, nu, known))
    out.append("")
    if known < 5:
        out.append("> **样本不足**：有属性的只有 %d 个号（门槛 5）。评论者多数是沉默号，"
                   "主页属性本来就缺 —— **缺不是 0**。" % known)
        out.append("")
        return out
    try:
        from src.evidence import demog as DG
        for _line in DG.lines(dg, label="评论者"):
            out.append(_line)
    except Exception as e:                                   # noqa: BLE001
        from src import safe as _sf
        _sf.skip(__file__, e)
        out.append("> ⚠ 评论者画像渲染失败：%s" % type(e).__name__)
    out.append("")
    out.append("> 评论者与发帖人是两拨人：发帖人决定「这件事被怎么说」，"
               "评论者决定「这话有没有人接」——两者合起来才是舆论，单看一边都会误判。")
    out.append("")
    return out


def _profiles_from_cache(uids: list, cap: int = 12, rows: list | None = None) -> dict:
    """证据号的账号画像——**只读缓存，不发请求**。

    为什么读缓存而不现抓：这张卡每 20 分钟重出一次，现抓会把配额烧在同一个议题上；
    而画像数据在其他链路（buzz/claim/核验）里已经抓到就落 `data/.demog_cache.json`，
    攒到就有，没攒到就写「已核验 0/N」，不让读者以为是「查了但没属性」。

    2026-11-26 用户要求：spam 卡要有「批次人群画像 / 转发者画像 / 触达者画像」。
    批次号是我们唯一能确定「同一批被唤起」的人群，所以先补这一层。
    """
    out = {"n": 0, "total": len(uids), "rows": [], "gender": {}, "fans": {},
           "ip": {}, "reg_day": {}, "no_avatar": 0, "age": {}, "domains": {}}
    if not uids:
        return out
    try:
        from src.evidence import demog as DG
        cache = DG.load_cache()
    except Exception:                                  # noqa: BLE001
        return out
    # 计数用**全部**证据号，只有表格行受 cap 限制。
    # 原来连计数都切了 cap=12 → 库里 15 个号全核过，卡上却永远写「已核验 12 / 15」
    # （2026-12-02 用户追问「是不是核验少了」）。
    _all = list(dict.fromkeys(str(x) for x in uids if x))
    for u in _all:
        p = cache.get(u) or {}
        d = cache.get("d:" + u) or {}
        if not p and not d:
            continue
        # 证据行里本来就有昵称和粉丝（卡片上面那张表），缓存里没有时用它兜底：
        # 否则补完全部画像，表里还会出现「账号 ? · 粉丝 None」（2026-12-02 用户指出）。
        _ev = {}
        for _r in (rows or []):
            if str(_r.get("uid")) == u:
                _ev = _r
                break
        row = {"uid": u, "name": p.get("name") or _ev.get("name") or "",
               "gender": (p.get("gender") or "").lower(),
               "fans": (p.get("fans") if p.get("fans") not in (None, 0)
                        else _ev.get("fans")), "birthday": d.get("birthday") or "",
               "ip": d.get("ip") or "", "reg_day": d.get("reg_day") or "",
               "age": d.get("age"), "no_avatar": bool(p.get("default_avatar"))}
        if len(out["rows"]) < cap:
            out["rows"].append(row)
        g = row["gender"] or "未知"
        out["gender"][g] = out["gender"].get(g, 0) + 1
        if row["fans"] is not None:
            k = ("<100" if row["fans"] < 100 else "100-499" if row["fans"] < 500
                 else "500-5k" if row["fans"] < 5000 else "5k-5万" if row["fans"] < 50000
                 else "≥5万")
            out["fans"][k] = out["fans"].get(k, 0) + 1
        if row["ip"]:
            out["ip"][row["ip"]] = out["ip"].get(row["ip"], 0) + 1
        if row["reg_day"]:
            out["reg_day"][row["reg_day"]] = out["reg_day"].get(row["reg_day"], 0) + 1
        if row["age"] is not None:
            out["age"][str(row["age"])] = out["age"].get(str(row["age"]), 0) + 1
        if row["no_avatar"]:
            out["no_avatar"] += 1
        out["n"] += 1            # 计数与表格行数分开（cap 只管表格）
    # 领域画像（这批号平时发什么）：同样只读缓存。点赞接口不公开，
    # 所以只能给「发博领域」，不能给「关注领域」（2026-11-28 用户提问）。
    try:
        from src.evidence import domains as DMS
        out["domains"] = DMS.combine(DMS.load(), list(out["rows"] and
                                                      [r["uid"] for r in out["rows"]] or uids),
                                     cap=cap)
    except Exception:                                    # noqa: BLE001
        out["domains"] = {}
    return out


def _kind_share(uids: list, cap: int = 60) -> dict:
    """这批号**是谁**：政务 / 媒体 / 机构 / 个人（只读缓存，不发请求）。

    2026-11-26 用户要求：遂川政法 这类政务号要在卡里单列一档 —— 政务/媒体号
    发同一段是运营模板与通稿分发，与人肉投放是两件事，混在一张「疑似水军」表里
    会让读者把「政务号转发」读成「水军」。判据量的是行为，「是谁」必须单独成行。
    """
    names = []
    try:
        from src.evidence import demog as DG
        cache = DG.load_cache()
    except Exception:                                  # noqa: BLE001
        return {"n": 0}
    for u in list(dict.fromkeys(str(x) for x in uids if x))[:cap]:
        nm = (cache.get(u) or {}).get("name") or ""
        if nm:
            names.append(nm)
    if not names:
        return {"n": 0}
    try:
        from src import account_kind as AK
        sh = AK.shares(names)
    except Exception:                                  # noqa: BLE001
        return {"n": 0}
    sh["n"] = len(names)
    return sh


def _anchor_gen_block(w, c: dict) -> None:
    """锚点内的同骨架簇：这批号转同一条时，有没有统一措辞（转发附言）。

    这一段的结论强度比话题级那一段高：它只描述「本案这一批号」，
    而话题级那一段混着通稿分发网与其它事件（2026-11-27 事故的根源）。
    """
    anc = c.get("anchor") or {}
    if not anc.get("seed"):
        return
    cs = c.get("anchor_clusters") or []
    ap = c.get("anchor_posts") or []
    w("### 锚点内的措辞（这批号转同一条时写了什么）")
    w("")
    if not ap:
        w("（没抓到这一批的转发行明细）")
        w("")
        return
    # 节奏：把这一批的发布间隔算出来。人不会一分钟一条、连发八条还卡在同一秒上，
    # 定时任务会（实测 18:11:19 / 18:12:17 / 18:13:17 … 间隔 57~60 秒，抖动 < 3 秒）。
    ts = sorted(t for t in (_pub_ts(x) for x in ap) if t > 0)
    if len(ts) >= 3:
        gaps = [b - a for a, b in zip(ts, ts[1:])]
        gaps_sorted = sorted(gaps)
        med = gaps_sorted[len(gaps_sorted) // 2]
        jitter = (max(gaps) - min(gaps))
        w("节奏：**每隔 %.0f 秒一条**（%d 条，间隔 %.0f~%.0f 秒，抖动 ±%.0f 秒）。"
          % (med, len(ts), min(gaps), max(gaps), jitter / 2))
        w("")
        if med <= 180 and jitter <= 120:
            w("> 这是**排队发**的节奏，不是人在刷：人的间隔会长短不一，"
              "定时任务才会稳定在同一个步长上。")
            w("")
    said = [p for p in ap if (p.get("text") or "").strip() not in ("", "转发微博")]
    w("这一批 **%d** 条转发里，带自己文字的 **%d** 条。" % (len(ap), len(said)))
    if not said:
        w("")
        w("**全部是「转发微博」，一个字都没写** —— 它们没有在替某句话背书，"
          "只是在做一个动作。这一点决定了这张卡能说什么：")
        w("")
        w("- 能说：这批号在同一段时间里做了同一个动作（转同一条）；")
        w("- 不能说：它们在散布某个说法（没有附言，没有二次措辞）。")
        w("")
        return
    if cs:
        w("")
        w("| 骨架 | 号 | 帖 | 跨度 |")
        w("|---|---|---|---|")
        for g in cs[:3]:
            w("| `%s` | %s | %s | %s 分 |" % (
                (g.get("sk") or "")[:40], g.get("n_uids"), g.get("n_posts"),
                int(round(float(g.get("span_min") or 0)))))
        w("")
    else:
        w("")
        w("附言互不相似（没有共同模板）。")
        w("")


def _gen_block(w, c: dict) -> None:
    """同骨架簇：换号、换地名、换金额都拦不住的那一层（生成器）。

    为什么放在「原始材料」里而不是「判据表」里：
    `src/generator.py` 的相似度没有人工标签，只能给排序与证据，不能单独定性。
    这里只展示「哪几段话是同一套骨架、由哪些号在什么时间发的」，
    判定仍交给读者 + 上面的批次/连号段两栏。
    """
    cl = c.get("gen_clusters") or []
    if not cl:
        return
    from src import generator as G
    w("### 话题级同骨架簇（背景，**不是本案证据**）")
    w("")
    if c.get("anchor", {}).get("seed"):
        w("下面这几簇是在**整个话题**里找出来的，和本案锚点不是同一件事"
          "（通常是媒体的通稿分发网）。列出来是为了说明「这个话题里还有谁在批量发帖」，"
          "判本案时不要用它。")
        w("")
    w("")
    w("| 骨架 | 号 | 帖 | 跨度 | 这批号像谁 |")
    w("|---|---|---|---|---|")
    for x in cl[:3]:
        tr = x.get("triage") or {}
        span = (x["t_max"] - x["t_min"]) / 60.0 if x.get("t_min") else 0.0
        w("| `%s` | %d | %d | %.0f 分 | %s |" % (
            (x["sk"] or "")[:44], x["n_uids"], x["n_posts"], span, tr.get("label") or "待核"))
    w("")
    top = cl[0]
    w("最大一簇的原文（按发布时间）：")
    w("")
    for p in sorted(top["posts"], key=lambda z: z.get("t_pub") or 0)[:4]:
        t = ""
        if p.get("t_pub"):
            t = time.strftime("%m-%d %H:%M", time.gmtime(p["t_pub"] + 8 * 3600.0))
        w("- **%s**（uid %s）发布 **%s** · 赞 %s" % (
            p.get("name") or "?", p.get("uid"), t or "?", _s(p.get("likes"))))
        w("  - %s" % (p.get("text") or "")[:100])
        if p.get("mid"):
            w("  - https://m.weibo.cn/detail/%s" % p["mid"])
    w("")
    # 三信号合取：只有生成器命中不等于投放。用户 2026-11-26 的方法论要求
    # 「身份 · 生成器 · 调度器 · 批次 · 战役」分开取证、不能拿一条当三条用。
    labs = [(x.get("triage") or {}).get("label") or "" for x in cl[:3]]
    n_disp = sum(1 for x in labs if x.startswith("分发网"))
    n_burst = sum(1 for x in labs if "齐发" in x)
    n_scr = sum(1 for x in labs if "散点" in x)
    w("**三信号怎么合取**：生成器命中 %d 簇 · 调度器（%d 分钟内齐发）%d 簇 · 散点 %d 簇。"
      % (len(cl[:3]), 10, n_burst, n_scr))
    w("")
    if n_disp == len(labs):
        w("> 这三簇都是**政务/媒体分发网**（同一家媒体的多个子号转发同一篇）。"
          "分发网能让「换号」这一层失效，但它证明的是**通稿覆盖**，不是投放 —— "
          "要判投放，需要同一批纯个人号在分钟级齐发（这三簇里 0 个）。")
    elif n_burst and not n_disp:
        w("> 有 %d 簇是**分钟级齐发**且不像机构号：这是调度器信号。"
          "但注册日没拿到（缓存里没这批号的 `profile/detail`），"
          "所以只能写「待核」——补料后再判。" % n_burst)
    else:
        w("> 分发网 %d 簇 · 齐发 %d 簇 · 散点 %d 簇：**没有一簇是「纯个人号 + 分钟级齐发」**，"
          "按方法论属于「有模板、无调度证据」。" % (n_disp, n_burst, n_scr))
    w("")


def _url_of(mid: str) -> str:
    return ("https://m.weibo.cn/detail/%s" % mid) if mid else ""


def _cut2(s: str, n: int = 46) -> str:
    t = (s or "").replace("\n", " ").replace("|", "／").strip()
    return t[:n] + ("…" if len(t) > n else "")


def _ts_key(v) -> float:
    if isinstance(v, (int, float)) and v > 0:
        return float(v)
    if isinstance(v, str) and v.strip():
        w = parse_when(v)
        return w.timestamp() if w else 0.0
    return 0.0


def _anchor_rows(c: dict) -> list[dict]:
    """锚点里那批号实际发的帖，按时间正序（读者要能一眼看出「排队」）。"""
    rows = list(c.get("anchor_posts") or [])
    rows.sort(key=lambda r: (_ts_key(r.get("when")), str(r.get("uid") or "")))
    return rows


def _span_text(rows: list[dict]) -> str:
    ts = [_ts_key(r.get("when")) for r in rows]
    ts = [t for t in ts if t > 0]
    if len(ts) < 2:
        return "同一分钟"
    m = (max(ts) - min(ts)) / 60.0
    if m < 1:
        return "同一分钟内"
    if m < 60:
        return "%d 分钟内" % round(m)
    return "%.1f 小时内" % (m / 60)


def _dur(s: float) -> str:
    if s < 90:
        return "%d 秒" % round(s)
    if s < 5400:
        return "%d 分钟" % round(s / 60)
    return "%.1f 小时" % (s / 3600)


def _gap_stats(rows: list[dict]) -> str:
    ts = sorted(t for t in (_ts_key(r.get("when")) for r in rows) if t > 0)
    if len(ts) < 3:
        return ""
    gaps = [b - a for a, b in zip(ts, ts[1:])]
    gaps.sort()
    med = gaps[len(gaps) // 2]
    txt = "%d 条，相邻间隔中位 %s" % (len(ts), _dur(med))
    if med >= 1 and max(gaps) / max(med, 1e-9) < 2.5:
        txt += "（间隔几乎相等 —— 这是排队发，不是人在刷）"
    return txt


def _n(v) -> int:
    """detail 里的计数：可能是 int，也可能是 list（旧口径），两种都要认。"""
    if isinstance(v, (list, tuple, set, dict)):
        return len(v)
    try:
        return int(v or 0)
    except Exception:  # noqa: BLE001
        return 0


def _ablation_line(c: dict) -> str:
    """消融一行（R29 之后新增）：帖数 → 独立作者数。

    数据源用卡自己的证据帖（`posts` / `anchor_posts`），不额外抓取。
    """
    try:
        from src import signals as _SG
        rows = c.get("posts") or c.get("anchor_posts") or []
        return _SG.ablation_line(_SG.ablation(rows))
    except Exception as e:                                   # noqa: BLE001
        safe.skip(__file__, e)
        return ""


def _judge_table(c: dict) -> str:
    """依据表：判据 / 含义 / 本次 / 是否命中。两个渲染函数共用。

    注意 `clusters` 这个键在 spam 的 detail 里不存在（它在 coordination.clusters 下），
    第一版把它当 top-level 读，于是整张表一行都渲染不出来 —— 台账卡出现「空的依据表」。
    """
    det = c.get("detail") or {}
    co = det.get("coordination") or {}
    rows: list[tuple[str, str, str, bool]] = []

    b = det.get("batch")
    if isinstance(b, dict):
        _cov = b.get("coverage")
        rows.append(("批次", "连号段（同批注册）或跨号同稿",
                     "连号段覆盖 %s · 同稿组 %d" % (
                         ("%.0f%%" % (100 * float(_cov)) if _cov is not None else "—"),
                         _n(b.get("dup_accounts"))),
                     bool(b.get("hit"))))
    sf = det.get("soft")
    if isinstance(sf, dict):
        _xv = "同稿组 %d 组 · 个人号 %d 个" % (
            _n(sf.get("n_groups")), _n(sf.get("n_soft")))
        if _n(sf.get("n_cross_month")):
            _xv += " · 跨月 %d 组" % _n(sf.get("n_cross_month"))
        rows.append(("软水军", "个人大号跨号同稿长文（≥60 字，账号外观像真人）",
                     _xv, bool(sf.get("hit"))))
    bot = det.get("bots")
    if isinstance(bot, dict):
        rows.append(("bots", "名单内核验过的搬运号",
                     "名单内 %s 帖 / %s 号" % (_s(bot.get("n")), _s(bot.get("n_uids"))),
                     bool(bot.get("hit"))))
    if co:
        rows.append(("跨帖号", "低粉号出现在 ≥3 条不同原帖下",
                     "跨帖号 %s 个（低粉 %s）" % (
                         _s(co.get("cross_n")), _s(co.get("cross_low_n"))),
                     bool(co.get("cross_low_n"))))
        rows.append(("共转簇", "≥12 个低粉号共转同一批原帖（养号池）",
                     "共转簇 %d 个" % len(co.get("clusters") or []),
                     bool(co.get("clusters"))))
    fm = det.get("formations")
    if isinstance(fm, list):
        rows.append(("阵型", "同话题标签 + 同一批号 6 小时内齐发",
                     "阵型 %d 个" % len(fm), bool(fm)))
    rp = det.get("repeaters")
    if isinstance(rp, list) and rp:
        rows.append(("同号复读", "同一个号反复发同一段（推广号/内容农场）",
                     "复读号 %d 个，最高相似度 %.2f" % (
                         len(rp), max(float(r.get("overlap") or 0) for r in rp)),
                     bool(rp)))

    if not rows:
        return "（这一行没有判据明细 —— 多半是旧口径写的行，跑 `bash mongo.sh rejudge` 重算）"
    L = ["| 判据 | 含义 | 本次 | 有迹象 |", "|---|---|---|---|"]
    for label, meaning, val, ok in rows:
        L.append("| %s | %s | %s | %s |" % (label, meaning, _cut2(val, 42), "√" if ok else "—"))
    return "\n".join(L)


def _probe_lines(c: dict) -> list[str]:
    """评论区观测（来自常驻 cprobe）。没数据时明确说「没采到」，不留空。"""
    p = c.get("probe") or {}
    if not p.get("n"):
        return []
    out = ["### 评论区实测（前排评论，来自 cprobe）", ""]
    out.append("| 项 | 值 |")
    out.append("|---|---|")
    out.append("| 采过的帖 | %d 个 |" % int(p.get("n") or 0))
    out.append("| 评论条数 / 账号数 | %d / %d |" % (int(p.get("comments") or 0),
                                                   int(p.get("uids") or 0)))
    out.append("| 出现「同句齐发」的帖 | %d 个 |" % int(p.get("n_dup") or 0))
    out.append("| 前排零赞占比 >=90%% 的帖 | %d 个 |" % int(p.get("zero_like") or 0))
    out.append("")
    if int(p.get("n_dup") or 0) == 0:
        out.append("> 这批帖的前排评论里**没有**「同一句话由多个号在 10 分钟内发出」的形态。"
                   "零赞占比高是正常现象（前排评论本来就少有人点赞），"
                   "所以这一节只能否定「有模板控评」，不能证明「没有水军」。")
    else:
        out.append("> 有 %d 个帖的前排出现同句齐发 —— 这是可复核的控评形态，"
                   "点开对应原帖翻评论区即可核对。" % int(p.get("n_dup") or 0))
    return out


def render_case(c: dict) -> str:
    """一卡一案：只讲锚点那件事，五段，没有话题级内容。"""

    L: list[str] = []
    w = L.append
    anc = c.get("anchor") or {}
    rows = _anchor_rows(c)
    people = anc.get("n_uids") or len(rows)
    kind = anc.get("kind") or "seed"

    w("# 案卷 · %s" % c["topic"])
    w("")
    w("> 生成 %s · 判定 **%s**（%s）· 触发 %s" % (
        datetime.now(CST).strftime("%m-%d %H:%M"), c["verdict"], _s(c["score"]),
        "、".join(CRIT_LABEL.get(s, (s, ""))[0] for s in c["signals"]) or "—"))
    w("")
    # 用户 2026-11-29：「两个文件看起来一样，我读不出改了什么」。
    # 根因是卡片主键是锚点 —— 锚点不变、证据不变，卡就该长得一样。
    # 把「主键是什么、哪几段会随时间变」写在卡头，读者才知道该看哪里。
    _kdesc = (("锚点文本（%s 反复发的那段）" % (anc.get("name") or "?"))
              if kind == "text"
              else (("锚点长文（%s 等 %s 个号发的那段）" % (anc.get("name") or "?", anc.get("n_uids") or "?"))
                    if kind == "dup"
                    else ("锚点原帖 `%s`（%s）" % (anc.get("seed") or "", anc.get("name") or "?"))))
    w("> **本卡主键**：%s —— 证据表、判断依据、账号画像都由它决定，"
      "**锚点不变这些段就不该变**；会随时间变的只有「战役」（这条说法又被转了几批）"
      "和窗口计数。" % _kdesc)
    w("")
    w("## 1. 这一分钟发生了什么")
    w("")
    # 2026-12-06：样本口径必须在卡上可读，且**必须放在首个 `## ` 之后** ——
    # `Card.strip_head()` 会把「第一个 H1 到首个 `## `」之间的所有行删掉（那是给
    # 「本卡主键」这类头部信息腾位置的），放在 `## 1.` 之前必被静默吃掉。
    # 这是本次「改了没生效」的第三层原因（前两层：evidence.py 绕过 pipeline、
    # pipeline._mod 没有 subject 映射）。pipeline.ensure_sections 亦在此兜底。
    _nz0 = (c.get("detail") or {}).get("noise") or {}
    if _nz0:
        _jn = int(c.get("judged_n") or 0)
        _rn = len(c.get("posts") or [])
        # 注意：judged_n 可能是 0（判定时证据全超窗），0 也是有效信息，
        # 所以判「有没有这个键」而不是「值真不真」——这正是 2026-12-06 那 8 张
        # 「证据过期」卡的形态：判定时 0 帖，卡面却印着 21 帖。
        if c.get("sample_src") == "judged":
            # 同一份快照：卡面帖**就是**判定时那批（按 mid 取回），
            # 所以这里的数只差「判定窗口内被剔掉的那些」，不再出现两套样本。
            _pct = ("，占判定样本 %d 帖的 %d%%" % (_jn, round(100.0 * _rn / _jn))
                    if _jn and _rn else "")
            w("> 样本口径：本卡样本 = **判定时那批**（按发布时间取最早 %d 条%s）%s；"
              "结论与证据是同一份数据。" % (_rn, _pct, _cap_note(_rn)))
        elif c.get("sample_src") == "empty":
            # 键在但列表空：多半是判定行被清理/回填时丢了 mid（不是「判定时没帖」）。
            w("> 样本口径：判定行里的样本清单**已不可用**（键在、列表空），"
              "本节为按话题重取的 %d 帖；结论基于判定当时的数据，与本节不是同一批。"
              % (_rn,))
        elif "judged_n" in c and _jn != _rn:
            # 两个数不一致时必须同时印出来（2026-12-06）：结论是**判定时**用那批数据下的，
            # 卡面样本是**重取**的。只印一个数，读者会以为结论是基于眼前这批帖下的。
            w("> 样本口径：判定时 **%d 帖**，本卡重取 **%d 帖**（两者不同：判定发生在 "
              "判定行写入的那一刻，卡面是现在重新取的）；下面数字均按重取样本。"
              % (_jn, _rn) + _cap_note(_rn))
        w("> 样本口径：**%d 帖**中剔除 **%d 帖**商业服务广告 / 平台活动分享（%d%%）后参与判定；"
          "被剔的帖不进入「同号复读 / 阵型 / 批次」判定，但仍在本卡时间窗内。"
          % (_nz0.get("n_raw") or 0,
             (_nz0.get("service_ads") or 0) + (_nz0.get("platform_share") or 0),
             round(100 * (1 - (_nz0.get("share") or 0)))))
        # D 项（2026-12-10）：判定行数。议题今天只判了 5 行、前日 5 行，
        # 与「今天链路断了」是两件事，卡上必须能分清。
        _jr0 = int(c.get("judged_rows") or 0)
        _jp0 = (c.get("judged_prev") or {})
        if _jr0 or _jp0.get("n"):
            if _jp0.get("n"):
                _pd0 = str(_jp0.get("day") or "")
                _pd0 = ("%s-%s" % (_pd0[4:6], _pd0[6:8])) if len(_pd0) == 8 else _pd0
                w("> 判定行数：今日 **%d 行** · 前日（%s）**%d 行**；行数变少只说明"
                  "今天这个话题的新帖少，不是链路断了。"
                  % (_jr0, _pd0, int(_jp0["n"])))
            else:
                w("> 判定行数：今日 **%d 行**（前 3 天没有该议题的判定行）" % _jr0)
        w("")
    if kind == "text":
        w("**同一段话被同一个号反复发** —— %s（uid %s）在本窗口发了 %d 条，"
          "相邻两条相似度 %.2f。" % (anc.get("name") or "？", anc.get("uid") or "？",
                                     anc.get("n_posts") or 0, anc.get("overlap") or 0.0))
        w("")
        w("> %s" % _cut2(anc.get("text") or "", 120))
        w("")
        w("主页：https://weibo.com/u/%s" % (anc.get("uid") or ""))
    else:
        _sg0 = c.get("signals") or (c.get("detail") or {}).get("signals") or []
        _what = "发了同一篇长文" if "soft" in _sg0 else "转同一条"
        w("**%d 个号，在%s%s**：%s" % (
            people, _span_text(rows), _what, anc.get("name") or "（作者没取到）"))
        w("")
        if anc.get("text"):
            w("> %s" % _cut2(anc.get("text"), 120))
        w("")
        if anc.get("seed"):
            w("原帖：%s" % (anc.get("url") or _url_of(anc.get("seed") or "")))
    w("")

    if not rows:
        # 锚点帖的转发者没取到时，退回用批次号从背景样帖里兜（2026-12-06 崩坏卡）
        try:
            _b = (c.get("detail") or {}).get("batch") or {}
            _u = set()
            for _g in (_b.get("dup_groups") or []):
                _u |= {str(x) for x in (_g.get("uids") or [])}
            _u |= {str(x) for x in (_b.get("batch_uids") or [])}
            for _g in ((c.get("detail") or {}).get("soft") or {}).get("groups") or []:
                _u |= {str(x) for x in (_g.get("uids") or [])}
            if _u:
                _cand = [q for q in (c.get("posts") or []) if str(q.get("uid")) in _u]
                if _cand:
                    rows = _cand[:12]
                    w("### 批次证据（这批号实际发出去的帖，逐条可点）")
                    w("")
                    w("> 锚点帖的转发者没取到，下表改用**批次号在背景样本里的帖**兜底（%d 条）。" % len(rows))
                    w("")
                    w("| 时间 | 账号 | uid | 粉丝 | 赞 | 自己写了什么 | 链接 |")
                    w("|---|---|---|---|---|---|---|")
                    for r in rows:
                        w("| %s | %s | %s | %s | %s | %s | %s |" % (
                            _when(r.get("when")) or "?", _cut2(r.get("name") or "", 12),
                            r.get("uid") or "", _s(r.get("followers")), _s(r.get("likes")),
                            _cut2(r.get("text") or "", 24) or "（只有转发，没写字）",
                            _url_of(r.get("mid") or "")))
                    w("")
        except Exception as e:                     # noqa: BLE001
            from src import safe
            safe.skip(__file__, e)
    if rows:
        _sg1 = c.get("signals") or (c.get("detail") or {}).get("signals") or []
        w("### %s（这批号实际发出去的帖，逐条可点）" % ("同稿证据" if "soft" in _sg1 else "批次证据"))
        w("")
        w("| 时间 | 账号 | uid | 粉丝 | 赞 | 自己写了什么 | 链接 |")
        w("|---|---|---|---|---|---|---|")
        for r in rows[:12]:
            w("| %s | %s | %s | %s | %s | %s | %s |" % (
                _when(r.get("when")) or "?", _cut2(r.get("name") or "", 12),
                r.get("uid") or "", _s(r.get("followers")), _s(r.get("likes")),
                _cut2(r.get("text") or "", 24) or "（只有转发，没写字）",
                _url_of(r.get("mid") or "")))
        w("")
        _gaps = _gap_stats(rows)
        if _gaps:
            w("**节奏**：%s" % _gaps)
            w("")
        # 2026-12-07（用户问「11 个号 10 分钟转同一条，怎么判成同号复读（单账号）」）：
        # 判定与卡面**不是同一批帖** —— 判定在 7 天窗内、先剔空转发；卡面是现在从库里重取的。
        # 那批号的动作若压在窗口边界（如 11-30 的动作对 12-07 的判定），判定根本没看到它们，
        # 于是卡上摆着 11 行证据、结论却写「单账号」。不写清这层，读者只会认为判据坏了。
        _sg = c.get("signals") or (c.get("detail") or {}).get("signals") or []
        if "batch" not in _sg and "soft" not in _sg:
            w("> **注意**：这 %d 条是现在从库里取的，而**判定当时没有用上它们**"
              "（判定的样本取的是 7 天窗口内、且先剔掉空转发，这批动作可能压在窗口之外）。"
              "所以 §1 的结论没有采纳这批号 —— 要按今天的库重算，跑 `bash mongo.sh rejudge`。"
              % min(len(rows), 12))
            w("")
    else:
        # 空批次证据的两种成因要分开写：读者没法区分「没发生」和「我们没存」，
        # 而这正是 R2（空结果 ≠ 失败）最常被违反的地方。
        # 卡上的 `c` 是 build() 装配出来的**扁平**结构：批次明细在 `detail.batch` 里，
        # 不在顶层 `c["batch"]`（我第一次就写成 `c.get("batch")`，于是永远是空 dict，
        # 「空转发」那条说明一次都没印出来 —— R31 的又一次：两个键长得一样但不是一个东西）。
        # 只读 `detail.batch`：卡顶层的 `batch` 从来没有过（我第一次写的 `c.get("batch")`
        # 既取不到值，又让 `render_contract` 报「渲染器读了未声明的键」——两处都错在同一个假设上）。
        _b = (c.get("detail") or {}).get("batch") or {}
        _n_dup = len(_b.get("dup_groups") or [])
        _n_seg = len(_b.get("segments") or [])
        if _n_dup or _n_seg:
            w("（这批号的动作是**空转发**（正文只有「转发微博」四个字，短于 `THREAD_MIN_CHARS=6`），"
              "采集端不入库 —— 所以「同稿组 %d 组 / 连号段 %d 个」是从转发链上聚出来的，"
              "这些号的主页里没有可展示的正文。**这不等于它们没发帖**。）" % (_n_dup, _n_seg))
        else:
            w("（这批号实际发的帖没取到 —— 只有锚点本身，下面的判断要打折扣）")
        w("")

    w("## 2. 判断依据（哪条判据把它叫醒的）")
    w("")
    w(_judge_table(c))
    _abl = _ablation_line(c)
    if _abl:
        w("> %s" % _abl)
        w("")
    w("")
    w("> 「有迹象」= 这条判据自己看得到东西，**不是报警**；报警要求多条同时成立。")
    w("")

    # ── 2.5 通稿分发（同步是真的，但不是投放）
    _dgs = (c.get("detail") or {}).get("dispatch_groups") or []
    if _dgs:
        w("### 通稿分发（同步是真的，但不是投放）")
        w("")
        w("这批号的正文**逐字相同**，但成员是政务号 / 媒体 / 机构 ——"
          "同一份通稿各自转发，是发布流程，不是投放。它们**不计入批次判据**。")
        w("")
        w("| 号 | 机构占比 | 同一段话 |")
        w("|---|---|---|")
        for g in _dgs[:3]:
            _nm = "、".join((g.get("names") or [])[:4]) or "-"
            _tx = (g.get("text") or "").replace("|", "/")[:60]
            w("| %s | %d%% | %s |" % (_nm, int(round(100 * float(g.get("org_share") or 0))), _tx))
        w("")

    w("## 3. 这些号是谁")
    w("")
    ks = c.get("kinds") or {}
    if ks.get("n"):
        w("已核验 %d 个号（按名字与主页判）：政务 %d · 媒体 %d · 机构 %d · 个人 %d。" % (
            ks.get("n", 0), ks.get("c_gov", 0), ks.get("c_media", 0),
            ks.get("c_org", 0), ks.get("c_person", 0)))
        w("")
        if ks.get("c_gov", 0) or ks.get("c_media", 0):
            w("> 其中政务/媒体占 %.0f%% —— 这类号发同一段是**运营模板与通稿分发**，"
              "不是人肉投放。" % (100 * (ks.get("gov", 0.0) + ks.get("media", 0.0))))
            w("")
    _fans = sorted(NU.to_int(r.get("followers")) for r in rows if r.get("followers"))
    if _fans:
        _med = _fans[len(_fans) // 2]
        _low = sum(1 for f in _fans if f < 500)
        w("粉丝：中位 **%s**，<500 的 %d/%d（%d%%）。" % (
            _s(_med), _low, len(_fans), round(100 * _low / len(_fans))))
        w("")

    # 生成器层（方法论第 2 点）：同一批号换号也换不掉的文案模板。
    # 只统计**锚点内**的簇，不拿整个话题的聚类充数（那正是「三个世界拼一张卡」的来源）。
    _gc = c.get("anchor_clusters") or []
    w("### 文案模板（这批号换号也换不掉的东西）")
    w("")
    if not _gc:
        w("这批号的正文之间没有聚出同骨架簇 —— 要么都是「转发微博」这种空壳，"
          "要么各写各的。**没有模板**这一条也是信息：说明只有动作同步，没有文案工厂。")
    else:
        w("按「去实体化骨架」聚出 **%d** 簇（数字/地名/机构/@/话题先换成占位符再比）：" % len(_gc))
        w("")
        for _i, _g in enumerate(_gc[:3], 1):
            _sk = str(_g.get("sk") or _g.get("rep") or "")[:70]
            w("- 簇 %d：**%s 个号 / %s 帖** · 骨架 `%s`" % (
                _i, _s(_g.get("n_uids")), _s(_g.get("n_posts")), _sk))
        w("")
        w("> 骨架一致而账号不同，这是**生成器层**的证据：同一份稿被换着号发。"
          "它单靠自己不能证明有人在指挥。")
    w("")

    # 战役层（方法论第 5 点）：同一条说法重复出现了几次、每次换不换号。
    # 2026-11-29 改口径：只认「锚点那条说法」的多次出现，不再把话题桶里的
    # 一堆互不相干的文本簇当「战役」。
    _cp2 = c.get("campaign") or {}
    w("### 战役（这条说法出现过几次）")
    w("")
    w("> **这一段回答什么**：上面证明的是「这一分钟有 N 个号同步」，它回答不了"
      "「这是不是一门长期生意」。要回答那个问题，需要**同一条说法**在不同日子"
      "重复出现，并且每次换一批号（养号池轮换）—— 所以这里只统计「与锚点同一条"
      "说法」的批次，不统计本议题下其他说法。")
    w("")
    _days = int(_cp2.get("anchor_days") or 0)
    _rounds = _cp2.get("anchor_rounds") or []
    if not _days:
        w("这条说法没法做骨架比对（正文太短或全是「转发微博」空壳）—— 没有可比的批次。")
        w("")
    elif _days == 1:
        w("这条说法在本议题 7 天里**只出现过 1 次**（%s 帖 / %s 个号，全在 %s）——"
          "没有第二次，**所以「换号速度」这一次不可计算**。"
          % (_s(_cp2.get("anchor_posts")), _s(_cp2.get("anchor_uids")),
             (_rounds[0].get("day") if _rounds else "?")))
        w("")
        w("> 别把「重合 0%%」读成「换了一批新号」：那是上一版的口径错误 —— 它把本议题下"
          "%s 个**互不相干**的文本簇当成「同一门生意的多次」，不同的事当然用不同的人，"
          "重合必然接近 0。" % _s(_cp2.get("n_camps")))
        w("")
    else:
        w("这条说法在本议题 7 天里出现 **%s 次**（跨 %s 天，累计 %s 帖 / %s 个号）。"
          % (_s(_days), _s(_days), _s(_cp2.get("anchor_posts")), _s(_cp2.get("anchor_uids"))))
        w("")
        _ov0 = _cp2.get("anchor_overlap")
        if _ov0 is not None:
            w("**换号速度**：最近两次的账号重合 **%.0f%%** —— %s" % (
                100 * float(_ov0),
                "换了一批新号（更像投放/养号池轮换）" if float(_ov0) < 0.3
                else "还是那批号在干（更像固定小圈子/营销号）"))
            w("")
        w("| # | 日期 | 帖 | 号 | 与上一次重合 | 代表句 |")
        w("|---|---|---|---|---|---|")
        for _i, _it in enumerate(_rounds[:12], 1):
            _ov = _it.get("overlap_prev")
            w("| %d | %s | %s | %s | %s | %s |" % (
                _i, _it.get("day") or "?", _s(_it.get("n_posts")), _s(_it.get("n_uids")),
                "—" if _ov is None else "%.0f%%" % (100 * float(_ov)),
                _cut2(_it.get("sample") or "", 26)))
        w("")
    if int(_cp2.get("n_camps") or 0):
        w("> 口径提示：本议题 7 天内共有 **%s 个不同说法**（话题桶里的文本簇），"
          "它们不是「同一门生意的 N 次」，只是同一批采集关键词下凑到一起的不同事件 ——"
          "所以既不算战役，也不进上面的表。" % _s(_cp2.get("n_camps")))
        w("")

    ppl = c.get("people") or {}
    pf = c.get("profiles") or {}
    _evn = len(c.get("ev_uids") or [])
    _ln2 = len(c.get("link_uids") or [])
    for _ln in _probe_lines(c):
        w(_ln)
    for _ln in _commenter_lines(c):
        w(_ln)
    w("### 批次号的账号画像（这批号是些什么号 · 证据涉及 %d 个号）" % _evn)
    w("")
    if _ln2 > _evn:
        w("> 口径：本节只核**证据表里出现过的那 %d 个号**。另有关联号 %d 个"
          "（跨帖号 / 同段文本 / 核验名单内），不是本卡证据，只作背景，没逐个核。"
          % (_evn, _ln2 - _evn))
        w("")
    if not ppl.get("n") and _evn:
        # 缓存路径必须按证据号重算：核到 0 个也照实说 0/3，不能退回 27 个关联号的池子
        pf = _profiles_from_cache(c.get("ev_uids") or [],
                                  rows=c.get("posts") or c.get("anchor_posts") or [])
        pf["total"] = _evn
    if ppl.get("n"):
        from src.evidence import people as PP2
        for _ln in PP2.lines(ppl):
            w(_ln)
        w("")
        w("| 账号 | uid | 性别 | 年龄 | 属地 | 注册日 | 粉丝 |")
        w("|---|---|---|---|---|---|---|")
        for _r in (ppl.get("rows") or []):
            w("| %s | %s | %s | %s | %s | %s | %s |" % (
                _cut2(_r.get("name") or "?", 14), _r.get("uid"),
                {"m": "男", "f": "女"}.get(_r.get("gender"), "?"),
                _r.get("age") if _r.get("age") is not None else "未填",
                _r.get("ip") or "—", _r.get("reg_day") or "—",
                _r.get("fans") if _r.get("fans") is not None else "—"))
        w("")
        _domain_rows(w, ppl, c.get("ev_uids"), label="这批号", box=c)
    elif not pf.get("n"):
        # 2026-12-09：原来只写「已核验 0/12」。用户看到的是一句「什么都没核到」，
        # 既不知道是「核了没属性」还是「根本还没核」，也不知道该做什么。
        # 真正的原因是**画像缓存里还没有这批号**（卡在 15:10 出，缓存在 18:07 才补上）——
        # 卡的依赖项变了但卡不会自己重出，所以必须把「下一步动作」印在卡上。
        _tot = max(1, pf.get("total") or 0)
        w("**这批号还没进画像缓存**（0 / %d）——不是「查了没属性」，是**还没查**。" % _tot)
        w("")
        w("补它们（一次补齐这张卡上的所有号，跑完重出这张卡）：")
        w("")
        w("```bash")
        w("bash mongo.sh fill --path \"<这张卡的路径>\" --cap %d" % max(30, _tot))
        w("```")
    else:
        _tot = pf.get("total") or 0
        # 说清「差的那几个是还没核」还是「核了但抓不到」——只写「已核验 10 / 15」
        # 读者会以为剩下 5 个查了没属性（2026-12-02 用户追问「是不是核验少了」）。
        _gap = _tot - int(pf["n"])
        w("已核验 **%d / %d** 个号（只读缓存，不再发请求）%s" % (
            pf["n"], _tot,
            "；**还有 %d 个没核**，补它们：`bash mongo.sh fill --uid %s --cap %d --force`"
            % (_gap, c.get("uid") or "<卡片编号>", _gap) if _gap > 0 else ""))
        w("")
        _domain_rows(w, pf, c.get("ev_uids"), label="这批号", box=c)
        w("| 维度 | 分布 |")
        w("|---|---|")
        _g = pf.get("gender") or {}
        if _g:
            w("| 性别 | %s |" % " · ".join("%s %d" % (k, v) for k, v in _g.items()))
        _f = pf.get("fans") or {}
        if _f:
            w("| 粉丝档 | %s |" % " · ".join("%s %d" % (k, v) for k, v in _f.items()))
        _ip = pf.get("ip") or {}
        if _ip:
            w("| 属地（当前自报 IP） | %s |" % " · ".join(
                "%s %d" % (k, v) for k, v in list(_ip.items())[:6]))
        _rd = pf.get("reg_day") or {}
        if _rd:
            w("| 注册日 | %s |" % " · ".join(
                "%s %d" % (k, v) for k, v in list(_rd.items())[:6]))
        w("| 无头像/默认头像 | %d 个 |" % (pf.get("no_avatar") or 0))
        rows_p = pf.get("rows") or []
        if rows_p:
            w("")
            w("| 账号 | 性别 | 粉丝 | 注册日 | 属地 |")
            w("|---|---|---|---|---|")
            for r in rows_p[:8]:
                w("| %s | %s | %s | %s | %s |" % (
                    _cut2(r.get("name") or "?", 14), r.get("gender") or "?",
                    _s(r.get("fans")), r.get("reg_day") or "?", r.get("ip") or "?"))
    w("")

    _cm = c.get("comments") or {}
    _show_comments = os.environ.get("SPAM_SHOW_COMMENTS") == "1"
    # 2026-12-09 用户：spam 卡不要评论区那段（评论抓得稀，读了也判断不了什么）。
    # 保留原实现，改成开关；要恢复设 SPAM_SHOW_COMMENTS=1。
    if _show_comments:
        w("## 3.5 评论区（这批号发出去之后，谁在看）")
        w("")
    if not _show_comments:
        pass
    elif not _cm or not _cm.get("n"):
        w("**没采到**。评论区要靠 `scripts/comment_probe.py`（常驻 `cprobe`）按帖抓，"
          "它目前只采热搜帖；这个议题的帖不在它的候选里。")
        w("")
        w("要补这一层，跑：`bash mongo.sh cmt <mid>`（或 `python -m scripts.comment_probe --mid <mid> --pages 2`），"
          "抓完重出这张卡。")
    else:
        w("抓了 **%s** 条评论 / **%s** 个账号（`comments_web` 首页），原帖共 %s 条评论。" % (
            _s(_cm.get("n")), _s(_cm.get("n_uids")), _s(_cm.get("post_comments"))))
        w("")
        w("| 维度 | 读数 |")
        w("|---|---|")
        w("| 零赞评论占比 | %d%% |" % round(100 * float(_cm.get("zero_like_share") or 0)))
        _fm = _cm.get("fans_median")
        w("| 评论者粉丝中位 | %s |" % ("—" if _fm is None else _s(_fm)))
        w("| 控评组（同句 ≥3 号 / 10 分钟内） | %s 组 |" % _s(_cm.get("n_dup")))
        _dg = _cm.get("dup_groups") or []
        if _dg:
            w("")
            for _g in _dg[:3]:
                w("- `%s` · %s 个号 · 跨度 %s 秒" % (
                    _cut2(_g.get("text") or "", 40), _s(_g.get("n")), _s(_g.get("span"))))
        w("")
        w("> 评论层回答的是「有没有人接话」；`零赞 100%%` 通常说明**没人看**，而不是「有人在控评」。")
    w("")

    w("## 4. 为什么可能不是（反证）")
    w("")
    _said = False
    if c.get("anchor_offtopic"):
        w("- ⚠ **锚点里没有「%s」**：这批号在转的是另一件事。判据抓到的「同步转发」是真的，"
          "但它**不在这个话题上** —— 不能用来证明该议题被有组织地推。" % c["topic"])
        _said = True
    if ks.get("c_gov", 0) or ks.get("c_media", 0):
        w("- 里面有政务/媒体号：**通稿分发**天然满足「同一段、同时发」，与投放同形不同因。")
        _said = True
    if kind == "text":
        w("- 只有**一个号**在复读：这是推广号/内容农场的行为，不是「一批号被唤起」。")
        _said = True
    if "soft" in (c.get("signals") or []):
        w("- 软水军只看「个人外观 + 跨号同一篇长文」：朋友互转、品牌合作稿、正常转载也会同形 —— "
          "它没有证明收钱或受组织指挥。")
        _said = True
    if people and people < 6:
        w("- 只有 **%d 个号**：这个规模在随机数据里不罕见，说服力有限。" % people)
        _said = True
    if not rows:
        w("- 这批发帖记录没取到，只能看到锚点本身。")
        _said = True
    if not _said:
        w("- 暂未找到结构性反证；但「同时发」只能证明同步，**不能证明有人付钱**。")
    w("")

    w("## 5. 怎么复核")
    w("")
    w("```bash")
    w("bash mongo.sh case %s --days 7          # 重跑这一案" % c["topic"])
    for r in rows[:3]:
        if r.get("mid"):
            w("# %s" % _url_of(r["mid"]))
    w("```")
    w("")

    w("## 6. 能证明什么，不能证明什么")
    w("")
    if c.get("anchor_offtopic"):
        w("**能证明**：这 %d 个号在同一段时间里转发了同一条内容（同步是真的）。  " % people)
        w("**不能证明**：「%s」这个议题正在被有组织地推 —— 它们转的东西与它无关。" % c["topic"])
    elif kind == "text":
        w("**能证明**：同一个号在反复发同一段话（模板化生产）。  ")
        w("**不能证明**：有一批号被同时唤起 —— 这里只有一个人。")
    else:
        w("**能证明**：这 %d 个号在%s转发了同一条内容，账号结构符合「小批次」特征。  "
          % (people, _span_text(rows)))
        w("**不能证明**：谁付的钱、是否为商业投放 —— 那需要委托关系证据，本卡没有。")
    w("")
    w("---")
    w("")
    w("**口径与局限**：窗口 %s 帖 / %s 个账号（话题级，仅作背景）；"
      "「同步」按发布时间算，微博只到秒；主页属性来自 `weibo.com/ajax/profile/detail`，"
      "属地是当前自报 IP，不是注册地。" % (_s(c.get("n_posts")), _s(c.get("n_uids"))))
    return "\n".join(L) + "\n"


def _fresh_line(c: dict) -> str:
    """证据的发布时间范围 + 被时效闸门挡掉的量（2026-12-02 塞尔达卡：9 月的批次被当今天的报警）。"""
    try:
        from src import det_spam as SP
        from src.times import pub_ts
        import time as _t
        d = c.get("detail") or {}
        if d.get("newest_age_h") is not None:
            import time as _t2
            txt = ("> 证据时间范围：判定用的是**近 %.0f 小时内**的 %d 帖；这批判定里最新的帖在 %.1f 小时前"
                   % (d.get("max_age_h") or 168, int(d.get("windows_posts") or 0), float(d["newest_age_h"])))
            if d.get("stale_dropped"):
                txt += ("；**另有 %d 帖因发布超过窗口被排除**"
                        "（不是看不到，而是已经不是当下这件事）" % int(d["stale_dropped"]))
            return txt
        rows = c.get("posts") or c.get("anchor_posts") or []
        if not rows:
            return ""
        keep, stale, newest = SP.fresh(rows)
        ages = [(_t.time() - float(pub_ts(r))) / 3600.0 for r in rows if pub_ts(r)]
        oldest = max(ages) if ages else 0.0
        lim = SP.MAX_AGE_H
        txt = ("> 证据时间范围：**最新 %.1f 小时前**，最早 %.1f 天前（窗口上限 %.0f 小时）"
               % (newest, oldest / 24.0, lim))
        if stale:
            txt += ("；**另有 %d 帖因发布超过 %.0f 小时被排除**"
                    "（它们不是「看不到」，而是「已经不是当下这件事」）" % (stale, lim))
        return txt
    except Exception:                                  # noqa: BLE001
        return ""


def render_ledger(c: dict) -> str:
    """没有锚点时不出案卷，只出台账：数字、判定档、复核入口。"""
    L: list[str] = []
    w = L.append
    w("# 议题台账 · %s · %s · %s" % (c["topic"], c["module"], c["day"]))
    w("")
    w("> 生成 %s" % datetime.now(CST).strftime("%m-%d %H:%M"))
    w("")
    w("## 1. 判定")
    w("")
    w("| 项 | 值 |")
    w("|---|---|")
    w("| 结论 | **%s** |" % (c["verdict"] or "（无）"))
    _nz = (c.get("detail") or {}).get("noise") or {}
    # 2026-12-10 修：`_jn` 原来只在 `if _nz:` 里面赋值，没有 noise 的卡走到下面
    # 就 `UnboundLocalError` —— 整个 `scripts.evidence` 因此中断，今天只出了 10 张卡。
    _jn = int(c.get("judged_n") or 0)
    _rn = len(c.get("posts") or [])
    if "judged_n" in c and _jn != _rn:
        # 判定时与重取的样本量不同时必须并列印（2026-12-06 那 8 张「证据过期」卡：
        # 结论基于 0 帖下的，卡面却列着 21 帖）。
        w("| 样本口径 | 判定时 **%d 帖** · 本卡重取 **%d 帖**（判定发生在判定行写入那一刻；"
          "下面数字按重取样本）%s |" % (_jn, _rn, _cap_note(_rn)))
    w("| 样本口径 | %d 帖中剔除 **%d 帖**商业服务广告 / 平台活动分享（%d%%）后参与判定 |"
          % (_nz.get("n_raw") or 0,
             (_nz.get("service_ads") or 0) + (_nz.get("platform_share") or 0),
             round(100 * (1 - (_nz.get("share") or 0)))))
    # D 项（2026-12-10）：判定行数。今天只判了 5 行 ≠ 今天链路断了 ——
    # 两个数并列，读者才分得清「帖子少」和「没跑」。
    _jr = int(c.get("judged_rows") or 0)
    _jp = (c.get("judged_prev") or {})
    if _jr or _jp.get("n"):
        if _jp.get("n"):
            _pd = str(_jp.get("day") or "")
            _pd = ("%s-%s" % (_pd[4:6], _pd[6:8])) if len(_pd) == 8 else _pd
            w("| 判定行数 | 今日 **%d 行** · 前日（%s）**%d 行** |"
              % (_jr, _pd, int(_jp["n"])))
        else:
            w("| 判定行数 | 今日 **%d 行**（前 3 天没有该议题的判定行）|" % _jr)
    w("| 分值 | %s |" % _s(c["score"]))
    w("| 是否报警 | %s |" % ("是" if c["alarm"] else "否"))
    if not c["alarm"]:
        w("| 总闸 | 未过 —— 六信号不足以判投放；上表「结论」是形态词，"
          "说明「看起来像」，不是判定结果 |")
    w("| 窗口 | %s 帖 / %s 个账号 |" % (_s(c.get("n_posts")), _s(c.get("n_uids"))))
    _fl = _fresh_line(c)
    if _fl:
        w("| 时效 | %s |" % _fl.replace("> 证据时间范围：", "").replace("**", ""))
    w("| 触发信号 | %s |" % ("、".join(CRIT_LABEL.get(s, (s, ""))[0] for s in c["signals"])
                            or "（无）"))
    # 单信号不报警是**规则**，不是漏了 —— 读者在卡上看到「有阵型 0.889、不报警」时
    # 第一反应是「是不是 bug」（用户 2026-12-07 当面问过）。这里把规则写出来。
    if len(c["signals"]) == 1:
        _s0 = c["signals"][0]
        _why = {
            "formation": "阵型按 2026-12-03 的规则**不单独报警**（R28）：它在 227 条议题判定、"
                         "315 个词条里命中 0 次，而「粉丝团/媒体矩阵/买量」外观完全相同；"
                         "需要与批次/搬运号/跨帖号同时成立才升级。",
            "repeater": "单账号刷屏按规则**会**报警（它是「一个人把一件事刷出声量」），"
                        "但如果只命中这一条，卡上不会写「协同」。",
        }.get(_s0)
        if _why:
            w("| 为什么没报警 | %s |" % _why)
    w("")
    w("## 2. 依据")
    w("")
    w(_judge_table(c))
    _abl = _ablation_line(c)
    if _abl:
        w("> %s" % _abl)
        w("")
    w("")
    w("> 上表「有迹象」= 这条判据自身看得到东西；**它不是报警**。"
      "报警要求多条同时成立（见 `src/det_spam.py::alarm_from_detail`）。")
    w("")
    w("## 3. 为什么没有案卷")
    w("")
    w("这一天这个议题**没有找到可指认的锚点** —— 没有一批号共同转发同一条，"
      "也没有一个号在反复发同一段。判据给出的只是「整体形态偏某个方向」，"
      "**给不出「谁在推、用哪些号、推的是什么」**，所以不出案卷。")
    w("")
    w("> 这本身是结论：多数议题的多数日子就是这样 —— 讨论分散、没有可指认的一批号。")
    w("")
    w("## 4. 怎么复核")
    w("")
    w("```bash")
    w("bash mongo.sh ledger %s            # 看这一天的全部议题" % c["day"])
    w("bash mongo.sh case %s --days 7     # 试着找案卷（可能仍然没有）" % c["topic"])
    w("```")
    return "\n".join(L) + "\n"


def render(c: dict) -> str:
    """有锚点 → 一卡一案；没有锚点 → 台账。都不再混排话题级证据。"""
    if not c.get("ok"):
        return "（没有这条判定：%s）" % c.get("why")
    anc = c.get("anchor") or {}
    if anc.get("seed") or anc.get("kind") in ("text", "dup"):
        return render_case(c)
    return render_ledger(c)
