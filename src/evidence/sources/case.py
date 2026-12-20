"""案卷：疑似投放那一档才出的卡。

为什么要有它——每日账（`scripts/ledger.py`）给的是**档位**，证据卡给的是**主题**，
两样都是「率」。用户要的是「链」：谁在干、用哪些号、几点几分、原文长什么样、点开能看见。

这张卡只回答三件事：
1. 哪几个号在同一分钟里发了同一段（带 uid / 分钟 / 原文 / 链接）
2. 它们在别的事件里也一起出现过吗（同骨架 + 同注册日 + 同属地）
3. 反对它的解释是什么（同一事件另一拨人的对照，来自 `contrast`）

不写「疑似水军」这种结论句：档位由 ledger 给，这张卡只负责把链条摆到能逐条复核。
"""
from __future__ import annotations
from src.endpoints import E
from src import safe as _safe

import time

from src.evidence.sources import contrast as CT
from src.evidence import people as PP

MIN_CLUSTER = 3          # 一个案卷至少要 3 个号
MAX_ROWS = 24            # 明细最多列这么多条，多了读者不看


def _t(ts) -> str:
    try:
        return time.strftime("%m-%d %H:%M", time.localtime(float(ts)))
    except Exception:                                  # noqa: BLE001
        return "—"


def _link(p: dict) -> str:
    mid = p.get("mid") or p.get("id") or ""
    uid = p.get("uid") or ""
    if mid:
        return (E.base.m + '/detail/%s') % mid
    if uid:
        return (E.base.w + '/u/%s') % uid
    return ""


