"""事件级协同度分位（2026-12-10）。

## 为什么是「分位」而不是「阈值」

`src/det_spam.py` 的六信号用的是**绝对阈值**（同稿 ≥N 帖、低粉占比 ≥X%）。
2026-12-01 事件级验收 22% —— 根因不是判据错，是**绝对阈值没有基线**：
一次 20 帖的小事件和一次 400 帖的媒体事件，用同一条线去卡，必然一边误报一边漏报。

流行病学判「爆发」用的是**超额发病**（实测 / 期望值），信用卡反欺诈判的是
**风险分 + 复核成本**，交易所查幌骗（spoofing）看的是**订单簿形态**而不是账户身份。
三者共同点：拿**同类对象的分布**当尺子，而不是拍一个数。

所以这里做三件事：
1. 单位 = **词条 × 天**（`hot_posts` 里同一个 `word` 在同一天的全部帖）；
2. 两个形态量：`copy_share`（最大同稿簇 / 帖数）、`burst_share`（最高 10 分钟 / 帖数）；
3. 按**量级分桶**算同期分布，输出分位（P50/P75/P90/P95）与本次分位。

## 它回答什么、不回答什么

- 回答：「这件事的形态，在同量级事件里算不算异常」，附原始数（簇大小/峰值/分母）。
- 不回答：「有没有人操纵」。形态异常有正当解释（官媒齐发、艺人物料同步释出、
  突发事件媒体集体跟进）—— 卡上必须并列这些解释，读者自己判。
- 分位只说明「相对同期同类」，不是概率，更不是证据等级。

## 局限（写在代码里，免得以后当成 bug 追）

- `hot_posts` 是按**词条**抓的，同一件事被切成几十条词条时，每条词条分母都很小；
  真正的「事件级」要等 `monitor.event_ids` 覆盖够了才能直接按 `event_id` 聚合。
- 分桶边界是经验值（4/20/50/150），换语料要重算分布。
"""

from __future__ import annotations

import time
from collections import defaultdict

MIN_POSTS = 4                 # 少于 4 帖不给分位（分母太小，一个簇就能刷到 1.0）
BUCKETS = ((4, 19), (20, 49), (50, 149), (150, 10 ** 9))
BUCKET_NAMES = ("4~19", "20~49", "50~149", "150+")
BURST_MIN = 10.0              # 峰值窗口：10 分钟
FORCE_MIN_POSTS = 20          # 当天桶小于这个数就换该词条最大的一天算分位
MIN_RATE_POSTS = 10           # 少于 10 帖不给「帖/小时」（中位数不稳）
RATE_MIN_SPAN_S = 1800.0      # 跨度 <30 分钟时「帖/小时」是抓取形状，不是事件形状
DAY = 86400.0


def _coll(db, name: str):
    """拿集合句柄。`MongoStore` 不能下标（本仓库踩过多次），R4 统一走一处。"""
    cl = getattr(db, "client", None)
    if cl is not None:
        return cl["monitor"][name]
    if getattr(db, "name", None) == "monitor":
        return db[name]
    from src.mongo_store import as_db
    return as_db(db)["monitor"][name]


def _ts(row: dict) -> float:
    from src import times as T
    for fn in (T.pub_ts, T.seen_ts):
        try:
            v = fn(row)
            if v:
                return float(v)
        except Exception as e:  # noqa: BLE001
            from src.safe import skip
            skip(__file__, e)
    return 0.0


def _day_of(ts: float) -> str:
    """按**东八区**切天。库里时间戳是 epoch，`localtime` 在这台机器上是 +08，
    但不能假设别的机器一样，所以显式 +8 小时再用 `gmtime`（R11 显式时区）。"""
    return time.strftime("%Y%m%d", time.gmtime(float(ts) + 8 * 3600))


