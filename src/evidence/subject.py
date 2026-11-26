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


def _posts_of(db, mids: list[str], uids: list[str]) -> list[dict]:
    q = {"$or": [{"mid": {"$in": mids}}, {"uid": {"$in": uids}}]}
    if not mids and not uids:
        return []
    rows = list(db.posts.find(q, {"_id": 0, "mid": 1, "uid": 1, "name": 1, "text": 1,
                                  "followers": 1, "likes": 1, "reposts": 1,
                                  "fetched_at": 1, "when": 1, "topic": 1}).limit(200))
    want = set(mids)
    rows.sort(key=lambda r: (0 if r.get("mid") in want else 1,
                             -int(r.get("followers") or 0)))
    return rows


def _batch_posts(db, uids: list[str], limit: int = 12) -> list[dict]:
    """连号段/同稿组那些号**实际发出来的帖**，带发布时间。

    为什么单独取：卡片原来的「样本微博」是按粉丝排序的热帖，和证据无关 ——
    读者点开看到的是「这个大V 一周发了 7 条不同的话」，而我们要证明的是
    「这 3 个号 4 分钟内发了同一份稿」。证据和样本必须是同一批帖。
    """
    uids = [str(u) for u in uids if str(u or "").isdigit()][:20]
    if not uids:
        return []
    rows = list(db.posts.find({"uid": {"$in": uids}},
                              {"_id": 0, "mid": 1, "uid": 1, "name": 1, "text": 1,
                               "followers": 1, "likes": 1, "when": 1, "fetched_at": 1})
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
        rows = list(db.posts.find({"topic": topic, "fetched_at": {"$gte": since}},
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
        return {
            "target": c.target, "sample": c.sample, "n_posts": c.n_posts,
            "n_uids": c.n_uids, "days": len(c.days), "span_days": c.span_days,
            "uid_jaccard": c.uid_jaccard, "low_fan_share": c.low_fan_share,
            "bot_share": c.bot_share, "media_share": c.media_share,
            "verbatim_share": c.verbatim_share, "n_camps": len(camps),
            "kid": kid, "first_seen": first_seen, "last_seen": last_seen,
            "seen_uids": seen_uids, "overlap": overlap(c),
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

    posts = _posts_of(db, mids, uids)
    b = ((row.get("detail") or {}).get("batch") or {})
    b_uids = list(b.get("batch_uids") or [])
    for g in (b.get("dup_groups") or []):
        b_uids += list(g.get("uids") or [])
    batch_posts = _batch_posts(db, b_uids)
    camp = _campaign_of(db, topic, [p.get("mid") for p in posts if p.get("mid")] + mids)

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
        "kinds": _kind_share(uids),
    }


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


def _profiles_from_cache(uids: list, cap: int = 12) -> dict:
    """证据号的账号画像——**只读缓存，不发请求**。

    为什么读缓存而不现抓：这张卡每 20 分钟重出一次，现抓会把配额烧在同一个议题上；
    而画像数据在其他链路（buzz/claim/核验）里已经抓到就落 `data/.demog_cache.json`，
    攒到就有，没攒到就写「已核验 0/N」，不让读者以为是「查了但没属性」。

    2026-11-26 用户要求：spam 卡要有「批次人群画像 / 转发者画像 / 触达者画像」。
    批次号是我们唯一能确定「同一批被唤起」的人群，所以先补这一层。
    """
    out = {"n": 0, "total": len(uids), "rows": [], "gender": {}, "fans": {},
           "ip": {}, "reg_day": {}, "no_avatar": 0, "age": {}}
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
    w("### 同骨架簇（生成器指纹：换号换不掉模板）")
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


def render(c: dict) -> str:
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
        w("| 叙事 | %s |" % ("“%s…”" % (cp.get("sample") or "")[:46]))
        w("| 规模 | %s 帖 / %s 个账号 |" % (_s(cp.get("n_posts")), _s(cp.get("n_uids"))))
        w("| 时间窗 | %s 天（跨度 %s 天）· 首次 %s · 最近 %s |" % (
            _s(cp.get("days")), _s(cp.get("span_days")),
            cp.get("first_seen") or "本次首见", cp.get("last_seen") or "—"))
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
    _gen_block(w, c)
    bp = c.get("batch_posts") or []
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
    pf = c.get("profiles") or {}
    w("### 批次号的账号画像（这一批是些什么号）")
    w("")
    if not pf.get("n"):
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
