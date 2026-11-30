"""舆情序列：把「这一格时间窗新出现了什么」和「它比过去的同一格高多少」算出来。

为什么单独一条线，而不是继续往 `obs` 里加字段
------------------------------------------------
`obs` 是**一轮检测的横截面**：它取 400 条窗口算 `n_posts`，回答「这个议题现在长什么样」，
那个数字只增不减。这里回答的是另一个问题：「**这半小时**新出现多少帖、多少新号」，
分母是时间窗，可增可减。两者混在一张表里，看图的人会把「窗口变大」读成「舆情变热」——
这正是第二篇知乎文章里那个「时间趋势」面板最容易骗人的地方。

时间基准用 `fetched_at`（第一次抓到的时刻），不是 `when`（原帖发布时刻）
------------------------------------------------
采集是按轮扫的：一条三天前发的帖，可能今天才第一次被搜到。按 `when` 分桶，今天的桶里
会突然冒出 200 条三天前的帖——那是**补采**，不是舆情。按 `fetched_at` 分桶，桶里的每一条
都是「这一刻之前我不知道它的存在」。代价是漏采一轮，那一格就是空的，所以 `gap` 检测
（`GAP_MIN`）必须开着，否则「采集断了」会被读成「舆情凉了」。

基线为什么要分「同格」和「全局」两档
------------------------------------------------
舆情有极强的日内节律：早上 8 点和凌晨 3 点差一个数量级。所以优先拿**过去 N 天的同一格**
（同一小时同一分钟）当基线。但我们这套系统才跑几天，很多格子历史上只有 1~2 个点，
样本不足时退回「该议题过去所有格子」当基线，并在 `base` 里注明——读者能立刻看出
这条 z 值的可信度，而不是把两类 z 混着比。

为什么用中位数/MAD 而不是均值/标准差
------------------------------------------------
舆情计数是重尾的：一个议题一天里 95% 的格子是个位数，偶尔一格 300。均值会被那一格拉走，
标准差直接爆掉，于是「真的异常」那一刻 z 只有 1.2。中位数/MAD 抗这个，而且当 MAD=0
（大部分格子都是 0 或同一个值）时退回泊松近似 sqrt(中位数+1)，不会除零。
"""

from __future__ import annotations

import os
import time
from datetime import datetime, timedelta, timezone
from statistics import median

from src.mongo_store import parse_when
from src import safe

CST = timezone(timedelta(hours=8))

# 桶宽。30 分钟是折中：议题一轮采集约 20~30 分钟，桶宽小于它会出现
# 「一格有帖、下一格空」的锯齿；大于它又会把两个不同的爆点并成一格。
BUCKET_MIN = int(os.environ.get("OPINION_BUCKET_MIN", "30"))
# 回看多少天做基线
BASE_DAYS = int(os.environ.get("OPINION_BASE_DAYS", "7"))
# 同格历史至少几个点才敢用「同格基线」，否则退回全局
MIN_SLOT_HISTORY = int(os.environ.get("OPINION_MIN_SLOT", "3"))
# 全局基线至少几个点
MIN_GLOBAL_HISTORY = int(os.environ.get("OPINION_MIN_GLOBAL", "5"))
# 报警阈值（|z|）
Z_THR = float(os.environ.get("OPINION_Z_THR", "2.5"))
# 相邻两格间隔超过这么多分钟，就认为中间采集断过，不做报警
GAP_MIN = float(os.environ.get("OPINION_GAP_MIN", "90"))
# 历史中位数 <1（即多数格子是 0 帖）时才判「没基线」：
# 分母趋零时 z 只是除法的幻觉（实测 月经 19:00 17 帖 / 历史中位 0.5 → z=20.9）。
# 取 1 而不是 2：中位 1 帖/格的议题真涨到 40 帖，那是真信号，不能一并压掉。
# 历史中位帖数低于这个值时不给 z（判 base="thin"）。
# 为什么是 3 不是 1：11-21/22 那两天每格中位只有 2 帖，实时通道上线后单格常态涨到 4~12 帖，
# 用「中位 1、MAD=0 → 泊松 sqrt(1+x)」当分母会把日常每格都算成 /z=6，实测近 2 天 553 格里
# 报警 89 格（16.1%）——全亮等于全瞎。取 3 后同一批数据只剩下 12 格（2.2%）。
MIN_BASE_MEDIAN = float(os.environ.get("OPINION_MIN_BASE", "3"))
# 格内帖数少于它不报警：3 条帖的「翻三倍」是噪声
MIN_POSTS = int(os.environ.get("OPINION_MIN_POSTS", "3"))
# 断档后第一次采集的门槛更高：那个格子里很可能是「积压的老帖一次收进来」，
# 8 条以下就当成补采，不报。-- 这个值调低等于让补采冒充舆情暴涨。
GAP_MIN_POSTS = int(os.environ.get("OPINION_GAP_MIN_POSTS", "8"))
# 一格内「发布 24 小时后才被我们抓到」的帖占到这个比例，就认为这一格是补采
BACKFILL_SHARE = float(os.environ.get("OPINION_BACKFILL_SHARE", "0.5"))

