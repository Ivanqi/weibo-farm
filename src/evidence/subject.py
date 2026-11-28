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
}
from src.mongo_store import parse_when

from src.evidence.card import dbref  # 统一 MongoStore / Database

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


def _posts_of(db, mids: list[str], uids: list[str], topic: str = "",
              days: float = 7.0) -> list[dict]:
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
                             -int(r.get("followers") or 0)))
    return rows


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
    except Exception:                                  # noqa: BLE001
        pass
    rows.sort(key=lambda r: str(r.get("when") or ""))
    return rows


def _campaign_of(db, topic: str, mids: list[str]) -> dict:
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
                                   "fetched_at": 1}))
        camps = CP.build(rows, terms=targets_for(topic), min_posts=CP.MIN_POSTS)
        if not camps:
            # 没有战役时也要说清「为什么没有」：是候选太少，还是这议题根本没聚出团。
            kept = [p for p in rows if len(CP._body(p.get("text") or "")) >= CP.MIN_CHARS]
            mx = max((len(g) for g in CP._cluster(kept)), default=0)
            return {"n_camps": 0, "max_group": mx,
                    "n_kept": len(kept), "n_rows": len(rows)}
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
        except Exception:                                  # noqa: BLE001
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
    coord = d.get("coordination") or {}
    bots = d.get("bots") or {}

    # --- 原始材料：从 detail 里把"点得到"的东西捞出来
    dup = []
    for g in (batch.get("dup_groups") or [])[:3]:
        dup.append({"names": g.get("names") or [],
                    "uids": g.get("uids") or [],
                    "share": g.get("share"),
                    "n": g.get("n")})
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

    posts = _posts_of(db, mids, uids, topic=topic, days=7.0)
    b = ((row.get("detail") or {}).get("batch") or {})
    b_uids = list(b.get("batch_uids") or [])
    for g in (b.get("dup_groups") or []):
        b_uids += list(g.get("uids") or [])
    batch_posts = _batch_posts(db, b_uids)
    camp = _campaign_of(db, topic, [p.get("mid") for p in posts if p.get("mid")] + mids)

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
    anchor_posts = [p for p in batch_posts
                    if (not a_kind or a_kind == "seed") and anchor and str(p.get("seed") or "") == seed_mid]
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
    return {
        "ok": True,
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
    """发布时间（不是抓取时间）。`posts` 里 `at` 是抓到的那一刻，`when` 才是发布。"""
    w = p.get("when") or ""
    if w:
        try:
            return time.mktime(time.strptime(w, "%a %b %d %H:%M:%S %z %Y")) - 8 * 3600.0
        except Exception:                          # noqa: BLE001
            pass
    v = p.get("at")
    return float(v) if isinstance(v, (int, float)) else 0.0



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


def _profiles_from_cache(uids: list, cap: int = 12) -> dict:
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
    for u in list(dict.fromkeys(str(x) for x in uids if x))[:cap]:
        p = cache.get(u) or {}
        d = cache.get("d:" + u) or {}
        if not p and not d:
            continue
        row = {"uid": u, "name": p.get("name") or "",
               "gender": (p.get("gender") or "").lower(),
               "fans": p.get("fans"), "birthday": d.get("birthday") or "",
               "ip": d.get("ip") or "", "reg_day": d.get("reg_day") or "",
               "age": d.get("age"), "no_avatar": bool(p.get("default_avatar"))}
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
    out["n"] = len(out["rows"])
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


def _render_legacy(c: dict) -> str:
    if not c.get("ok"):
        return "（没有这条判定：%s）" % c.get("why")
    L: list[str] = []
    w = L.append
    w("# 证据卡 · %s · %s · %s" % (c["topic"], c["module"], c["day"]))
    w("")
    w("生成时间：%s" % datetime.now(CST).strftime("%Y-%m-%d %H:%M"))
    w("")
    cp = c.get("campaign") or {}
    w("## 0. 战役（这条判定属于哪一场）")
    w("")
    anc = c.get("anchor") or {}
    # 文本锚点没有 seed，所以不能再拿 `seed` 当开关（第一版就是这么吞掉整段的）
    if anc.get("seed") or anc.get("kind") == "text":
        if anc.get("kind") == "text":
            # 没有共同原帖：真凭据是「同一个号把同一段话反复发」。
            # 大女主卡 2026-11-27 就被这里坑过：结论写「阵型」，点开只有盐言剧场一个号。
            w("**本案锚点（先看这个）**：没有共同转发的原帖；证据是**同一个号在反复发同一段** —— %s（uid %s）"
              % (anc.get("name") or "？", anc.get("uid") or "？"))
            w("")
            w("这个号在本窗口里发了 **%d** 条，相邻两条的相似度 %.2f · 主页：%s" % (
                anc.get("n_posts") or 0, anc.get("overlap") or 0.0, anc.get("url") or "？"))
            w("")
            w("**注意：这是单账号复读（推广号/内容农场），不是一批号被同时唤起 —— "
              "判据把它叫「同号复读（单账号）」，不叫阵型。**")
        else:
            w("**本案锚点（先看这个）**：这批号共同转发的是同一条 —— %s" % (
                anc.get("name") or "（作者没取到）"))
        w("")
        if anc.get("text"):
            w("> %s" % anc["text"].replace("\n", " ")[:160])
        else:
            w("> （原帖正文没落到库里，只有 mid —— 这一条必须点开核对）")
        w("")
        # 「原帖：… 被 N 个号转发」只对 seed 锚点成立；文本锚点没有原帖，
        # 印出来就是「发布 ？· 被 1 个号转发」这种读者一眼看出是模板的东西。
        if anc.get("kind") != "text":
            w("原帖：%s · 发布 %s · 被这一批 **%d** 个号转发" % (
                anc.get("url"), _when(anc.get("when_ts")) if anc.get("when_ts") else "？",
                anc.get("n_uids") or 0))
        w("")
        w("")
        if c.get("anchor_offtopic"):
            # 锚点是「另一件事」：判据抓到的阵型/复读是真的，但它发生在这个词条之外。
            # 留学生词条 2026-11-27 就是这样：12 个连号号转的是环球时报「中剧出海」。
            w("")
            w("> ⚠ **锚点内容里没有「%s」—— 这批号在转的是另一件事。**"
              "本卡能证明的是「这批号存在、且在同一分钟里转发同一条」，"
              "**不能**证明「%s 这个议题正在被有组织地推」。"
              "要判后者，得先找到转发内容本身与本议题相关的批次。" % (c["topic"], c["topic"]))
            w("")
        w("**下面这段「战役」是这个搜索话题的整体背景，不是本案的对象。"
          "判本案时以锚点为准 —— 话题里混进来的通稿、时事、名人帖都与它无关。**")
        w("")
    if not cp:
        w("（战役聚类没跑出来：该议题 7 天内没有可用的帖子）")
    elif not cp.get("n_camps"):
        w("这个议题没有聚出战役：7 天内 %s 条帖、去转发链后可用 %s 条，"
          "最大的同稿组只有 %s 条（门槛 %d 条）。" % (
              _s(cp.get("n_rows")), _s(cp.get("n_kept")),
              _s(cp.get("max_group")), 4))
        w("")
        w("**这本身是信息**：说明该议题的讨论是分散的，没有「同一套说法反复出现」。"
          "下面的证据只能算单点，不能当成一场战役的一部分。")
    else:
        w("| 项 | 值 |")
        w("|---|---|")
        w("| 靶子 | %s |" % (cp.get("target") or "（帖里没有明确靶子）"))
        _narr = cp.get("sample") or ""
        w("| 叙事 | %s |" % ("“%s…”" % _narr[:46]))
        if anc.get("text") and _narr and anc["text"][:16] not in _narr:
            w("| ⚠ 叙事≠锚点 | 上面是话题里最热的帖；本案锚点是「%s」 |"
              % anc["text"].replace("\n", " ")[:32])
        if anc.get("seed"):
            w("| 锚点规模 | **%d 个号**转发同一条（话题级规模 %s 帖 / %s 号，仅作背景） |" % (
                anc.get("n_uids") or 0, _s(cp.get("n_posts")), _s(cp.get("n_uids"))))
        else:
            w("| 规模 | %s 帖 / %s 个账号 |" % (_s(cp.get("n_posts")), _s(cp.get("n_uids"))))
        w("| 时间窗 | %s 天（跨度 %s 天）· 首次 %s · 最近 %s |" % (
            _s(cp.get("days")), _s(cp.get("span_days")),
            _when(cp.get("first_seen")) or "本次首见", _when(cp.get("last_seen")) or "—"))
        j = cp.get("uid_jaccard")
        w("| 换号速度 | %s |" % (
            "只有一次出现，无法比较" if j is None or float(j) < 0
            else "相邻两次账号重合 %.2f（越低越像换号）" % float(j)))
        w("| 账号结构 | 低粉 %s%% · 搬运号 %s%% · 官媒 %s%% |" % (
            _s(100 * float(cp.get("low_fan_share") or 0), 0),
            _s(100 * float(cp.get("bot_share") or 0), 0),
            _s(100 * float(cp.get("media_share") or 0), 0)))
        ks = c.get("kinds") or {}
        if ks.get("n"):
            w("| 号的分档 | 政务 %d · 媒体 %d · 机构 %d · 个人 %d（已核验 %d 个号，按名字判） |" % (
                ks.get("c_gov", 0), ks.get("c_media", 0), ks.get("c_org", 0),
                ks.get("c_person", 0), ks.get("n", 0)))
            if ks.get("c_gov", 0) or ks.get("c_media", 0):
                w("| 怎么读 | 上面这 %d 个号里政务/媒体占 %.0f%% —— 这类号发同一段是"
                  "**运营模板与通稿分发**，与「人肉投放」要分开看 |" % (
                      ks.get("n", 0), 100 * (ks.get("gov", 0.0) + ks.get("media", 0.0))))
        w("| 复制程度 | 逐字同稿占 %s%% |" % _s(100 * float(cp.get("verbatim_share") or 0), 0))
        if cp.get("kid"):
            w("| 台账 | 已登记 `%s`（累计见过 %s 个号） |" % (cp["kid"][:12], _s(cp.get("seen_uids"))))
        else:
            w("| 台账 | **本次新登记的战役** |")
        w("| 本卡证据与之重合 | %s 帖 |" % _s(cp.get("overlap")))
    w("")
    w("怎么读这一段：**同一窗口的 20 条同稿，如果只出现在一天，可能是一次转载；"
      "出现在 8 天、每次换一批号，才叫战役。** 换号速度那一栏就是分界线。")
    w("")
    w("## 1. 结论")
    w("")
    w("| 项 | 值 |")
    w("|---|---|")
    w("| 结论 | **%s** |" % (c["verdict"] or "（无）"))
    w("| 分值 | %s |" % _s(c["score"]))
    w("| 是否报警 | %s |" % ("是" if c["alarm"] else "否（命中证据但未达报警线）"))
    _win = "%s 帖" % _s(c["n_posts"])
    if c.get("n_uids"):
        _win += " / %s 个账号" % _s(c["n_uids"])
    w("| 窗口 | %s |" % _win)
    w("| 触发信号 | %s |" % ("、".join(CRIT_LABEL.get(s, (s, ""))[0] for s in c["signals"])
                            or "（无）"))
    w("")
    # 结论旁边写一句「这句话到底说多大」：读者最容易被「矩阵」这种词带跑，
    # 所以把规模、时间跨度、账号数当场摆出来，让他自己判断这话配不配。
    _b = c.get("batch") or {}
    if "矩阵" in (c["verdict"] or "") or "批次" in (c["verdict"] or ""):
        _n = len(_b.get("batch_uids") or [])
        _sp = _b.get("span_h")
        _txt = "本次证据是 **%d 个号**" % _n if _n else "本次证据是名单内的账号"
        if isinstance(_sp, (int, float)):
            _txt += "，发布时间跨度 **%.0f 分钟**" % (_sp * 60)
        _txt += "。规模决定用词：3~4 个号 + 几分钟内齐发，是「一小批号被同时唤起」；"
        _txt += "几十个号跨多天反复出现，才配叫矩阵。"
        w(_txt)
        w("")
    w("## 2. 依据（含未命中的反证）")
    w("")
    w("| 判据 | 含义 | 本次 | 命中 |")
    w("|---|---|---|---|")
    if c["module"] == "rumor":
        ds = c.get("discourse") or {}
        _cls = ds.get("clusters") or []
        w("| 断言簇 | 同一段可核查说法的聚团数（全窗断言 %s 条） | %s 个 | %s |" % (
            _s(ds.get("n_claims")), _s(len(_cls)), "✓" if _cls else "—"))
        if _cls:
            c0 = _cls[0]
            w("| 扩散面 | 最大簇里有多少个不同账号在传 | %s 个号 / %s 帖 | %s |" % (
                _s(c0.get("spread")), _s(c0.get("posts")),
                "✓" if int(c0.get("spread") or 0) >= 10 else "—"))
            w("| 同稿度 | 簇内文字一致程度（cohesion） | %.2f | %s |" % (
                float(c0.get("cohesion") or 0),
                "✓" if float(c0.get("cohesion") or 0) >= 0.55 else "—"))
            w("| 来源 | 说法里带出处（「据…报道」）的帖数 | %s | — |" % _s(c0.get("material", 0)))
            w("| 对冲 | 带「疑似/网传/未经证实」的帖数 | %s | — |" % _s(c0.get("hedge", 0)))
        _g = ds.get("gate") or {}
        if _g.get("n_considered"):
            # 句级分类器会挡掉大量「不是事实主张」的句子（卫生巾那议题 88% 是电商文案）。
            # 挡住多少必须写在卡上：否则读者无法判断「断言 3 个」是全量还是残余。
            w("| 过闸 | 句级分类器放行 / 候选句数 | %s / %s 句 | — |" % (
                _s(_g.get("n_kept")), _s(_g.get("n_considered"))))
            if int(_g.get("n_refill") or 0) > 0:
                w("")
                w("⚠ 本议题过闸后不足下限（%s 句），已按「最像事实主张」补回 **%s 句**——"
                  "补回来的句子没过闸，结论权重应当打折。" % (
                      _s(_g.get("floor")), _s(_g.get("n_refill"))))
        w("")
        w("**这张表判的是「有一条可核查的说法正在被传」，不是「这话是假的」**——"
          "真伪要拿权威源对照，我们只做形态。也**不含账号协同判据**：传的人多不等于有人在组织。")
        w("")
        if _cls:
            w("最大簇的说法：")
            w("")
            w("> %s" % " ".join(str(_cls[0].get("claim") or "")[:160].split()))
            w("")
        b, bo = c["batch"] or {}, c["bots"] or {}
        rows = []
    elif c["module"] != "spam":
        # 议题级判据判的是「这段话怎么说」，不是「谁在推」。
        # 原来这里照抄 spam 的六条账号判据，于是狗哨卡上出现
        # 「批次 — / 共转簇 0 / 阵型 0」——读者会以为我们查过协同并且没查到，
        # 实际上那条线根本没跑。这是硬错，2026-11-24 用户指出「狗哨是不是水军依据」时发现的。
        ds = c.get("discourse") or {}
        _rows = []
        if "target_share" in ds:
            _rows.append(("靶子", "帖子指向的靶子占比（议题词表命中）",
                          "%.1f%%" % (100 * float(ds["target_share"])),
                          float(ds["target_share"]) >= 0.30))
        if "neg_ratio" in ds:
            _rows.append(("褒贬", "有靶子时负面占比",
                          "%.1f%%" % (100 * float(ds["neg_ratio"])),
                          float(ds["neg_ratio"]) >= 0.80))
        if "presup_share" in ds:
            _rows.append(("预设", "含预设框架词的比例（只展示，不计分）",
                          "%.1f%%" % (100 * float(ds["presup_share"])), None))
        if "abstract_ratio" in ds:
            _rows.append(("抽象", "整活/抽象帖占比（-1 = 还没跑模型）",
                          ("%.1f%%" % (100 * float(ds["abstract_ratio"])))
                          if float(ds["abstract_ratio"]) >= 0 else "未运行", None))
        if "shot_share" in ds:
            _rows.append(("截图", "带图帖里截图转述的占比（分母是带图帖）",
                          "%.1f%%（%s/%s 张）" % (100 * float(ds["shot_share"]),
                                                 _s(ds.get("shot_n")), _s(ds.get("shot_pic_n"))), None))
        for name, desc, val, hit in _rows:
            w("| %s | %s | %s | %s |" % (name, desc, val,
                                         "—" if hit is None else ("✓" if hit else "—")))
        w("")
        w("**本卡不含账号协同判据**（批次 / 跨帖号 / 共转簇 / 阵型）。那些判的是「谁在推」，"
          "属于水军线；议题级判定只判「这段话怎么说」，两者不是一个问题 —— 要协同证据看 spam 线的卡。")
        w("")
        b, bo = c["batch"] or {}, c["bots"] or {}
        rows = []
    else:
        b = c["batch"] or {}
        bo = c["bots"] or {}
        rows = [
        ("batch", "连号段 %s%% · 跨号同稿 %s 号 / %s" % (
            _s(100 * float(b.get("coverage") or 0), 0), _s(b.get("dup_accounts", 0)),
            _s(b.get("dup_share", 0), 2)), bool(b.get("hit"))),
        ("bots", "名单内 %s 帖 / %s 号（名单共 %s 个）" % (
            _s(bo.get("n", 0)), _s(bo.get("n_uids", 0)), _s(bo.get("roster", 0))),
         bool(bo.get("hit"))),
        ("cross", "低粉跨帖号 %d 个（占原帖 %.2f）" % (
            sum(1 for x in c["cross"] if (x.get("fans") or 0) < 100 and (x.get("seeds") or 0) >= 3),
            (sum(1 for x in c["cross"] if (x.get("fans") or 0) < 100 and (x.get("seeds") or 0) >= 3)
             / max(1, len(c["cross"]))) if c["cross"] else 0.0),
         "cross" in c["signals"]),
        ("cluster", "共转簇 %d 个" % len(c["clusters"]), "cluster" in c["signals"]),
        ("formation", "阵型 %d 个" % len(b.get("formations") or []), "formation" in c["signals"]),
    ]
    for key, val, hit in rows:
        name, desc = CRIT_LABEL.get(key, (key, ""))
        w("| %s | %s | %s | %s |" % (name, desc, val, "✓" if hit else "—"))
    w("")
    w("## 3. 原始材料")
    w("")
    if c["dup_groups"]:
        w("### 跨账号同稿")
        w("")
        for g in c["dup_groups"]:
            w("- %s：%d 个号发同一段（占窗口 %.0f%%）" % (
                "、".join(g["names"][:4]) or "（无名）", g.get("n") or len(g["uids"]),
                100 * float(g.get("share") or 0)))
    if c["segments"]:
        w("")
        w("### 连号段（uid 相邻 = 同批注册）")
        w("")
        for seg in c["segments"]:
            # cohort 给的是 [首个 uid, 末个 uid, 个数]，不是 uid 列表
            _u = seg.get("uids") or []
            if len(_u) == 3 and isinstance(_u[2], int):
                w("- `%s` ~ `%s`（%d 个号连号）" % (_u[0], _u[1], _u[2]))
            else:
                w("- %s（%d 个号）" % ("、".join(str(x) for x in _u[:6]), len(_u)))
    if c["bots"].get("hit"):
        w("")
        w("### 已知搬运号（主页核验过：几十秒一帖、数万帖）")
        w("")
        w("- 窗口内 %s 帖来自 %s 个名单内账号" % (_s(c["bots"].get("n")),
                                                  _s(c["bots"].get("n_uids"))))
    if c["cross"]:
        w("")
        w("### 跨帖号（同一低粉号在 ≥3 条原帖下出现）")
        w("")
        w("| 账号 | 粉丝 | 跨原帖数 |")
        w("|---|---|---|")
        for x in c["cross"]:
            w("| %s | %s | %s |" % (x.get("name") or x.get("uid"), _s(x.get("fans")),
                                    _s(x.get("seeds"))))
    w("")
    # 同骨架簇：先给锚点内的（这才算本案证据），话题级那一段降级为背景。
    _anchor_gen_block(w, c)
    _gen_block(w, c)
    bp = c.get("anchor_posts") or c.get("batch_posts") or []
    bt = c.get("batch") or {}
    if bp:
        span = bt.get("span_h")
        if span is None:
            # 库里旧行没有 span_h：直接用这批帖的发布时间现算，别让卡片说「无法计算」。
            ts = [parse_when(x.get("when") or "") for x in bp]
            ts = [t.timestamp() for t in ts if t]
            if len(ts) >= 2:
                span = round((max(ts) - min(ts)) / 3600.0, 2)
                bt["span_h"] = span
                bt["long_span"] = span > 6.0
        w("### 批次证据：同批号**实际发的帖**（这才是证据）")
        w("")
        if span is None:
            w("发布时间跨度：**无法计算**（缺 `when`）—— 不能据此说是「一次齐发」。")
        else:
            w("发布时间跨度：**%.2f 小时**" % span)
            if not bt.get("long_span"):
                w("（在 %.0f 小时以内，属于一次齐发）" % 6)
            if bt.get("long_span"):
                w("")
                w("⚠ 跨度超过 %.0f 小时：这批号是**长期反复搬运**同一份稿，"
                  "不是某次战役里被同时唤起。" % 6)
        w("")
        for p in bp[:8]:
            txt = (p.get("text") or "").replace("\n", " ")[:56]
            w("- **%s**（uid %s · 粉 %s · 赞 %s） 发布 **%s** · 抓取 %s" % (
                p.get("name") or p.get("uid"), p.get("uid"), _s(p.get("followers")),
                _s(p.get("likes")), _when(p.get("when")), _when(p.get("fetched_at"))))
            w("  - %s" % txt)
            w("  - https://m.weibo.cn/detail/%s" % p.get("mid"))
        w("")
    # 批次号的账号画像（只读缓存）：这批号「是谁」——性别/粉丝/注册日/属地/无头像。
    ppl = c.get("people") or {}
    pf = c.get("profiles") or {}
    _evn = len(c.get("ev_uids") or [])
    _ln2 = len(c.get("link_uids") or [])
    w("### 批次号的账号画像（这批号是些什么号 · 证据涉及 %d 个号）" % _evn)
    w("")
    if _ln2 > _evn:
        w("> 口径：本节只核**证据表里出现过的那 %d 个号**。另有关联号 %d 个"
          "（跨帖号 / 同段文本 / 核验名单内），它们不是本卡证据，只作背景，没逐个核。"
          % (_evn, _ln2 - _evn))
        w("")
    if ppl.get("n"):
        # 全量核验（people.verify）：性别/年龄/属地/注册日逐个问过，不是「缓存里恰好有谁」
        try:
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
        except Exception as _e:                            # noqa: BLE001
            print("  ! 画像渲染失败 %s: %s" % (type(_e).__name__, _e))
    if not ppl.get("n") and _evn:
        # 缓存路径必须按「证据涉及的号」重算，否则读者看到 3 行证据、27 个号画像，对不上。
        # 2026-11-28 彩礼卡：证据表 3 行，画像却写「已核验 8 / 27」。
        # 注意：核到 0 个也要照实说 0/3，不能退回那个 27 的池子（那是关联号，不是证据）。
        pf = _profiles_from_cache(c.get("ev_uids") or [])
        pf["total"] = _evn
    if not ppl.get("n") and not pf.get("n"):
        w("已核验 **0 / %d** 个号（属性靠其他链路顺带核，没核到的不编）。"
          % max(1, pf.get("total") or 0))
        w("需要现核就单独跑：`bash mongo.sh vet <uid>`（每次一个号一条请求，"
          "带 `Referer: https://weibo.com/`）。")
    else:
        w("已核验 **%d / %d** 个号（属性来自缓存，不再发请求）。" % (pf["n"], pf["total"]))
        w("")
        w("| 维度 | 分布 |")
        w("|---|---|")
        if pf.get("gender"):
            w("| 性别 | %s |" % " · ".join("%s %d" % (k, v) for k, v in
                                        sorted(pf["gender"].items(), key=lambda x: -x[1])))
        if pf.get("fans"):
            w("| 粉丝档 | %s |" % " · ".join("%s %d" % (k, v) for k, v in
                                         sorted(pf["fans"].items(), key=lambda x: -x[1])))
        if pf.get("ip"):
            w("| 属地（当前自报 IP） | %s |" % " · ".join("%s %d" % (k, v) for k, v in
                                                  sorted(pf["ip"].items(), key=lambda x: -x[1])[:5]))
        if pf.get("reg_day"):
            w("| 注册日 | %s |" % " · ".join("%s %d" % (k, v) for k, v in
                                         sorted(pf["reg_day"].items(), key=lambda x: -x[1])[:5]))
        w("| 无头像/默认头像 | %d 个 |" % pf.get("no_avatar", 0))
        w("")
        w("| 账号 | 性别 | 粉丝 | 注册日 | 属地 |")
        w("|---|---|---|---|---|")
        for r in pf["rows"][:8]:
            w("| %s | %s | %s | %s | %s |" % (
                r.get("name") or r.get("uid"), r.get("gender") or "?",
                _s(r.get("fans")), r.get("reg_day") or "?", r.get("ip") or "?"))
        w("")
        w("> 口径：同一批号指的是「连号段 + 跨号同稿」里被我们抓到的那几个，"
          "不是全量；性别来自 `container/getIndex`，生日/属地/注册日来自 "
          "`weibo.com/ajax/profile/detail`（**属地是当前自报 IP，不是注册地**）。"
          "转发者与互动者画像不在这张卡里——那两层要单独抓转发链与评论区。")
        w("")
    w("### 背景样帖（按粉丝排序，**不是证据**）")
    w("")
    w("这 12 条用来让你看「这个话题里谁在说话」，它们和上面的结论没有逐条对应关系，")
    w("所以下面每条都标了**发布时间** —— 时间跨度大的，说明它们分属不同的日子。")
    w("")
    if not c["posts"]:
        w("（detail 里没有带出 mid/uid，只能按议题回查）")
    for p in c["posts"][:12]:
        txt = (p.get("text") or "").replace("\n", " ")[:70]
        w("- `%s` **%s**（粉 %s · 赞 %s · 发布 %s）%s" % (
            p.get("mid"), p.get("name") or p.get("uid"), _s(p.get("followers")),
            _s(p.get("likes")), _when(p.get("when")), txt))
        w("  - https://m.weibo.cn/detail/%s" % p.get("mid"))
    w("")
    w("## 4. 读者自己怎么复核")
    w("")
    w("```bash")
    w("bash mongo.sh report %s          # 这条帖的完整档案" % (c["posts"][0]["mid"] if c["posts"] else "<mid>"))
    w("bash mongo.sh judge %s %s   # 该议题逐帖判定" % (c["topic"], c["day"]))
    w("```")
    w("")
    w("浏览器打开上面任意 `m.weibo.cn/detail/<mid>`，核对三件事：")
    w("")
    w("1. 这些账号的**粉丝数**是否与卡片一致（我们自己采的，可能有缺失）")
    w("2. 同一段文字是否真的**逐字相同**（卡片按 4-gram 包含率 ≥0.85 判同稿）")
    w("3. 发帖时间是否**集中在同一小时内**（轮换制通常同一时段齐发）")
    w("")
    w("## 5. 局限（写清楚，别让读者高估）")
    w("")
    w("- 样本量：这一格 %s 帖；低于 8 帖时任何比例都不构成结论。" % _s(c["n_posts"]))
    w("- 阈值来源：`MIN_CROSS_SEEDS=3`、`MIN_CROSS_COUNT=2`、`BOT_SHARE_MIN=0.15`、")
    w("  `CONTAIN=0.34` 等是在 2026-11-16~23 的 1802 行真实判定上定的，")
    w("  设计区间为跨帖号 1~4%、批次 0.5~3%；**这不是准确率**。")
    w("- 已知误判：正常用户也会在多个原帖下转发（同好）；")
    w("  新闻通稿会被大量账号逐字搬运（那不是投放，看官媒占比）。")
    w("- 采集覆盖：全库 88.7% 的账号只出现过一次，窗口外的协同看不到。")
    w("")
    return "\n".join(L)


# ---------------------------------------------------------------- 一卡一案
# 2026-11-28：用户第三次说「这张卡读不懂」。
# 根因不是证据不够，是**一张卡里装了三个不同的事件**：
#   战役叙事       = 话题里点赞最高的帖（董明珠谈留学生）
#   话题级同骨架簇 = 话题全窗口聚类（南京保卫战韩国英烈）
#   批次证据       = 锚点内那些号实际转的帖（环球时报「中剧出海」）
# 三段各指一件事，读者当然读不出结论。
#
# 现在按「一卡一案」重排：有锚点（seed / 同号复读）时只讲那一件事，
# 五段：这一分钟发生了什么 / 这些号是谁 / 为什么可能不是 / 怎么复核 / 能证明什么。
# 没有锚点时不编故事，降级成**台账**（只有数字与判定档），个体证据留给 case 卡。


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
                         len(b.get("dup_accounts") or [])),
                     bool(b.get("hit"))))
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

    w("## 1. 这一分钟发生了什么")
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
        w("**%d 个号，在%s转同一条**：%s" % (
            people, _span_text(rows), anc.get("name") or "（作者没取到）"))
        w("")
        if anc.get("text"):
            w("> %s" % _cut2(anc.get("text"), 120))
        w("")
        w("原帖：%s" % (anc.get("url") or _url_of(anc.get("seed") or "")))
    w("")

    if rows:
        w("### 批次证据（这批号实际发出去的帖，逐条可点）")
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
    else:
        w("（这批号实际发的帖没取到 —— 只有锚点本身，下面的判断要打折扣）")
        w("")

    w("## 2. 判断依据（哪条判据把它叫醒的）")
    w("")
    w(_judge_table(c))
    w("")
    w("> 「有迹象」= 这条判据自己看得到东西，**不是报警**；报警要求多条同时成立。")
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
    _fans = sorted(int(r.get("followers") or 0) for r in rows if r.get("followers"))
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

    # 战役层（方法论第 5 点）：这是本议题的第几批，换号快不快。
    _cp2 = c.get("campaign") or {}
    w("### 战役（这是这个议题的第几批）")
    w("")
    w("> **这一段回答什么**：上面证明的是「这一分钟有 N 个号同步」，它回答不了"
      "「这是不是一门长期生意」。战役把 7 天内**同稿 + 同批号**归成一场，再横向比"
      "相邻两场的账号重合 —— 重合高＝同一批人反复干；重合接近 0＝每次都换一批新号"
      "（养号池轮换，这才是投放的常态）。所以「逐场明细」不是给你看流水账，"
      "它唯一的用途是把「换号速度」算出来。")
    w("")
    if not _cp2 or not _cp2.get("n_camps"):
        w("这个议题在 7 天窗口里**只见过这一批号**（或战役聚类没跑出来）—— 没有跨批次可讲。")
    else:
        w("7 天内这个议题聚出 **%s 场**战役（每场 = 一套同稿文案 + 一批号）。"
          % _s(_cp2.get("n_camps")))
        _j = _cp2.get("uid_jaccard")
        if _j is not None and float(_j) >= 0:
            w("")
            w("**换号速度**：相邻两批的账号重合 **%.0f%%** —— %s" % (
                100 * float(_j),
                "换了一批新号（更像投放/养号池）" if float(_j) < 0.3
                else "还是那批号在干（更像固定小圈子/营销号）"))
        w("")
        w("> 单批只能证明「这一分钟有人同步」；**跨批次的换号速度**才回答「这是不是一门长期生意」。")
    w("")

    # 12 场逐场明细：只给总数不给名单，等于让人信我；给了名单才能自己数。
    _lst = _cp2.get("list") or []
    if _lst:
        w("**逐场明细**（按时间；「与上一场重合」= 两场账号集合的 Jaccard）：")
        w("")
        w("| # | 首次 | 末次 | 号 | 帖 | 天数 | 与上一场重合 | 代表句 |")
        w("|---|---|---|---|---|---|---|---|")
        for _i, _it in enumerate(_lst[:20], 1):
            _ov = _it.get("overlap_prev")
            _ovs = "—" if _ov is None else "%.0f%%" % (100 * float(_ov))
            w("| %d | %s | %s | %s | %s | %s | %s | %s |" % (
                _i, _it.get("first_day") or "?", _it.get("last_day") or "?",
                _s(_it.get("n_uids")), _s(_it.get("n_posts")), _s(_it.get("n_days")),
                _ovs, _cut2(_it.get("sample") or "", 26)))
        w("")
        if len(_lst) > 20:
            w("（只列前 20 场，共 %d 场）" % len(_lst))
            w("")

        # 同一份稿跨场复用：这才是「文案工厂」的直接证据，单场只能证明「同一份稿被多个号发」。
        try:
            from src import generator as G
            _by = {}
            for _it in _lst:
                _sk = G.skeleton(_it.get("sample") or "")
                if not _sk:
                    continue
                _by.setdefault(_sk, []).append(_it)
            _multi = sorted([(_k, _v) for _k, _v in _by.items() if len(_v) >= 2],
                            key=lambda kv: -len(kv[1]))
            if _multi:
                w("**同一份稿出现在多场里**（跨批次复用骨架 = 文案工厂的直接证据）：")
                w("")
                for _k, _v in _multi[:3]:
                    w("- %d 场：%s ~ %s · 共 %s 个号 · 骨架 `%s`" % (
                        len(_v), _v[0].get("first_day") or "?",
                        _v[-1].get("first_day") or "?",
                        _s(sum(int(x.get("n_uids") or 0) for x in _v)),
                        _k[:60]))
                w("")
            else:
                w("**没有**同一份稿跨场复用：每场的文案各写各的，重复只发生在同一场内部。")
                w("")
        except Exception as _e:                            # noqa: BLE001
            print("  ! 骨架复用统计失败 %s: %s" % (type(_e).__name__, _e))

    ppl = c.get("people") or {}
    pf = c.get("profiles") or {}
    _evn = len(c.get("ev_uids") or [])
    _ln2 = len(c.get("link_uids") or [])
    w("### 批次号的账号画像（这批号是些什么号 · 证据涉及 %d 个号）" % _evn)
    w("")
    if _ln2 > _evn:
        w("> 口径：本节只核**证据表里出现过的那 %d 个号**。另有关联号 %d 个"
          "（跨帖号 / 同段文本 / 核验名单内），不是本卡证据，只作背景，没逐个核。"
          % (_evn, _ln2 - _evn))
        w("")
    if not ppl.get("n") and _evn:
        # 缓存路径必须按证据号重算：核到 0 个也照实说 0/3，不能退回 27 个关联号的池子
        pf = _profiles_from_cache(c.get("ev_uids") or [])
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
        w("已核验 **0 / %d** 个号（属性靠其他链路顺带核，没核到的不编）。"
          % max(1, pf.get("total") or 0))
    else:
        w("已核验 **%d / %d** 个号（只读缓存，不再发请求）。" % (pf["n"], pf.get("total") or 0))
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
    w("## 3.5 评论区（这批号发出去之后，谁在看）")
    w("")
    if not _cm or not _cm.get("n"):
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
    w("| 分值 | %s |" % _s(c["score"]))
    w("| 是否报警 | %s |" % ("是" if c["alarm"] else "否"))
    w("| 窗口 | %s 帖 / %s 个账号 |" % (_s(c.get("n_posts")), _s(c.get("n_uids"))))
    w("| 触发信号 | %s |" % ("、".join(CRIT_LABEL.get(s, (s, ""))[0] for s in c["signals"])
                            or "（无）"))
    w("")
    w("## 2. 依据")
    w("")
    w(_judge_table(c))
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
    if anc.get("seed") or anc.get("kind") == "text":
        return render_case(c)
    return render_ledger(c)