def metrics(rows: list[dict]) -> dict:
    """一条词条 × 一天的全部帖 → 形态量。`rows` 至少要有 text/uid/when_ts。"""
    n = len(rows or [])
    out = {"n_posts": n, "n_uids": 0, "copy_n": 0, "copy_share": 0.0,
           "peak_n": 0, "span_h": 0.0, "rate": None, "media_share": None}
    if not n:
        return out
    uids = {str(r.get("uid") or "") for r in rows if r.get("uid")}
    out["n_uids"] = len(uids)
    # ① 同稿簇：跨号复制同一份稿子（剥 //@ 转发链、去话题标签后比 5-gram）
    try:
        from src import cohort as CH
        groups = CH._dup_text_groups(rows)          # noqa: SLF001（唯一实现，R4）
        if groups:
            out["copy_n"] = int(groups[0].get("n_posts") or 0)
    except Exception as e:                          # noqa: BLE001
        from src.safe import skip
        skip(__file__, e)
    # ② 集中度：帖 / 小时，跨度取 **p10~p90**（不用 max-min）
    # 为什么不用「峰值帖 / 帖数」也不用 max-min 跨度：
    #  - 峰值占比：`hot_posts` 里一个词的帖常是一次请求捞回来的，发布时刻天然挤在
    #    十几分钟内 → 4~19 帖的单元中位数就是 100%，谁都异常，等于没尺子（实测）。
    #  - max-min 跨度：一条 2025 年的老帖就能把 3 小时的事件撑成 200 天，
    #    「均匀分布下应出现的峰值」随之塌成 0，算出 28~57 倍的假超额（实测两次）。
    # p10~p90 是箱线图同款口径：切掉两头各 10% 的离群，留下主体在什么时间窗里涌出来。
    ts = sorted(t for t in (_ts(r) for r in rows) if t > 0)
    if len(ts) >= 2:
        j, best = 0, 0
        for i in range(len(ts)):
            while ts[i] - ts[j] > BURST_MIN * 60:
                j += 1
            best = max(best, i - j + 1)
        out["peak_n"] = best
        lo = ts[int(0.10 * (len(ts) - 1))]
        hi = ts[int(0.90 * (len(ts) - 1))]
        # 跨度下限取窗口本身（10 分钟）：我们的分辨率就是 10 分钟，
        # 12 帖挤在 30 秒里和挤在 10 分钟里没有区别（实测会算出 1131 帖/小时）。
        span = max(BURST_MIN * 60, hi - lo)
        out["span_h"] = round(span / 3600.0, 2)
        # 跨度低于 30 分钟时「帖/小时」量的是**我们一次请求抓回来多少**，
        # 不是事件本身怎么涌出来（小桶中位 60 帖/小时就是地板效应）→ 不给数，说为什么。
        if span > 0 and len(ts) >= MIN_RATE_POSTS and span >= RATE_MIN_SPAN_S:
            out["rate"] = round(len(ts) / (span / 3600.0), 1)
        elif span > 0 and span < RATE_MIN_SPAN_S:
            out["rate_why"] = "这 %d 帖集中在 %.0f 分钟内，是我们一次请求抓回来的形状" % (len(ts), span / 60.0)
    # ③ 媒体占比：政务/媒体/机构号在这个词条里的比例（通稿形态的正当解释之一）
    # `account_kind.kind_of()` 只吃**名字**一个参数（曾经传 (uid, name) →
    # TypeError 被下面的空串兜住 → 全部算成 0%，卡上印「媒体 0%」而实际有媒体）。
    try:
        from src import account_kind as AK
        m, known = 0, 0
        for r in rows:
            nm = str(r.get("name") or "")
            if not nm:
                continue
            known += 1
            if AK.kind_of(nm) in ("gov", "media", "org"):
                m += 1
        out["media_share"] = (m / float(known)) if known else None
    except Exception as e:                          # noqa: BLE001
        from src.safe import skip
        skip(__file__, e)
    out["copy_share"] = out["copy_n"] / float(n)
    return out


def _bucket_of(n: int) -> str:
    for (lo, hi), nm in zip(BUCKETS, BUCKET_NAMES):
        if lo <= n <= hi:
            return nm
    return BUCKET_NAMES[-1]


def _pct(sorted_vals: list[float], v: float) -> float:
    """v 在分布里的分位（0~100）。空分布返回 -1（不可用，不是 0）。"""
    if not sorted_vals:
        return -1.0
    lo, hi = 0, len(sorted_vals)
    while lo < hi:                      # 第一个 > v 的位置
        mid = (lo + hi) // 2
        if sorted_vals[mid] <= v:
            lo = mid + 1
        else:
            hi = mid
    hi_ix = lo
    lo, hi = 0, len(sorted_vals)
    while lo < hi:                      # 第一个 >= v 的位置
        mid = (lo + hi) // 2
        if sorted_vals[mid] < v:
            lo = mid + 1
        else:
            hi = mid
    lo_ix = lo
    # 平局很多时（大面积 0% 同稿）取中点：全 0 的分布应给 P50，
    # 而不是「有 74% 的样本 ≤ 0」→ P74（2026-12-10 实卡发现的假高分）。
    return round(100.0 * (lo_ix + hi_ix) / 2.0 / len(sorted_vals), 1)