def pick(db, word: str, days: int = 7, min_uids: int = MIN_CLUSTER, limit: int = 400):
    """按词条取帖，再用生成器骨架把「同一段话」聚类。

    复用 `src.generator`：它已经把数字/地名/机构/@/话题换成占位符，
    所以「换了数字换了称呼的同一段文案」也能落在同一簇。
    """
    from src import generator as G

    cut = time.time() - days * 86400
    rows = []
    for coll, key in (("hot_posts", "word"), ("posts", "topic")):
        q = {key: word, "$or": [{"ts": {"$gte": cut}}, {"when_ts": {"$gte": cut}}]}
        for r in db[coll].find(q).limit(limit):
            t = (r.get("text") or "").strip()
            if len(t) >= G.MIN_CHARS:
                rows.append({"uid": str(r.get("uid") or ""), "name": r.get("name") or "",
                             "text": t, "t": r.get("when_ts") or r.get("ts") or 0,
                             "mid": r.get("mid") or r.get("id") or "",
                             "likes": r.get("likes") or 0,
                             "when": r.get("when")})
    if not rows:
        return {"word": word, "clusters": [], "n_posts": 0}

    # 齐发桶：每日账量的是这个（1 分钟窗口），案卷要把这一桶的人点出来
    bk: dict[int, list[dict]] = {}
    for r in rows:
        t = r.get("t") or 0
        if t:
            bk.setdefault(int(t) // 60, []).append(r)
    top_rows: list[dict] = []
    for v in bk.values():
        if len(v) > len(top_rows):          # 与每日账一致：按「这一分钟有几条」算
            top_rows = v

    cl = G.cluster(rows, min_uids=min_uids, key_time="t")
    cl.sort(key=lambda c: (-c["n_uids"], -len(c["posts"])))
    out = []
    for c in cl[:3]:
        ps = sorted(c["posts"], key=lambda p: p.get("t") or 0)
        gap = (ps[-1].get("t") or 0) - (ps[0].get("t") or 0) if ps else 0
        out.append({
            "bone": (c.get("sk") or "")[:90],
            "n_uids": c["n_uids"], "n_posts": len(ps),
            "gap_min": round(gap / 60.0, 1),
            "rows": [{"uid": p.get("uid"), "name": p.get("name"), "t": p.get("t"),
                      "mid": p.get("mid") or "",
                      "text": (p.get("text") or "")[:120], "link": _link(p)}
                     for p in ps[:MAX_ROWS]],
        })
    top_rows = sorted(top_rows, key=lambda p: p.get("t") or 0)
    burst = {
        "t": (top_rows[0].get("t") if top_rows else 0),
        "n_posts": len(top_rows),
        "n_uids": len({x.get("uid") for x in top_rows if x.get("uid")}),
        "rows": [{"uid": p.get("uid"), "name": p.get("name"), "t": p.get("t"),
                  "text": (p.get("text") or "")[:120], "link": _link(p)}
                 for p in top_rows[:MAX_ROWS]],
    }
    # 锚点必须与 buzz / claim 用同一条：统一问 `src.anchor.find()`（它会在
    # 「判定行的 seed / 本函数挑的最挤一分钟 / 转发行指向最多的原帖」三者之间按议题投票）。
    # 各自挑各自的，三张卡就永远对不齐（用户 2026-11-28：「看不出关联」）。
    _am = ""
    try:
        from src import anchor as AN
        _a = AN.find(db, word, "")
        _am = str((_a or {}).get("mid") or "")
        if _am:
            _hit = [p for p in rows if str(p.get("mid")) == _am]
            if _hit:                                     # 锚点在本议题样本里 → 用它那一分钟
                _t0 = _hit[0].get("t") or 0
                near = [p for p in rows if abs((p.get("t") or 0) - _t0) <= 60]
                if near:
                    burst["rows"] = [{"uid": p.get("uid"), "name": p.get("name"),
                                      "t": p.get("t"),
                                      "text": (p.get("text") or "")[:120],
                                      "link": _link(p)} for p in near[:MAX_ROWS]]
                    burst["n_posts"] = len(near)
                    burst["n_uids"] = len({x.get("uid") for x in near if x.get("uid")})
                    burst["t"] = _t0
    except Exception as e:                               # noqa: BLE001
        print("   锚点查询失败（用本函数自己挑的）：%s" % str(e)[:60])
        _safe.skip('case.py:121', e)
    if not _am and out and out[0]["rows"]:
        _am = next((r.get("mid") for r in [out[0]["rows"][0]] if r), "") or ""
    ev = {"word": word, "clusters": out, "burst": burst, "n_posts": len(rows),
          "rows": rows, "anchor_mid": _am}
    # 战役在 pick 里顺手算掉：帖已经在内存里，零请求。
    ev["camps"] = _camps(ev)
    return ev


def _camps(ev: dict) -> list[dict]:
    """把这一批帖聚成「战役」：每场 = 一套同稿文案 + 一批号。

    为什么要它：单场只能证明「这一分钟有人同步」；跨场才能回答
    「这是不是一门长期生意」—— 换号速度与同一份稿的复用都在这层看。
    代价：纯内存计算（帖已经在 ev 里），零请求。
    """
    try:
        from src import campaign as CP
        # campaign 用 fetched_at 分日，这里的行只有 t（= when_ts 或 ts）——不映射就会全落 01-01。
        rows = [dict(p, topic=ev.get("word"), fetched_at=p.get("t") or 0)
                for p in (ev.get("rows") or [])]
        if not rows:
            return []
        out = []
        for c in CP.build(rows, terms=None, min_posts=CP.MIN_POSTS):
            uids = {str(pp.get("uid") or "") for pp in c.posts if pp.get("uid")}
            out.append({"target": c.target, "sample": c.sample[:40],
                        "n_posts": c.n_posts, "n_uids": c.n_uids,
                        "first_day": c.days[0] if c.days else "",
                        "last_day": c.days[-1] if c.days else "",
                        "n_days": len(c.days), "span_days": c.span_days,
                        "verbatim_share": round(c.verbatim_share, 3),
                        "_uids": uids})
        out.sort(key=lambda x: (x["first_day"] or "", -x["n_posts"]))
        for i, it in enumerate(out):
            if i == 0:
                it["overlap_prev"] = None
            else:
                a, b = out[i - 1]["_uids"], it["_uids"]
                it["overlap_prev"] = round(len(a & b) / (len(a | b) or 1), 3)
        for it in out:
            it.pop("_uids", None)
        return out
    except Exception:                                   # noqa: BLE001
        return []


def verdict(ev: dict) -> tuple[str, str]:
    """档位与一句「这条链能支撑什么」。

    只在「同一分钟、多个号、同一段去实体化文案」同时成立时才升级；
    否则老实写「有模板、无调度」——那是两种完全不同的结论。
    """
    b = ev.get("burst") or {}
    if b.get("n_posts", 0) >= 6:
        return "case", "**同一分钟 %d 条、%d 个号**（%s）——分钟级同步是调度层最硬的那一条" % (
            b["n_posts"], b.get("n_uids", 0), _t(b.get("t")))
    cs = ev.get("clusters") or []
    if not cs:
        return "none", "没有成簇的同文（%d 条帖里找不到 3 个以上号发同一段）" % ev.get("n_posts", 0)
    # 不取「号最多」那个簇，取「挤得最紧」的那一簇：一个 9 号/16 小时的老帖簇
    # 说明不了调度，反而会把 6 号/27 分钟的簇盖住（第一版就错在这里）。
    tight = [c for c in cs if c.get("gap_min") is not None and c["gap_min"] <= 60]
    top = max(tight, key=lambda c: c["n_uids"]) if tight else cs[0]
    # 判「链」看两样：同一段文案的号数，以及这批人挤在多长时间里。
    # 不要求挤在同一分钟——真实投放也常有 5~30 分钟的滚动发送（号要登录、要换 IP），
    # 一分钟阈值会把这类漏掉，而 1 小时之外基本就是自然扩散了。
    if top["n_uids"] >= 6 and top["gap_min"] <= 60:
        return "case", "**%d 个号在 %.1f 分钟内发了同一段去实体化文案**（换了数字/称呼也照样一致）" % (
            top["n_uids"], top["gap_min"])
    if top["n_uids"] >= 3:
        return "weak", "%d 个号发同一段，但时间跨度 %.0f 分钟——同步性不足以说明调度" % (
            top["n_uids"], top["gap_min"])
    return "none", "同文簇不足 3 个号"


def render(ev: dict, verdict_txt: str, rows_for_contrast=None) -> str:
    L = []
    A = L.append
    A("## 0. 这条链是什么")
    A("")
    A("- %s" % verdict_txt)
    A("- 取材：`%s` 近窗 %d 条帖里，聚出 %d 个同文簇"
      % (ev.get("word"), ev.get("n_posts", 0), len(ev.get("clusters") or [])))
    A("")
    if rows_for_contrast:
        try:
            A(CT.section(ev.get("word") or "", rows_for_contrast, vet=0))
        except Exception as e:                         # noqa: BLE001
            A("> 对照段跳过：%s" % e)
            A("")
            _safe.skip('case.py:211', e)

    b = ev.get("burst") or {}
    if b.get("rows"):
        A("## 1. 齐发那一分钟（%s，%d 条 / %d 个号）"
          % (_t(b.get("t")), b.get("n_posts", 0), b.get("n_uids", 0)))
        A("")
        A("| 时间 | 账号 | uid | 原文（截断） | 链接 |")
        A("|---|---|---|---|---|")
        for r in b["rows"]:
            A("| %s | %s | %s | %s | %s |"
              % (_t(r["t"]), (r.get("name") or "—")[:14], r["uid"],
                 (r.get("text") or "").replace("|", "/")[:40], r.get("link") or "—"))
        A("")

    A("## 1.5 同文簇（换了数字/称呼仍然是同一段）")
    A("")
    for i, c in enumerate(ev.get("clusters") or [], 1):
        A("### 簇 %d · %d 个号 · %d 帖 · 跨度 %.1f 分钟" % (i, c["n_uids"], c["n_posts"], c["gap_min"]))
        A("")
        A("共同骨架：`%s`" % c["bone"].replace("\n", " "))
        A("")
        A("| 时间 | 账号 | uid | 原文（截断） | 链接 |")
        A("|---|---|---|---|---|")
        for r in c["rows"]:
            A("| %s | %s | %s | %s | %s |"
              % (_t(r["t"]), (r.get("name") or "—")[:14], r["uid"],
                 (r.get("text") or "").replace("|", "/")[:40], r.get("link") or "—"))
        A("")

    camps = ev.get("camps") or []
    A("## 1.6 战役（这是这个议题的第几批）")
    A("")
    if not camps:
        A("近窗这批帖聚不出第二场战役 —— 没有跨批次可讲，只有这一次同步。")
        A("")
    else:
        A("近窗聚出 **%d 场**（每场 = 一套同稿文案 + 一批号）。" % len(camps))
        A("")
        A("| # | 首次 | 末次 | 号 | 帖 | 天数 | 与上一场重合 | 代表句 |")
        A("|---|---|---|---|---|---|---|---|")
        for i, it in enumerate(camps[:20], 1):
            ov = it.get("overlap_prev")
            ovs = "—" if ov is None else "%.0f%%" % (100 * float(ov))
            A("| %d | %s | %s | %d | %d | %d | %s | %s |"
              % (i, it.get("first_day") or "?", it.get("last_day") or "?",
                 it["n_uids"], it["n_posts"], it["n_days"], ovs,
                 (it.get("sample") or "").replace("|", "/")[:26]))
        A("")
        if len(camps) > 20:
            A("（只列前 20 场，共 %d 场）" % len(camps))
            A("")
        # 同一份稿跨场复用 = 文案工厂的直接证据
        try:
            from src import generator as G
            by = {}
            for it in camps:
                sk = G.skeleton(it.get("sample") or "")
                if sk:
                    by.setdefault(sk, []).append(it)
            multi = sorted([(k, v) for k, v in by.items() if len(v) >= 2],
                           key=lambda kv: -len(kv[1]))
            if multi:
                A("**同一份稿出现在多场里**（换号换不掉模板，这才叫文案工厂）：")
                A("")
                for k, v in multi[:3]:
                    A("- %d 场：%s ~ %s · 共 %d 个号 · 骨架 `%s`"
                      % (len(v), v[0].get("first_day") or "?", v[-1].get("first_day") or "?",
                         sum(int(x["n_uids"]) for x in v), k[:60]))
                A("")
            else:
                A("**没有**同一份稿跨场复用：每场的文案各写各的，重复只发生在同一场内部。")
                A("")
        except Exception as e:                          # noqa: BLE001
            A("> 骨架复用统计跳过：%s" % e)
            A("")
            _safe.skip('case.py:286', e)

    cm = ev.get("comments") or {}
    A("## 1.7 评论区（这批号发出去之后，谁在看）")
    A("")
    if not cm:
        A("**没采到**。评论区要按帖抓（`scripts/comment_probe.py`），"
          "这个议题的帖不在它的候选里。补法：`bash mongo.sh cmt <mid>` 后重出这张卡。")
    elif not cm.get("n"):
        A("**抓了，0 条**（`comments_web` 首页空）—— 原帖本身没人评论。"
          "带「券 / 返利」的带货帖常见这种情况：发出去就是为了被搜索命中，不指望互动。")
    else:
        A("抓了 **%d** 条评论 / **%d** 个账号（首页），原帖共 %d 条评论。"
          % (cm.get("n", 0), cm.get("n_uids", 0), cm.get("post_comments", 0) or 0))
        A("")
        A("| 维度 | 读数 |")
        A("|---|---|")
        A("| 零赞评论占比 | %d%% |" % round(100 * float(cm.get("zero_like_share") or 0)))
        fm = cm.get("fans_median")
        A("| 评论者粉丝中位 | %s |" % ("—" if fm is None else fm))
        A("| 控评组（同句 ≥3 号 / 10 分钟内） | %d 组 |" % (cm.get("n_dup") or 0))
        for g in (cm.get("dup_groups") or [])[:3]:
            A("")
            A("- `%s` · %s 个号 · 跨度 %s 秒"
              % ((g.get("text") or "")[:40], g.get("n"), g.get("span")))
        A("")
        A("> 评论层回答「有没有人接话」；**零赞 100% 通常说明没人看**，不是有人在控评。")
    A("")

    ppl = ev.get("people") or {}
    A("## 1.8 批次号的账号画像（逐个核验，不抽样）")
    A("")
    if not ppl or not ppl.get("n"):
        A("没核到（0 / %d 个号）—— 主页接口被限或这批号已注销。"
          % (ppl.get("n_total") or 0))
    else:
        for ln in PP.lines(ppl):
            A(ln)
        rows_p = ppl.get("rows") or []
        if rows_p:
            A("")
            A("| 账号 | uid | 性别 | 年龄 | 属地 | 注册日 | 粉丝 |")
            A("|---|---|---|---|---|---|---|")
            for r in rows_p:
                A("| %s | %s | %s | %s | %s | %s | %s |"
                  % ((r.get("name") or "?")[:14], r.get("uid"),
                     {"m": "男", "f": "女"}.get(r.get("gender"), "?"),
                     r.get("age") if r.get("age") is not None else "未填",
                     r.get("ip") or "—", r.get("reg_day") or "—",
                     r.get("fans") if r.get("fans") is not None else "—"))
    A("")

    A("## 2. 怎么读这张卡")
    A("")
    A("- 「同一段去实体化文案」= 数字、地名、机构、@、话题都换成占位符之后仍然一致。"
      "换号换不掉模板，这是生成器层唯一的硬证据。")
    A("- 「跨度几分钟」= 首尾两条的时间差。真网友自发转发通常按小时散开；分钟级齐发才像调度。")
    A("- 这张卡**不判真伪、不判动机**：它只把「谁、几点、说了什么、点开在哪」摆出来。"
      "档位在每日账里（`bash mongo.sh ledger`），结论要你自己下。")
    A("")
    A("## 3. 它可能错在哪")
    A("")
    A("- 通稿分发（媒体、政务号）天然满足「同一段话」——所以 §0 的对照段必须先看媒体占比。")
    A("- 采样只有近窗 %d 条，完全可能漏掉更早的源头；「可及最早」不等于「首发」。"
      % ev.get("n_posts", 0))
    A("- 同一段文案也可能来自「同一个帖子被多次搬运」，链接指向的是各自的帖，不是原帖。")
    A("")
    A("---")
    A("")
    A("*案卷由 `bash mongo.sh case <词条>` 生成；每日账见 `article/ledger/<日期>.md`。*")
    return "\n".join(L) + "\n"