# 参与 z 计算的指标：(字段名, 中文名)
Z_FIELDS = (
    ("n_posts", "帖量"),
    ("n_uids", "账号"),
    ("n_new_uids", "新号"),
)


def bucket_of(ts: float, bucket_min: int = BUCKET_MIN) -> datetime:
    """把时间戳对齐到桶边界（CST）。17:47 → 17:30。"""
    dt = datetime.fromtimestamp(float(ts), CST)
    m = (dt.minute // bucket_min) * bucket_min
    return dt.replace(minute=m, second=0, microsecond=0)


def _median(vs: list[float]) -> float:
    return float(median(vs)) if vs else 0.0


def _robust(x: float, hist: list[float]) -> tuple[float, float]:
    """返回 (z, 尺度)。中位数/MAD；MAD=0 时退回泊松近似。"""
    if not hist:
        return 0.0, 0.0
    med = _median(hist)
    mad = _median([abs(v - med) for v in hist])
    scale = 1.4826 * mad
    if scale <= 1e-9:
        # 大部分格子相同（常见：全 0 或全 1）。用泊松的 sqrt(μ+1) 当尺度，
        # 这样「基线 0 → 出现 3 条」给出 z≈3，而不是除零或 0。
        scale = (med + 1.0) ** 0.5
    return (x - med) / scale, scale


def activity(store, days: int = BASE_DAYS,
             bucket_min: int = BUCKET_MIN) -> list[datetime]:
    """全库（不分议题）有过入库的桶，按时间升序。

    为什么需要它：`gap` 想回答的是「**采集断了**」还是「**这个议题这半小时没人发**」。
    只看同一议题的相邻两格分不清这两件事——议题 A 的格子隔了 3 小时，
    可能是采集停了 3 小时，也可能是采集一直在跑、只是 A 没新帖。
    取全库活动当基准：全库在这段里没有任何入库，才算断档。
    """
    since = time.time() - days * 86400
    out: set[datetime] = set()
    try:
        cur = store.posts.find({"fetched_at": {"$gte": since}},
                               {"_id": 0, "fetched_at": 1})
        for d in cur:
            ts = d.get("fetched_at")
            if ts:
                out.add(bucket_of(float(ts), bucket_min))
    except Exception:                                  # noqa: BLE001
        return []
    return sorted(out)


def sentiment_map(db, topic: str, since_day: str = "00000000") -> dict[str, int]:
    """`{mid: -1|0|1}`，来自 `whistle.<日>` 的 attitude 逐帖行。

    只取「贬多于褒」「褒多于贬」「持平」三档：weibo 上一条帖常常同时骂 A 夸 B，
    算净分（pos−neg）会把互相抵消的两种极端情绪抹成 0，那正好是「争议最大」的信号。
    所以这里用比较而不是求和，并在序列里分别存 neg_share / pos_share。
    """
    out: dict[str, int] = {}
    try:
        names = [n for n in db.list_collection_names() if n.isdigit()]
    except Exception:                                  # noqa: BLE001
        return out
    for name in sorted(names):
        if name < since_day:
            continue
        try:
            rows = db[name].find(
                {"module": "attitude", "topic": topic},
                {"mid": 1, "detail": 1, "_id": 0},
            )
        except Exception as e:
            safe.skip(__file__, e)
            continue
        for r in rows:
            items = ((r.get("detail") or {}).get("items") or [])
            neg = sum(1 for i in items if i.get("p") == "neg")
            pos = sum(1 for i in items if i.get("p") == "pos")
            if not neg and not pos:
                continue
            out[str(r.get("mid") or "")] = -1 if neg > pos else (1 if pos > neg else 0)
    return out


def collect(store, topic: str, days: int = BASE_DAYS,
            bucket_min: int = BUCKET_MIN,
            with_sentiment: bool = True) -> list[dict]:
    """算出该议题的逐桶序列（不落库）。"""
    now = time.time()
    since = now - days * 86400
    proj = {"_id": 0, "mid": 1, "uid": 1, "fetched_at": 1, "followers": 1,
            "verified_type": 1, "likes": 1, "reposts": 1, "comments": 1,
            "dup_n": 1, "img_kind": 1, "abstract_hit": 1, "src": 1,
            "text": 1, "when": 1}

    # 新面孔要的是「这个号在这个议题下第一次出现是什么时候」，
    # 所以不能被 `since` 截断——上周就出现过的号，今天不该算新号。
    first_seen: dict[str, float] = {}
    for d in store.posts.find({"topic": topic}, {"_id": 0, "uid": 1, "fetched_at": 1}):
        u = str(d.get("uid") or "")
        if not u:
            continue
        ts = float(d.get("fetched_at") or 0)
        if ts and (u not in first_seen or ts < first_seen[u]):
            first_seen[u] = ts

    rows = list(store.posts.find(
        {"topic": topic, "fetched_at": {"$gte": since}}, proj))
    senti = {}
    if with_sentiment:
        senti = sentiment_map(store.db, topic,
                              datetime.fromtimestamp(since, CST).strftime("%Y%m%d"))

    # 发布时刻解析一次，后面两个口径都要用：
    #   fetched_at → 「我们什么时候知道的」（采集节奏）
    #   when       → 「它什么时候真的发的」（舆情节奏）
    # 两个都要，缺一个就会把「补采」读成「暴涨」。
    for r in rows:
        w = parse_when(r.get("when") or "")
        r["_wts"] = w.timestamp() if w else 0.0

    buckets: dict[datetime, list[dict]] = {}
    for r in rows:
        ts = r.get("fetched_at")
        if not ts:
            continue
        buckets.setdefault(bucket_of(float(ts), bucket_min), []).append(r)

    out: list[dict] = []
    for at in sorted(buckets):
        ps = buckets[at]
        uids = [str(p.get("uid") or "") for p in ps if p.get("uid")]
        uniq = set(uids)
        new = [u for u in uniq if first_seen.get(u, 0) >= at.timestamp()]
        fol = sorted(int(p.get("followers") or 0) for p in ps)
        # 赞只有原帖有，转发链碎片一律是 0；把 0 也算进中位数会让
        # 「全议题赞中位=0」变成常态，读起来像数据坏了。只对赞>0 的取中位。
        lks = sorted(int(p.get("likes") or 0) for p in ps)
        lk_pos = [x for x in lks if x > 0]
        # 同文：把正文前 60 字当指纹，同格内重复出现就算复读。
        # 不用 dup_n（那是 post_stats 上的字段，posts 里根本没有，
        # 之前算出来恒为 0%，等于白占一列）。
        fp: dict[str, int] = {}
        for p in ps:
            t = (p.get("text") or "").strip()[:60]
            if len(t) >= 8:
                fp[t] = fp.get(t, 0) + 1
        n_dup = sum(1 for p in ps
                    if fp.get((p.get("text") or "").strip()[:60], 0) > 1)
        # 补采比例：这一格里有多少帖是「发布超过 24 小时之后才被我们抓到」的。
        # 采集断过再恢复、或临时回填历史时，这一格会塞满老帖，
        # 按新增算就是一次凭空的暴涨 —— 得单独标出来。
        n_stale = 0
        for p in ps:
            w = parse_when(p.get("when") or "")
            if w is None:
                continue
            if float(p.get("fetched_at") or 0) - w.timestamp() > 86400:
                n_stale += 1
        ser = sorted(senti.get(str(p.get("mid") or ""), 0) for p in ps
                     if str(p.get("mid") or "") in senti)
        # 真新帖：发布时刻落在这个桶里的帖（跨天补采的老帖不计）
        t0 = at.timestamp()
        t1 = t0 + bucket_min * 60
        fresh = [p for p in ps if t0 <= float(p.get("_wts") or 0) < t1]
        point = {
            "bucket_at": at,
            "n_fresh": len(fresh),
            "n_fresh_uids": len({str(p.get("uid") or "") for p in fresh
                                 if p.get("uid")}),
            "n_posts": len(ps),
            "n_uids": len(uniq),
            "n_new_uids": len(new),
            "new_face_ratio": round(len(new) / max(1, len(uniq)), 3),
            "posts_per_uid": round(len(ps) / max(1, len(uniq)), 3),
            "followers_median": int(_median([float(x) for x in fol])),
            "likes_median": int(_median([float(x) for x in lk_pos])) if lk_pos else None,
            "likes_n": len(lk_pos),
            "likes_sum": int(sum(lks)),
            # 同文：同格内正文前 60 字完全相同的占比（复读/刷屏的代理指标）
            "dup_share": round(n_dup / max(1, len(ps)), 3),
            "stale_share": round(n_stale / max(1, len(ps)), 3),
            "shot_share": round(sum(1 for p in ps if p.get("img_kind") == "截图")
                                / max(1, len(ps)), 3),
            "abstract_share": round(sum(1 for p in ps if p.get("abstract_hit"))
                                    / max(1, len(ps)), 3),
            "n_senti": len(ser),
            "neg_share": round(sum(1 for s in ser if s < 0) / max(1, len(ser)), 3) if ser else None,
            "pos_share": round(sum(1 for s in ser if s > 0) / max(1, len(ser)), 3) if ser else None,
        }
        out.append(point)

    _attach_z(out, bucket_min, act=activity(store, days, bucket_min))
    return out


def _attach_z(points: list[dict], bucket_min: int = BUCKET_MIN,
              act: list[datetime] | None = None) -> None:
    """给每个点算 z。就地改写，不返回新列表。"""
    if not points:
        return
    # 同格索引：slot → [(date, value)]
    slots: dict[tuple[int, int], dict[str, list[tuple[object, float]]]] = {}
    for p in points:
        slot = (p["bucket_at"].hour, p["bucket_at"].minute)
        d = slots.setdefault(slot, {f: [] for f, _ in Z_FIELDS})
        for f, _ in Z_FIELDS:
            d[f].append((p["bucket_at"].date(), float(p.get(f) or 0)))

    prev_at = None
    for p in points:
        at = p["bucket_at"]
        slot = (at.hour, at.minute)
        today = at.date()
        # 全局历史：今天之前的所有格子（含别的时段）
        hist_all = {f: [float(q.get(f) or 0) for q in points
                        if q["bucket_at"].date() < today]
                    for f, _ in Z_FIELDS}
        p["z"] = {}
        p["base"] = {}
        for f, _ in Z_FIELDS:
            hist_slot = [v for (d, v) in slots[slot][f] if d < today]
            if len(hist_slot) >= MIN_SLOT_HISTORY:
                hist, kind = hist_slot, "slot"
            elif len(hist_all[f]) >= MIN_GLOBAL_HISTORY:
                hist, kind = hist_all[f], "global"
            else:
                p["z"][f] = None
                p["base"][f] = "none"
                continue
            # 基线本身近乎 0 时，z 只是分母效应（实测 17 帖 / 历史中位 0.5 → z=20.9）。
            # 这种情况不给 z，改标 base="thin"：告警读「没基线」比读「涨了 20 倍」诚实。
            if _median(hist) < MIN_BASE_MEDIAN:
                p["z"][f] = None
                p["base"][f] = "thin"
                continue
            z, _scale = _robust(float(p.get(f) or 0), hist)
            p["z"][f] = round(z, 2)
            p["base"][f] = kind

        gap = (at - prev_at).total_seconds() / 60.0 if prev_at else None
        p["gap_min"] = round(gap, 1) if gap is not None else None
        if gap is None:
            p["gap"] = False
        elif gap > GAP_MIN:
            # 间隔够长，再看这段时间全库有没有入库：有 = 采集在跑、这议题没新帖
            # （不算断档）；没有 = 采集停了（算断档，别把停工读成舆情凉了）。
            mid = [b for b in (act or []) if prev_at < b < at]
            p["gap"] = not mid
        else:
            p["gap"] = False
        prev_at = at

        zs = [abs(v) for v in p["z"].values() if v is not None]
        peak = max(zs) if zs else 0.0
        p["z_peak"] = round(peak, 2)
        # 三条同时不成立才不报警：采集断过（gap）、格子太小（<MIN_POSTS）、
        # 幅度不够（<Z_THR）。第一格没有「上一格」，gap 记 None 不算断。
        # 断档后第一次采集：可能只是「把积压的老帖一次收进来」，不是舆情真的涨。
        # 直接压掉会把信号全丢（我们的采集节奏本来就稀疏），所以放行但抬高门槛
        # （GAP_MIN_POSTS 条 + z 更高），并在结论里标出来让人自己判断。
        # 补采：这一格里 >24 小时前发布的老帖占一半以上 → 数字涨的是「我们知道得晚」，
        # 不是「舆情在涨」。和断档同等对待：要过 GAP_MIN_POSTS 才报，并单独标记。
        p["backfill"] = bool(float(p.get("stale_share") or 0) >= BACKFILL_SHARE)
        big = p["n_posts"] >= GAP_MIN_POSTS
        p["after_gap"] = bool(p["gap"] and peak >= Z_THR and big)
        p["after_backfill"] = bool(p["backfill"] and not p["gap"]
                                   and peak >= Z_THR and big)
        p["alarm"] = bool(peak >= Z_THR and p["n_posts"] >= MIN_POSTS
                          and not p["gap"] and not p["backfill"])             or p["after_gap"] or p["after_backfill"]


def write(store, topics: list[str], days: int = 2,
          bucket_min: int = BUCKET_MIN) -> list[dict]:
    """把最近 `days` 天的桶落进 `monitor.opinion`，返回**这一轮新出现的报警**。

    为什么每轮都写一遍而不是只写当前格：采集是「一轮扫一批」，同一格会被多轮喂到。
    上一轮算出 12 条、这一轮变成 40 条，那是一个连续的过程，桶里的数字该跟着变。
    但时序集合改不了已有文档（只能按 metaField 删），所以**已有的桶跳过**——
    宁可少更新一格，也不要在库里留下「同一格两个值」让人分不清哪个算数。
    """
    since = datetime.now(CST) - timedelta(days=days)
    out: list[dict] = []
    for t in topics:
        try:
            pts = collect(store, t, days=days, bucket_min=bucket_min)
            have = store.opinion_buckets(t, since)
        except Exception as e:
            safe.skip(__file__, e)
            continue
        for p in pts:
            if p["bucket_at"] in have:
                continue
            try:
                store.add_opinion(t, p)
            except Exception as e:
                safe.skip(__file__, e)
                continue
            if p["alarm"]:
                out.append({"topic": t, "at": p["bucket_at"],
                            "n_posts": p["n_posts"], "n_uids": p["n_uids"],
                            "z": p["z"], "z_peak": p["z_peak"]})
    return out


def summarize(points: list[dict], topic: str = "") -> dict:
    """给一个议题的序列做个小结：最热的一格、最异常的一格、当前水位。"""
    if not points:
        return {"topic": topic, "n": 0}
    hot = max(points, key=lambda p: p["n_posts"])
    odd = max(points, key=lambda p: p["z_peak"])
    last = points[-1]
    day_ago = points[-1]["bucket_at"] - timedelta(hours=24)
    recent = [p for p in points if p["bucket_at"] >= day_ago]
    return {
        "topic": topic,
        "n": len(points),
        "n_24h": len(recent),
        "alarms": sum(1 for p in points if p["alarm"]),
        "hot": {"at": hot["bucket_at"].strftime("%m-%d %H:%M"), "n_posts": hot["n_posts"]},
        "odd": {"at": odd["bucket_at"].strftime("%m-%d %H:%M"), "z": odd["z_peak"],
                "n_posts": odd["n_posts"]},
        "last": {"at": last["bucket_at"].strftime("%m-%d %H:%M"),
                 "n_posts": last["n_posts"], "z": last["z_peak"]},
        "pending": [p for p in points if p["alarm"]][-5:],
    }