def units(db, days: float = 7.0, min_posts: int = MIN_POSTS,
          limit: int = 4000) -> list[dict]:
    """把 `hot_posts` 按 (词条, 天) 切桶，返回每个桶的形态量。"""
    cut = time.time() - float(days) * DAY
    rows = list(_coll(db, "hot_posts").find(
        {"ts": {"$gte": cut}},
        {"_id": 0, "word": 1, "text": 1, "uid": 1, "name": 1,
         "when_ts": 1, "ts": 1}).limit(400000))
    buckets: dict[tuple, list[dict]] = defaultdict(list)
    for r in rows:
        w = str(r.get("word") or "")
        t = _ts(r)
        if not w or not t:
            continue
        buckets[(w, _day_of(t))].append(r)
    out = []
    for (w, d), rs in buckets.items():
        if len(rs) < min_posts:
            continue
        m = metrics(rs)
        m["word"], m["day"] = w, d
        out.append(m)
    out.sort(key=lambda x: -x["n_posts"])
    return out[:limit]


def baseline(units_rows: list[dict]) -> dict:
    """按量级分桶，算 `copy_share` 与 `rate`（帖/小时）的分位表。

    两个量的可用样本数可能不同（`rate` 只在 ≥10 帖的单元上才有），
    所以每桶分别记 `n` / `n_rate`，卡上要印的是各自的分母。
    """
    per: dict[str, dict[str, list[float]]] = {}
    for u in units_rows:
        b = _bucket_of(int(u["n_posts"]))
        d = per.setdefault(b, {"copy": [], "rate": []})
        d["copy"].append(float(u["copy_share"]))
        r = u.get("rate")
        if r is not None:
            d["rate"].append(float(r))
        d.setdefault("ex", []).append(
            (float(u["copy_share"]), r if r is not None else -1.0, str(u.get("word") or "")))
    out = {}
    for b, d in per.items():
        c = sorted(d["copy"])
        s = sorted(d["rate"])
        out[b] = {
            "n": len(c),
            "n_rate": len(s),
            "copy_q": [round(_quant(c, q), 3) for q in (50, 75, 90, 95)],
            "rate_q": [round(_quant(s, q), 1) for q in (50, 75, 90, 95)] if s else None,
            # 排序数组保留下来给 `_pct()` 算分位；不参与渲染，不要塞进卡上
            "_copy": c, "_rate": s,
            # 参照系（2026-12-10 用户：「没有对比和参考系很难看懂」）：
            # 同量级里同稿占比最高的几个事件名，让读者知道「前 10% 长什么样」。
            "ex": [{"word": w, "copy_share": cs, "rate": rt}
                   for cs, rt, w in sorted(d.get("ex") or [], reverse=True)[:3]],
        }
    return out


def _quant(sorted_vals: list[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    i = int(round((q / 100.0) * (len(sorted_vals) - 1)))
    return sorted_vals[max(0, min(len(sorted_vals) - 1, i))]


def score(db, word: str, day: str = "", days: float = 7.0) -> dict:
    """某个词条（某天）在同量级事件里的分位。`day` 空 = 取该词最近一天。"""
    us = units(db, days=days)
    if not us:
        return {}
    mine = [u for u in us if u["word"] == word and (not day or u["day"] == day)]
    if not mine:
        return {}
    return _finish(me, baseline(us))


def _finish(me: dict, base: dict) -> dict:
    """把「本次形态」放进同量级分布里算分位（`score` 与 `score_cached` 共用一处，R4）。"""
    b = _bucket_of(int(me["n_posts"]))
    bb = base.get(b) or {}
    res = dict(me)
    res["bucket"] = b
    res["copy_pct"] = _pct(bb.get("_copy") or [], float(me["copy_share"]))
    rate = me.get("rate")
    res["rate_pct"] = (_pct(bb.get("_rate") or [], float(rate))
                       if rate is not None else -1.0)
    res["n_peers"] = len(bb.get("_copy") or [])
    res["n_peers_rate"] = len(bb.get("_rate") or [])
    res["peers_q"] = {"copy": bb.get("copy_q"), "rate": bb.get("rate_q")}
    res["peers_ex"] = bb.get("ex") or []
    vals = [v for v in (res["copy_pct"], res["rate_pct"]) if v >= 0]
    res["coord_pct"] = max(vals) if vals else -1.0
    res["basis"] = "word_day"
    # 平局很多的量（大面积 0% 同稿）只有分位说不清「它到底处在哪」→ 直接给三个计数。
    res["n_lt"] = res["n_eq"] = res["n_gt"] = None
    if vals:
        dom = "copy" if res["copy_pct"] >= res["rate_pct"] else "rate"
        dist = bb.get("_copy" if dom == "copy" else "_rate") or []
        cur = float(me["copy_share"] if dom == "copy" else (rate or 0.0))
        if dist:
            lt = sum(1 for v in dist if v < cur)
            eq = sum(1 for v in dist if v == cur)
            res["n_lt"], res["n_eq"], res["n_gt"] = lt, eq, len(dist) - lt - eq
    return res


# 基线整表在本进程内按小时缓存：`units()` 一次 15~25 秒（7 天 × 26 万行），
# 而一张卡只需要「这个词的分位」——每张卡重算一次分布是纯浪费（R13 等待要记账）。
_UNITS_CACHE: dict[tuple, list[dict]] = {}


def _cached_units(db, days: float, min_posts: int) -> list[dict]:
    key = (round(float(days), 2), int(min_posts), int(time.time() // 3600))
    if key not in _UNITS_CACHE:
        if len(_UNITS_CACHE) > 4:
            _UNITS_CACHE.clear()
        _UNITS_CACHE[key] = units(db, days=days, min_posts=min_posts)
    return _UNITS_CACHE[key]


def score_cached(db, word: str, day: str = "", days: float = 7.0) -> dict:
    """`score()` 的带缓存版（卡上用）。分布按小时复用，单词查询照旧精确。"""
    us = _cached_units(db, days, MIN_POSTS)
    if not us or not word:
        return {}
    mine = [u for u in us if u["word"] == word and (not day or u["day"] == day)]
    if not mine:
        return {}
    me = mine[0]
    # 当天那桶太小（<FORCE_MIN_POSTS）时分位没有意义（10 帖能算出 P57），
    # 改用该词条量最大的一天，并在卡上说明「换的是哪一天」——不静默换口径（R6）。
    if day and int(me.get("n_posts") or 0) < FORCE_MIN_POSTS:
        big = [u for u in us if u["word"] == word]
        if big:
            big.sort(key=lambda x: -int(x.get("n_posts") or 0))
            if int(big[0].get("n_posts") or 0) >= FORCE_MIN_POSTS:
                used, me = me, big[0]
                res = _finish(me, baseline(us))
                res["day_note"] = ("当天（%s）只有 %d 帖，分位改用 %s 的 %d 帖形态"
                                   % (used.get("day"), int(used.get("n_posts") or 0),
                                      me.get("day"), int(me.get("n_posts") or 0)))
                return res
    return _finish(me, baseline(us))


def _band(p: float) -> str:
    """P57 这种人话（用户 2026-12-10：「没有对比和参考系很难看懂」）。"""
    if p < 0:
        return ""
    if p < 25:
        return "**比同量级的大多数事件更平**（形态像一条散着发的日常帖）"
    if p < 75:
        return "**形态与同量级中位事件差不多**（既没有一拨号发同一份稿，也没有一小时内集中涌出）"
    if p < 90:
        return "**比同量级 3/4 的事件更集中**（值得看一眼同稿内容是不是任务稿、媒体是不是齐发）"
    return "**落在同量级前 10%**（这一档通常是真的有人在同一时间发同样的东西，或官媒齐发通稿）"


def line(res: dict) -> str:
    """卡上协同度段（buzz 用）。没有分位就说没有，不瞎编。

    2026-12-10 改版：只给一个 P57 加两行读法，读者无法判断「57 是高还是低」。
    现在改成「一张对照表 + 一句人话 + 同量级前 10% 的实例」，参照系必须与数字同屏。
    """
    if not res:
        return ""
    p = float(res.get("coord_pct") or -1)
    if p < 0:
        return ""
    q = res.get("peers_q") or {}
    cq = (q.get("copy") or []) + [0, 0, 0, 0]
    rq = q.get("rate") or None
    copy_share = float(res.get("copy_share") or 0)
    rate = res.get("rate")
    n_posts = int(res.get("n_posts") or 0)

    if rate is None:
        why = res.get("rate_why") or ("整个单元只有 %d 帖，中位数不稳" % n_posts)
        rate_cell = "不可测（%s）" % why
        rate_mid, rate_p90 = "—", "—"
    else:
        gap = 3600.0 / max(0.1, float(rate))
        rate_cell = ("**%.0f 帖/小时**（≈每 %s一条，主体集中在 %.1f 小时内）"
                     % (float(rate), ("%.0f 秒" % gap) if gap < 120 else ("%.0f 分钟" % (gap / 60.0)),
                        float(res.get("span_h") or 0)))
        rate_mid = "%.0f 帖/小时" % rq[0] if rq else "—"
        rate_p90 = "%.0f 帖/小时" % rq[2] if rq and len(rq) > 2 else "—"

    ex = res.get("peers_ex") or []
    _seen, _parts = set(), []
    for e in ex:
        w = str(e.get("word") or "")
        if not w or w in _seen:
            continue
        _seen.add(w)
        _parts.append("「%s」%d%%" % (w, round(100 * float(e.get("copy_share") or 0))))
    ex_txt = "、".join(_parts[:3]) or "（本次没有可比实例）"

    L = []
    lt, eq, gt = res.get("n_lt"), res.get("n_eq"), res.get("n_gt")
    if lt is None:
        tail = "比它更平的有 **%.0f%%**，更集中的有 **%.0f%%**" % (p, max(0.0, 100 - p))
    else:
        tail = ("比它更平 **%d** 个 · 与它持平 **%d** 个 · 比它更集中 **%d** 个"
                % (lt, eq, gt))
    L.append("> 协同度 **P%.0f** —— 同量级（%s 帖，同期共 %d 个事件）里，%s。"
             % (p, res.get("bucket") or "?", int(res.get("n_peers") or 0), tail))
    L.append("")
    L.append("| 看什么 | 这次 | 同量级中位 | 同量级前 10% | 这个量在回答什么 |")
    L.append("|---|---|---|---|---|")
    L.append("| 同稿最大簇 | **%d 帖（占 %.0f%%）** | %.0f%% | %.0f%% | 有没有一拨号在发同一份稿子 |"
             % (int(res.get("copy_n") or 0), 100 * copy_share, 100 * cq[0], 100 * cq[2]))
    L.append("| 集中度 | %s | %s | %s | 是一小时内涌出来，还是散了一整天 |"
             % (rate_cell, rate_mid, rate_p90))
    L.append("| 10 分钟峰值 | %d 帖 | — | — | 我们的采样分辨率就是 10 分钟，更细的看不到 |"
             % int(res.get("peak_n") or 0))
    L.append("| 媒体/政务占比 | %s | — | — | 通稿形态最常见的正当解释 |"
             % ("—（没抓到账号名）" if res.get("media_share") is None
                else "%.0f%%" % (100 * float(res["media_share"]))))
    L.append("")
    b = _band(p)
    if b:
        L.append("> 这一档的意思：%s。" % b)
    L.append("> 参照：同量级里同稿占比最高的三个事件是 %s —— 拿它当尺子，再看这次是 %d 帖。"
             % (ex_txt, int(res.get("copy_n") or 0)))
    L.append("> 读法：分位是**形态在同量级里的位置**，不是「有人操纵的概率」。"
             "官媒齐发、艺人物料同步释出、突发事件媒体集体跟进都会把这一项顶高 —— "
             "判它之前先看媒体占比与同稿内容是不是任务稿。")
    if res.get("day_note"):
        L.append("> 口径提醒：%s（同量级比较才有意义；当天样本见上一节）。" % res["day_note"])
    if res.get("day") and n_posts:
        L.append("> 口径：分母是 `hot_posts` 里「%s」在 **%s** 的全部 **%d 帖**（%d 个号），"
                 "**不是本卡的样本**——分位要跟同量级事件比，卡上那几十帖算不出量级。"
                 % (res.get("word") or "", res.get("day") or "", n_posts,
                    int(res.get("n_uids") or 0)))
    return chr(10).join(L)
