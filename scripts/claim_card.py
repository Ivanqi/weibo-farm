#!/usr/bin/env python
"""说法卡（claim card）：从一个说法出发，回答「谁在推、用哪些号、推什么」。

## 和其它三种卡的差别（这张要能替代前两张的证据部分）

| 卡 | 主键 | 边从哪来 | 能回答 |
|---|---|---|---|
| subject | 议题（采集标签） | 无 | 议题级别判据 |
| buzz | 热搜词 | 现抓 1~2 页转发 | 这一屏的人长什么样 |
| matrix | 同文簇 | 无 | 这段字被哪些号发过 |
| **claim** | **说法（4-gram 合并）** | **落库的转发边** | **谁先发、谁放大、分几层、谁被触达** |

转发边落 `monitor.diffusion_edges`（`seed_mid / uid / at / text`），幂等 upsert。
链抓不全会写在卡上（「没抓到底，首发时刻可能不是真首发」）——不完整必须可见。

## 用法

```bash
bash mongo.sh claim --word 男子杀妻抛尸后伪装好女婿10年 --seeds 3 --pages 12
bash mongo.sh claim --days 1 --seeds 2 --min-uids 8 --write
```
"""
from __future__ import annotations

import argparse
import re
import os
import sys
import time

from src.evidence import pipeline as PL
from src import signals as SG
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _client():
    from src.config import load
    from scripts import hot_probe as HP
    cli = HP._client(load())
    gj = getattr(getattr(cli, "s", None), "get_json", None) or cli.get_json
    return cli, gj


def load_posts(db, days: float, word: str | None) -> list[dict]:
    q: dict = {"ts": {"$gte": time.time() - days * 86400}}
    if word:
        q["word"] = word
    from src.mongo_store import parse_when
    coll = db["hot_posts"]
    # 说法卡原来只读 hot_posts（热搜帖）。议题线（posts）里的帖一个也看不见，
    # 于是「卫生巾带货水军」这种只存在于议题线的案子，说法卡永远说「没有满足条件的说法」。
    # 这里给一个回退：热搜里找不到词，就按议题名去 posts 取，把 topic 当 word 用。
    if word and coll.count_documents(q) == 0:
        # topic_rel=False = 「标签对、内容不对」（留学生只有 63.6% 相关）。
        # 不过滤的话，卫生巾的说法簇会聚出「路边撒尿的狗」这种完全跑题的第一名（2026-11-28 实测）。
        q2 = {"when_ts": {"$gte": time.time() - days * 86400}, "topic": word,
              "topic_rel": {"$ne": False}}
        if db["posts"].count_documents(q2):
            cur = db["posts"].find(
                q2, {"uid": 1, "name": 1, "text": 1, "mid": 1, "likes": 1, "comments": 1,
                     "reposts": 1, "followers": 1, "when": 1, "topic": 1, "_id": 0})
            out0, seen0 = [], set()
            for r in cur:
                k = (str(r.get("uid")), str(r.get("text"))[:60])
                if k in seen0:
                    continue
                seen0.add(k)
                r["word"] = r.get("topic") or word
                try:
                    dt = parse_when(str(r.get("when") or ""))
                    r["t_pub"] = dt.timestamp() if dt else 0.0
                except Exception:                               # noqa: BLE001
                    r["t_pub"] = 0.0
                out0.append(r)
            return out0
    cur = coll.find(q, {"uid": 1, "name": 1, "word": 1, "ts": 1, "text": 1,
                        "mid": 1, "likes": 1, "comments": 1, "reposts": 1,
                        "followers": 1, "when": 1, "_id": 0})
    out, seen = [], set()
    for r in cur:
        k = (str(r.get("uid")), str(r.get("text"))[:60])
        if k in seen:
            continue
        seen.add(k)
        # `ts` 是**抓到的时间**，`when` 才是发布时间。扩散分层必须按发布时间算，
        # 否则「原帖发布 19:45 / 转发 20:39」会被算成负延迟而整层消失（2026-11-26 踩到）。
        try:
            dt = parse_when(str(r.get("when") or ""))
            r["t_pub"] = dt.timestamp() if dt else (r.get("ts") or 0.0)
        except Exception:                                   # noqa: BLE001
            r["t_pub"] = r.get("ts") or 0.0
        out.append(r)
    return out


def build_card(db, claim: dict, args, gj) -> dict:
    """抓链 + 存边 + 汇总。返回喂给 render 的 dict。"""
    from src import diffusion as DF
    from src.evidence import demog as DG
    from src.evidence import demand as DM
    from src.evidence import reach as RE
    posts = claim["posts"]
    # 说法首次出现 = 发布时间最早的**原帖**，不是最早被抓到的
    origin = min([p.get("t_pub") or p.get("ts") or 0 for p in posts]) or 0.0

    # ── 共用锚点：案卷说「这一分钟谁在齐发」，本卡说「这句话被改成几个变体」，
    #    两边必须看同一条原帖，否则读者无法对齐（用户 2026-11-27：看不出关联）。
    #    有锚点时把锚点帖排到种子最前面，而不是另挑一个热度最高的。
    _anc = None
    try:
        from src import anchor as AN
        _day = time.strftime("%Y%m%d")
        _anc = AN.find(db, getattr(args, "word", "") or "", _day)
    except Exception as e:                               # noqa: BLE001
        print("   锚点查询失败（不影响出卡）：%s" % str(e)[:60])
    if _anc and _anc.get("mid"):
        _am = str(_anc["mid"])
        _hit = [p for p in posts if str(p.get("mid")) == _am]
        if not _hit:
            _p = _anc.get("post") or {}
            if _p.get("mid"):
                _hit = [{"mid": _p.get("mid"), "uid": _p.get("uid"),
                         "name": _p.get("name"), "text": _p.get("text"),
                         "when": _p.get("when"), "t_pub": _p.get("when") or _p.get("ts"),
                         "ts": _p.get("ts"), "reposts": _p.get("reposts") or 0,
                         "comments": _p.get("comments") or 0,
                         "likes": _p.get("likes") or 0,
                         "followers": _p.get("followers") or 0, "word": ""}]
        if _hit:
            posts = _hit + [p for p in posts if str(p.get("mid")) != _am]
            print("   锚点：%s（%s）" % (_am, _anc.get("why") or ""))

    # ── 取种子帖：转发最多的 K 条（转发数缺失时按点赞）
    # 种子从**同一批词条**里挑，而不是只从同文簇里挑：
    # 一个说法在热搜上往往是「媒体发同文 → 明星/大V 转发带流量」，大节点和同文帖
    # 不是同一批账号（2026-11-26 实测：同文簇里 42 条帖最大转发只有 1，而该词条下
    # 肖战那条 1829 转）。只从簇里挑种子，等于专挑没转发的那几条去算扩散。
    if args.seed_scope == "word":
        words = set(claim.get("words") or [])
        pool = [p for p in (args._all_posts or []) if p.get("word") in words] if words else posts
        posts = pool or posts
    def _n(p):
        return ((p.get("reposts") or 0) * 10 + (p.get("comments") or 0) * 3
                + (p.get("likes") or 0))
    # 选种子要挑「补得全」的帖，不是挑最大的帖（2026-11-26 实测）：
    # 一页只给 10 条、最深 ~500 页，6.9 万转的帖要 6,894 页 = 19 小时，覆盖率 0.1%；
    # 而 200 转以内的帖 20 页就能翻到底，覆盖率 100%。所以先按「能否全量」分档，
    # 档内再按热度排。`--seed-max-reposts` 调这个上限（0 = 不设限，退回旧行为）。
    cap = int(getattr(args, "seed_max_reposts", 200) or 0)

    def _tier(p):
        rp = int(p.get("reposts") or 0)
        return 0 if (not cap or rp <= cap) else 1

    seeds = sorted(posts, key=lambda p: (_tier(p), -_n(p)))[:max(1, args.seeds)]
    # 锚点必须第一个被尝试：它是案卷也在看的那条原帖。若它 0 转发（带货券帖常见），
    # 后面的种子会补上，但卡上必须写清「时间线基于哪条原帖、锚点差在哪」。
    _anc_mid = str((_anc or {}).get("mid") or "")
    if _anc_mid:
        _first = [p for p in seeds if str(p.get("mid")) == _anc_mid]
        if _first:
            seeds = _first + [p for p in seeds if str(p.get("mid")) != _anc_mid]

    seed_pub = {str(p.get("mid")): (p.get("t_pub") or p.get("ts") or 0.0) for p in seeds}
    _totals: list[dict] = []
    edges: list[dict] = []
    pages = 0
    complete = True
    _ok_mids: list[str] = []
    for p in seeds:
        mid = str(p.get("mid") or "")
        if not mid:
            continue
        ch = DF.fetch_chain(gj, mid, max_pages=args.pages)
        DF.save(db, mid, ch, claim=claim["cid"])
        pages += ch["pages"]
        complete = complete and ch["complete"]
        _totals.append(ch)
        for e in ch["edges"]:
            e["seed_mid"] = mid
            e["delay_s"] = (e.get("at") or 0) - seed_pub.get(mid, 0)
        if ch["edges"]:
            _ok_mids.append(mid)
        edges += ch["edges"]
        print("  链 %s：%d 条边 / %d 页%s"
              % (mid, len(ch["edges"]), ch["pages"], "" if ch["complete"] else "（未到底）"))

    # 同一条边可能被多个种子帖覆盖（同一个人转了多条），按 (uid, at) 去重
    seen, uniq = set(), []
    for e in edges:
        k = (e["uid"], e["at"])
        if k in seen:
            continue
        seen.add(k)
        uniq.append(e)
    uniq.sort(key=lambda e: e.get("at") or 0)
    # 每条边相对**它自己那条原帖**的发布时刻算延迟：多个种子帖的发布时间不同，
    # 用集群最早时间当基准会把「半夜顶帖」算成「16 小时后才转」（2026-11-26 踩到）
    st = DF.stats(uniq, origin, delay_key="delay_s")

    # ── 第二条证据线：`post_stats` 的增量曲线（不依赖转发边，链抓不全也能算）
    # 它答的不是「谁」，而是「几点几分从没人理变成被推」。
    try:
        orig_stats = DF.origin_from_stats(db, str(seeds[0].get("mid"))) if seeds else {}
    except Exception:                                        # noqa: BLE001
        orig_stats = {}
    out = {"claim": claim, "diff": st, "pages": pages, "complete": complete,
           "anchor": _anc, "seeds_used": _ok_mids,
           "orig_stats": orig_stats,
           "total": max([len(uniq)] + [x.get("total") or 0 for x in _totals]),
           "blocked_at": min([x.get("blocked_at") or 0 for x in _totals] or [0]),
           "origin": origin, "at": time.time()}

    # ── 转发者画像（主页 detail：性别/年龄/属地），只取前 N 个，省配额
    if args.demog and uniq:
        uids = [e["uid"] for e in uniq[:args.demog]]
        cache: dict = {}
        try:
            det = DG.harvest_details(gj, uids, cap=args.demog, cache=cache, throttle=1.2)
            # profiles 决定性别与粉丝档，details 决定年龄与属地；只给 details
            # 会让 summarize 返回 n=0、整段画像消失（2026-11-26 踩到）
            prof = [{"ok": True, "uid": e["uid"], "fans": e.get("fans"),
                     "gender": (e.get("gender") or "")[:1]} for e in uniq[:len(det)]]
            sm = DG.summarize(prof, det)
            sm["lines"] = DG.lines(sm, "转发者")
            out["demog"] = sm
            out["_prof"], out["_det"] = prof, det
        except Exception as e:                              # noqa: BLE001
            print("  画像失败 %s: %s" % (type(e).__name__, e))

    # 情绪段的分母：先给最热的几条种子帖各抓 1 页评论（幂等，供 mood 用）。
    try:
        from src.evidence import seedc as SC
        # 2026-12-11：这里原来直接用 `cli`，而 `build_card()` 作用域里没有这个名
        # （它只在 `main()` 里出现过）→ 每次抛 `NameError: name 'cli' is not defined`
        # 被 except 吞掉，卡上的情绪段长期只用「转发自带文字」，看起来像「评论里没人表态」。
        _cli, _ = _client()
        _r = SC.seed(db, _cli, SC.pick(seeds, cap=3), pages=1, cap=3,
                     topic=str(claim.get("rep") or "")[:30])
        if _r["posts"] or _r["failed"]:
            print("  评论种子：%d 帖 → %d 条评论入库" % (_r["posts"], _r["comments"]))
    except Exception as e:                      # noqa: BLE001
        print("  评论种子失败 %s: %s" % (type(e).__name__, e))
    # ── 评论区（互动者画像）
    if args.comments and seeds:
        try:
            # `demand()` 没传 is_commerce 会**直接返回 {}**（模块设计如此：词汇表由调用方注入）。
            # 第一版漏传，卡上「评论样本 0」不是接口没数据，是我们没问（2026-11-26 修）。
            from src.evidence import actors as AC
            _isc = lambda p: any(w in (p.get("text") or "") for w in AC.COMMERCE)
            dem = DM.demand(_client()[0], seeds[:args.comments], pages=1,
                            top=args.comments, is_commerce=_isc)
            out["demand"] = dem
            if args.demog:
                cm = [c["uid"] for c in (dem.get("commenters") or [])][:max(4, args.demog // 3)]
                det = DG.harvest_details(gj, cm, cap=len(cm), cache={}, throttle=1.2)
                sp = [{"ok": True, "uid": c.get("uid"), "fans": c.get("fans"),
                       "gender": (c.get("gender") or "")[:1]}
                      for c in (dem.get("commenters") or [])][:len(det)]
                sc = DG.summarize(sp, det)
                out.setdefault("demog", {})["comment_lines"] = DG.lines(sc, "评论者")
        except Exception as e:                              # noqa: BLE001
            print("  评论失败 %s: %s" % (type(e).__name__, e))

    # ── 三层触达
    try:
        out["reach"] = RE.reach(
            [{"uid": str(p.get("uid") or ""), "fans": p.get("followers"),
              "t": p.get("t_pub") or p.get("ts")}
             for p in posts],
            [{"uid": e["uid"], "fans": e.get("fans"), "t": e.get("at")} for e in uniq],
            [{"uid": str(c.get("uid")), "fans": c.get("fans"), "t": c.get("t")}
             for c in ((out.get("demand") or {}).get("commenters") or [])])
    except Exception as e:                                  # noqa: BLE001
        print("  触达层失败 %s: %s" % (type(e).__name__, e))

    out["peer"] = _peer_block(claim, getattr(args, "_clusters", []) or [])
    try:
        from src import outcomes as _OC
        out["hist"] = _OC.stats_for(_db_handle(db), "claim", hours=24.0, days=90.0)
    except Exception:                                       # noqa: BLE001
        out["hist"] = {}
    out["sample"] = _sample_block(uniq, _totals, pages, seed_pub, origin)
    out["joints"] = _joint_block(uniq, claim, out.get("_prof") or [], out.get("_det") or [],
                                 posts, gj, args)
    return out


def _pct_rank(values, x):
    """x 在 values 里的百分位（0~100）。空集返回 None。"""
    vs = [v for v in values if v is not None]
    if not vs or x is None:
        return None
    lo = sum(1 for v in vs if v < x)
    eq = sum(1 for v in vs if v == x)
    return 100.0 * (lo + eq / 2.0) / len(vs)


def _db_handle(db):
    """`build_card` 拿到的可能是 MongoStore 也可能是库句柄，交给 outcomes 统一归一。"""
    return db


def _peer_block(claim, clusters):
    """同日全部说法簇里的位置。

    ## 为什么这个是「免费的分母」

    转移链的分母要花请求、还被接口截断（覆盖率 0.02%）；但「这个说法在同一天所有
    说法里算大还是小」**不需要一条新请求** —— 簇已经在内存里。有了百分位，
    「97 帖 / 88 号」才有意义：是当天第 3 大的说法，还是第 3000 大的。

    ## 阈值怎么定（三条，写在卡上，不藏在代码里）

    - 媒体名占比 ≥0.6 → **通稿分发**：一堆机构发同一段，不是投放，不值得当线索；
    - 号数 ≥ p90 且 媒体名占比 < 0.5 → **当日头部非通稿说法**：值得人工看；
    - 其余 → **长尾**：单看没有信息量，只能作为背景。
    """
    rep = (claim.get("rep") or "").strip()
    if not clusters:
        return {"n": 0}
    # 同类 = 同日窗口内的全部簇（含本簇）；再单独给出「同词条」的簇数
    ms = [c.get("n_uids") or 0 for c in clusters]
    ps = [c.get("n_posts") or 0 for c in clusters]
    vs = [c.get("variants") or 0 for c in clusters]
    spans = [((c.get("last") or 0) - (c.get("first") or 0)) / 3600.0 for c in clusters]
    words = set(claim.get("words") or [])
    same_word = [c for c in clusters if words & set(c.get("words") or [])]
    mshare = claim.get("media_share")
    n_uids = claim.get("n_uids") or 0
    p90 = sorted(ms)[int(len(ms) * 0.9)] if ms else 0
    p50m = sorted(ms)[len(ms) // 2] if ms else 0
    if mshare is not None and mshare >= 0.6:
        band, why = "通稿分发", "媒体名占比 %.0f%% ≥60%%，是机构通发同一段，不算投放线索" % (100 * mshare)
    elif n_uids >= p90 and (mshare is None or mshare < 0.5):
        band, why = "当日头部·非通稿", (
            "号数 %.0f 已过当日 p90（%.0f），媒体名占比 %s —— 值得人工看一眼是什么在扩散"
            % (n_uids, p90, "—" if mshare is None else "%.0f%%" % (100 * mshare)))
    else:
        band, why = "长尾", "号数 %.0f 低于当日 p90（%d），单看没有区分度" % (n_uids, p90)
    return {"n": len(clusters), "n_word": len(same_word),
            "uids": {"x": n_uids, "pct": _pct_rank(ms, n_uids), "p50": p50m, "p90": p90},
            "posts": {"x": claim.get("n_posts"), "pct": _pct_rank(ps, claim.get("n_posts"))},
            "variants": {"x": claim.get("variants"), "pct": _pct_rank(vs, claim.get("variants"))},
            "span": {"x": round(((claim.get("last") or 0) - (claim.get("first") or 0)) / 3600.0, 2),
                     "pct": _pct_rank(spans, (claim.get("last") or 0) - (claim.get("first") or 0))},
            "media_share": mshare, "band": band, "why": why}

def _sample_block(uniq, totals, pages, seed_pub, origin):
    """分母与不确定性：覆盖率、抽样方式、设计效应、按设计效应折过的区间、首发区间。"""
    from src import statsx as SX
    n = len(uniq)
    tot_api = sum(int(x.get("total") or 0) for x in totals)
    ps = [p for x in totals for p in (x.get("page_stats") or [])]
    dv = SX.deff([(p["n_small"], p["n"]) for p in ps])
    n_small = sum(1 for e in uniq if (e.get("fans") or 0) < 500)
    n_bigv = sum(1 for e in uniq if (e.get("fans") or 0) >= 50000)
    cnt = {}
    for e in uniq:
        cnt[e["uid"]] = cnt.get(e["uid"], 0) + 1
    n_rep = sum(1 for e in uniq if cnt.get(e["uid"], 0) > 1)
    reachable = max([x.get("reachable") or 0 for x in totals] or [0])
    psize = max([x.get("psize") or 0 for x in totals] or [0])
    plan = sorted({p for x in totals for p in (x.get("plan") or [])})
    reasons = {}
    for x in totals:
        r = x.get("stop_reason") or "?"
        reasons[r] = reasons.get(r, 0) + 1
    # 首发区间：最早那条边所在的**那一页**覆盖的时间跨度 —— 真实首发只可能在这段里
    page_at = {}
    for e in uniq:
        page_at.setdefault(e.get("page"), []).append(e.get("at") or 0)
    span, fpage = None, None
    if uniq:
        fe = min(uniq, key=lambda e: e.get("at") or 0)
        fpage = fe.get("page")
        ts = sorted(page_at.get(fpage) or [])
        span = (ts[-1] - ts[0]) if len(ts) > 1 else None
    return {"n": n, "total_api": tot_api,
            "coverage": (n / tot_api) if tot_api else None,
            "pages": pages, "plan": plan, "reachable": reachable, "psize": psize,
            "reasons": reasons, "deff": dv,
            "small": SX.ci(n_small, n, dv), "bigv": SX.ci(n_bigv, n, dv),
            "repeat": SX.ci(n_rep, n, dv),
            "first_page": fpage, "first_span_s": span,
            "seed_pub": seed_pub, "origin": origin, "at": time.time()}


def _joint_block(uniq, claim, prof, det, posts, gj, args):
    """「低粉」必须与「新号 / 无头像 / 同质文本」联合看，并给同议题基线做对照。

    单看「低粉 82%」没有意义 —— 微博本来就长这样。要回答的是：
    这批号是不是同时又是新号、又没头像、又没写自己的话，以及**比发帖层高多少**。
    """
    from src import statsx as SX
    from src import claims as CL
    from src import signals as SG
    from src.evidence import demog as DG
    rep = claim.get("rep") or ""

    def _homo(t):
        s = (t or "").strip()
        if len(s) < 6:
            return True
        try:
            return bool(CL.similar(s, rep))
        except Exception:                                   # noqa: BLE001
            return False

    info = {}
    for p in prof:
        info.setdefault(p["uid"], {}).update(
            {"avatar_default": p.get("default_avatar"), "fans": p.get("fans")})
    for d in det:
        info.setdefault(d["uid"], {}).update({"age_days": d.get("age_days"),
                                              "reg_day": d.get("reg_day")})
    rows = []
    for e in uniq:
        it = info.get(e["uid"]) or {}
        if not it:
            continue
        rows.append({
            "uid": e["uid"], "name": e.get("name"),
            "fans": e.get("fans") if e.get("fans") is not None else it.get("fans"),
            "low": (e.get("fans") or 0) < 100,
            "new": (it.get("age_days") is not None and it["age_days"] <= 180),
            "noavatar": bool(it.get("avatar_default")),
            "homo": _homo(e.get("text")),
            "age_days": it.get("age_days"),
        })
    n = len(rows)
    if not n:
        return {"n": 0}
    dv = SX.deff([(sum(1 for r in rows if r["low"]), n)])
    out = {"n": n, "n_uids": len({r["uid"] for r in rows}),
           "low": SX.ci(sum(1 for r in rows if r["low"]), n, 1.0),
           "new": SX.ci(sum(1 for r in rows if r["new"]), n, 1.0),
           "noavatar": SX.ci(sum(1 for r in rows if r["noavatar"]), n, 1.0),
           "homo": SX.ci(sum(1 for r in rows if r["homo"]), n, 1.0),
           "all4": SX.ci(sum(1 for r in rows if r["low"] and r["new"]
                             and r["noavatar"] and r["homo"]), n, 1.0),
           "low_noavatar": SX.ci(sum(1 for r in rows if r["low"] and r["noavatar"]), n, 1.0),
           "age_median": sorted([r["age_days"] for r in rows
                                 if r["age_days"] is not None])[len([r for r in rows
                                 if r["age_days"] is not None]) // 2]
           if any(r["age_days"] is not None for r in rows) else None,
           "rows": rows[:10]}
    # ── 基线：同词条「发帖层」随机 N 个号（默认 0 = 不采，要花请求）
    bn = int(getattr(args, "baseline", 0) or 0)
    if bn and posts:
        seen = {e["uid"] for e in uniq}
        pool = [str(p.get("uid") or "") for p in posts
                if str(p.get("uid") or "") and str(p.get("uid")) not in seen]
        # 均匀抽：等距取样，避免总取同一批
        step = max(1, len(pool) // bn)
        pick = pool[::step][:bn]
        try:
            cache = {}
            bp = DG.harvest(gj, pick, cap=bn, cache=cache, throttle=1.0)
            bd = DG.harvest_details(gj, pick, cap=bn, cache=cache, throttle=1.0)
            binfo = {p["uid"]: {"avatar_default": p.get("default_avatar"),
                                "fans": p.get("fans")} for p in bp if p.get("ok")}
            for d in bd:
                if d.get("ok"):
                    binfo.setdefault(d["uid"], {})["age_days"] = d.get("age_days")
            brows = [{"low": (v.get("fans") or 0) < 100,
                      "new": (v.get("age_days") is not None and v["age_days"] <= 180),
                      "noavatar": bool(v.get("avatar_default"))}
                     for v in binfo.values()]
            bn2 = len(brows)
            if bn2:
                out["base"] = {
                    "n": bn2,
                    "low": SX.ci(sum(1 for r in brows if r["low"]), bn2),
                    "new": SX.ci(sum(1 for r in brows if r["new"]), bn2),
                    "noavatar": SX.ci(sum(1 for r in brows if r["noavatar"]), bn2),
                    "low_vs": SX.two_prop(sum(1 for r in rows if r["low"]), n,
                                          sum(1 for r in brows if r["low"]), bn2),
                    "new_vs": SX.two_prop(sum(1 for r in rows if r["new"]), n,
                                          sum(1 for r in brows if r["new"]), bn2),
                    "noavatar_vs": SX.two_prop(sum(1 for r in rows if r["noavatar"]), n,
                                               sum(1 for r in brows if r["noavatar"]), bn2),
                }
        except Exception as e:                              # noqa: BLE001
            out["base_err"] = "%s: %s" % (type(e).__name__, e)
    return out


RE_TITLE_JUNK = re.compile(
    r"^(?:北京时间?\s*)?[0-9０-９]{2,4}\s*[-年./月]\s*[0-9０-９]{1,2}"
    r"(?:\s*[-月./日]\s*[0-9０-９]{1,2})?(?:\s*日)?\s*(?:[0-9０-９]{1,2}\s*[时:：]\s*[0-9０-９]{1,2}\s*分?)?[，,。\s]*")


def _title(rep: str) -> str:
    """卡名要能一眼看出「在推什么」。

    通稿类说法的 rep 开头常是「北京时间2026年11月25日8时18分…」，直接取前 20 字
    会得到一串时间戳（2026-11-26 修）。先剥掉开头的时间戳，再取前 20 字。
    """
    t = RE_TITLE_JUNK.sub("", (rep or "").strip())
    return (t or rep or "")[:20]


def main() -> int:
    ap = argparse.ArgumentParser(description="说法卡：谁在推、用哪些号、推什么")
    ap.add_argument("--allow-news", action="store_true",
                    help="通稿（news）簇也允许出卡；默认会被排到最后（2026-12-06）")
    ap.add_argument("--days", type=float, default=2.0)
    ap.add_argument("--word", help="只看某个热搜词")
    ap.add_argument("--claim", help="直接给说法 cid（从已有卡/边表里取）")
    ap.add_argument("--seeds", type=int, default=2, help="抓几条原帖的转发链")
    ap.add_argument("--seed-max-reposts", type=int, default=200,
                    help="优先选转发数 ≤ 这个值的帖（能翻到底、覆盖率 100%）；0=不设限")
    ap.add_argument("--pages", type=int, default=10, help="每条链最多抓几页（20 条/页）")
    ap.add_argument("--min-uids", type=int, default=3, help="说法至少几个账号才算数")
    ap.add_argument("--demog", type=int, default=0, help="核几个转发者的主页（0=不核）")
    ap.add_argument("--comments", type=int, default=1,
                    help="抓几条帖的评论（默认 1；0=不抓，§5 互动者画像会是空的）")
    ap.add_argument("--non-media", type=float, default=1.0, help="只挑媒体名占比低于此值的说法")
    ap.add_argument("--seed-scope", choices=("word", "claim"), default="word",
                    help="转发链从哪批帖里挑种子：word=同词条全部帖（默认，能抓到大节点）")
    ap.add_argument("--baseline", type=int, default=0,
                    help="同词条发帖层抽几个号做基线（回答「低粉 82%% 算不算高」）；默认 0 不采")
    ap.add_argument("--write", action="store_true", help="出卡落盘")
    a = ap.parse_args()
    # 交互式出卡：补 20 个令牌（后台 WF_DAEMON=1 不补）
    if os.environ.get("WF_DAEMON") != "1":
        from src import ratelimit as _RL
        _RL.burst("card", int(os.environ.get("WF_CARD_BURST", "20")), why="interactive")


    from src.mongo_store import MongoStore, default_uri
    db = MongoStore(default_uri(), "monitor").client["monitor"]
    posts = load_posts(db, a.days, a.word)
    a._all_posts = posts
    print("hot_posts 近 %g 天 · %d 行（已去重）" % (a.days, len(posts)))

    from src import claims as CL
    cl = CL.cluster(posts, key_time="t_pub")
    print("说法簇 %d 个（≥%d 字）" % (len(cl), CL.MIN_CHARS))
    a._clusters = cl
    cand = [c for c in cl if c["n_uids"] >= a.min_uids]

    # 2026-12-07：`--word` 明明给了「狗子吃播一天倒赔400」，第一名却是「邓为 Dior 看秀」——
    # 因为热搜帖里有「话题合集」帖（一篇正文里列好几个词条），它们混进本词条的样本池，
    # 聚成一个又小又整齐的簇，再被「对抗性」排序顶到最前。词条给了就必须尊重它。
    if a.word:
        _w = str(a.word)
        _grams = {_w[i:i + 2] for i in range(len(_w) - 1)} or {_w}
        def _rel(c: dict) -> float:
            ps = c.get("posts") or []
            if not ps:
                return 0.0
            hit = 0
            for p in ps:
                t = str(p.get("text") or "")
                if _w in t or sum(1 for g in _grams if g in t) >= 2:
                    hit += 1
            return hit / len(ps)
        for c in cand:
            c["_wl"] = round(_rel(c), 3)
        _keep = [c for c in cand if c["_wl"] >= 0.5]
        _best = max((c.get("_wl") or 0) for c in cand) if cand else 0.0
        if _best < 0.3:
            # 这个词条下没有任何「≥min-uids 且与词面相关」的簇 —— 通常意味着
            # 该词条是「话题合集」式的（一条帖挂好几个热搜标签），或者说法都是单人帖。
            # 这时候硬出一张卡就是把别人的话题当成本词条的说法（2026-12-07 邓为那次）。
            print("词条「%s」下没有与词面相关的说法簇（最高相关度 %.2f）→ 不出卡。" % (a.word, _best))
            print("  可能是：①这个词的说法都是单人帖（< %d 号）②样本里混着「话题合集」帖" % a.min_uids)
            print("  想确认：`bash mongo.sh claims --days 2` 看同窗口其它词条，或调 `--min-uids 2`")
            return 0
        if _keep:
            cand = _keep
        else:
            # 一个都不够 0.5 时不要清空（可能是短词/同义改写），只把最相关的排前面
            cand.sort(key=lambda c: -c.get("_wl", 0))
            print("⚠ 本词条的簇与词面相关度都很低（最高 %.2f），按相关度排序而不是对抗性"
                  % (cand[0].get("_wl") or 0))
    if a.claim:
        cand = [c for c in cand if c["cid"] == a.claim]
    if not cand:
        print("没有满足条件的说法（试试 --min-uids 3）")
        return 0
    # 2026-12-02：候选不再按体积排。原来的排序键是 `帖数 × 账号数`，
    # 而最大的簇几乎总是「媒体发、别的媒体逐字转」的通稿 —— 传得最广、也最没得争，
    # 于是每张 claim 卡都长成「319 帖 / 226 号 / 未过闸」这种平淡结论。
    # 现在先算「对抗性」（锚点矛盾 / 正反两派 / 权威与个人同场 / 抽象比例），
    # 分档排序，并把拆解打出来 —— 用户要的是「能定性的」，不是「最大的」。
    # 2026-12-03：`deny_n` = 同词条里含「辟谣/不实/造谣」字样的帖数（含 OCR 文本），
    # 用它替换原来那套恒为 0 的「正反词同现」。
    from src import rebut as _RB2
    # 分母必须是「这条说法自己的样本」，不能是全部热搜帖：
    # 2026-12-03 第一次跑出「辟谣报道 503 条 / 样本 51908 帖」——那是整库两天，
    # 与这条说法毫无关系。这里只取「本簇的帖 + （给了 --word 时）该词条下的帖」。
    _w = (a.word or "").strip()
    _scope = [r for r in posts if _w and _w in str(r.get("word") or "")]
    _scope += list(cand[0].get("posts") or [])          # 没有 --word 时至少有本簇
    _deny = _RB2.reports(list(_scope))
    a._rebut = _deny                      # §1.9 与对抗性打分用同一份分母（R4）
    _dn = int(_deny.get("n") or 0)
    if _dn:
        print("同词条辟谣报道：%d 条（政务 %d / 媒体 %d）→ 计入对抗性"
              % (_dn, _deny.get("n_gov", 0), _deny.get("n_media", 0)))
    from src import account_kind as _AK
    for _c in cand:
        _c["_cx"] = CL.contested(_c, deny_n=_dn)
        _ps = _c.get("posts") or []
        _ks = [_AK.kind_of(str(p.get("name") or "")) for p in _ps]
        _org = sum(1 for k in _ks if k in ("gov", "media", "org")) / max(1, len(_ks))
        _kind = CL.template_kind(_ps, _org)
        _c["_cx"]["org_share"] = round(_org, 3)
        _c["_cx"]["tpl"] = _kind
        _c["_cx"]["tpl_share"] = 0.0 if _kind == "discuss" else 1.0
        _c["_cx"]["discuss"] = round(CL.discussion_score(_c, _c["_cx"]), 2)
    if getattr(a, "allow_news", False):
        # 用户明确要看通稿簇（如 PV 首发）时，不把它压到最后。
        for _c in cand:
            _c["_cx"]["allow_news"] = True
    cand.sort(key=lambda c: CL.rank_key(c, c["_cx"]))
    _kinds = {}
    for _c in cand:
        _kinds[_c["_cx"]["tpl"]] = _kinds.get(_c["_cx"]["tpl"], 0) + 1
    print("候选模板分类：%s" % _kinds)
    print("候选对抗性（前 5）：")
    for _c in cand[:5]:
        _m = _c["_cx"]
        print("  %s… 帖 %d/号 %d · 讨论度 %s · 类型 %s · 机构 %.0f%% · 对抗 %s"
              % ((_c.get("rep") or "")[:14], _c["n_posts"], _c["n_uids"], _m.get("discuss"),
                 _m.get("tpl"), 100 * float(_m.get("org_share") or 0), _m["score"]))

    from src.evidence.sources import matrix as MX      # 复用媒体名判定
    picked = []
    for c in cand:
        names = [str(p.get("name") or "") for p in c["posts"]]
        share = sum(1 for n in names if any(k in n for k in ("新闻", "日报", "融媒",
                                                             "发布", "Video", "视频"))) / max(1, len(names))
        if share < a.non_media:
            c["media_share"] = round(share, 3)
            picked.append(c)
        if len(picked) >= 3:
            break
    if not picked:
        picked = cand[:3]

    print("\n候选说法：")
    for c in picked:
        print("  %s  帖%3d · 号%3d · 变体%2d · 媒体名%.0f%%  %s"
              % (c["cid"], c["n_posts"], c["n_uids"], c["variants"],
                 (c.get("media_share") or 0) * 100, c["rep"][:40]))

    top = picked[0]
    print("\n== 出卡：%s ==" % top["cid"])
    cli, gj = _client()
    data = build_card(db, top, a, gj)

    from src.evidence import Card
    from src.evidence.sources import claim as CC
    vd, level = CC.verdict(data)
    # 判据分档要跟「结构」走：低粉为主但无重复转发 → lowfan（事件型素人扩散），
    # 只有出现重复转发/机构矩阵才升到 matrix。用 matrix 描述神舟这种国家级事件的
    # 素人转发，读者第一反应就是「这不是水军」——那是我们自己把标签贴错了。
    rep = (data["diff"] or {}).get("repeat_share") or 0
    small = (data["diff"] or {}).get("small_share") or 0
    rep = (data["diff"] or {}).get("repeat_share") or 0
    if level == "中":
        key = "burst"
    elif level == "强" and small >= 0.6:
        key = "lowfan"
    else:
        key = "none"
    # 抬头直接印 verdict 原文，英文 key 在卡上像 bug（2026-11-26 修）
    LABEL = {"none": "未见异常结构", "lowfan": "低粉号为主扩散",
             "burst": "少数号重复顶帖"}
    # 对抗性：同事件的「辟谣/否认」帖有多少条（2026-12-02 用户：卡太平淡、没有对抗性）。
    # 只统计与本说法 4-gram 重叠 ≥0.25 且带否定词的帖 —— 按词条数会数到整桶的无关内容。
    try:
        from src import rebut as _RB
        # 对抗性要扫「同词条的全部帖」，不是只扫这一簇 —— 辟谣帖本来就不在这簇里。
        # （第一版只用簇内帖，结果永远 0 条：簇内全是支持方。）
        _pool = list(a._all_posts or [])
        try:
            _kw, _kws = _kw_expand(db, _pool, str(top.get("claim") or ""))
            if _kw:
                _pool += _kw
                print("  关键词回捞：%s → %d 条" % ("/".join(_kws), len(_kw)))
            else:
                print("  关键词回捞：0 条（抽到的词 %s）" % ("/".join(_kws) or "无"))
        except Exception as _e4:                  # noqa: BLE001
            print("  关键词回捞跳过：%s" % _e4)
        try:
            _words = [w for w in (top.get("words") or []) if w]
            if _words:
                _pool += list(db["hot_posts"].find(
                    {"word": {"$in": _words}, "ts": {"$gte": time.time() - 2 * 86400}},
                    {"text": 1, "uid": 1, "name": 1, "mid": 1, "when": 1, "likes": 1,
                     "reposts": 1, "comments": 1, "word": 1}, limit=4000))
        except Exception as _e2:                  # noqa: BLE001
            print("  对抗性扩容失败：%s" % _e2)
        # 辟谣条目（`monitor.debunk_items`，由 scripts.debunk_scan 从官方日汇总里拆出）
        # 也算「反驳方」——它们是「某说法不实」的一句话，比整条汇总更可比。
        try:
            _its = list(db.client["monitor"]["debunk_items"].find(
                {}, {"text": 1, "name": 1, "mid": 1, "when_ts": 1}).limit(3000))
            _pool += [{"text": it.get("text"), "name": it.get("name"), "mid": it.get("mid"),
                       "when_ts": it.get("when_ts")} for it in _its]
            print("  对抗性：并入辟谣条目 %d 条" % len(_its))
        except Exception as _e3:                  # noqa: BLE001
            print("  辟谣条目读取失败：%s" % _e3)
        data["rebut"] = getattr(a, "_rebut", None) or _RB.reports(_pool)
        print("  辟谣报道 %s 条（政务 %s / 媒体 %s）· 本词条样本 %s 帖"
              % (data["rebut"]["n"], data["rebut"].get("n_gov"), data["rebut"].get("n_media"), data["rebut"].get("a")))
    except Exception as _e:                       # noqa: BLE001
        print("  对抗性段跳过：%s: %s" % (type(_e).__name__, _e))
    try:
        from src import claims as _CL
        data["trail"] = _CL.trail(db, top.get("rep") or "", days=7)
    except Exception as _e:                       # noqa: BLE001
        print("  轨迹段跳过：%s: %s" % (type(_e).__name__, _e))

    # 唯一出口（R23）：对照段由 pipeline 统一算（unit="claim"），本脚本不再自己拼。
    data["posts"] = top.get("posts") or []
    try:
        from src import spread as _SP
        data["spread"] = _SP.facts(data["posts"])
    except Exception as e:  # noqa: BLE001
        print("  表述扩散：跳过（%s）" % e)
        data["spread"] = {}
    # 契约字段（pipeline.REQUIRED["claim"]）：kw 是词条、n_posts/n_uids 是簇的规模。
    # 2026-12-06 出卡直接抛「缺字段 'kw'；缺字段 'n_posts'；缺字段 'n_uids'」——
    # 渲染器一直在用这三个键，只是没人把它写进 data。
    data["kw"] = str(top.get("word") or a.word or "")
    try:
        from src import policy_ctx as _PC
        data["policy"] = _PC.context(db, data["kw"])
    except Exception as _e:                                     # noqa: BLE001
        print("  政策库核对跳过：%r" % (_e,), file=__import__("sys").stderr)
    # 情绪段的对象：卡里已经抓过评论（demand），直接复用，不再发请求。
    # 2026-12-11：原来写的是 `out.get("demand")` —— `out` 是 `build_card()` 的局部变量，
    # `main()` 作用域里只有 `data`，于是每次出卡都抛
    # `NameError: name 'out' is not defined`（smoke_cards 的 claim 项 rc=1 的直接原因）。
    _mc = [c for c in ((data.get("demand") or {}).get("comments") or [])
           if str(c.get("text") or "").strip()]
    if _mc:
        data["mood_rows"] = [{"text": str(c.get("text") or "")} for c in _mc]
    data["n_posts"] = int(top.get("n_posts") or len(data["posts"]))
    data["n_uids"] = int(top.get("n_uids") or 0)
    data["sig"] = SG.signals(data["posts"])
    # 说法传记（五段：最早 / 演化 / 放大 / 反驳 / 阶段）——零额外请求，只用簇内帖
    try:
        from src.evidence import biography as BG
        data["bio"] = BG.build(data["posts"])
        from src.evidence import pushers as PU2
        try:
            data["pushers"] = PU2.build(db, data["posts"])
        except Exception as _e:            # 观测段不许阻断出卡
            print("  pushers 跳过：%s" % _e)
        print("  传记：%s 帖 · 版本 %s · 阶段 %s" % (
            (data["bio"] or {}).get("n_posts"),
            len((data["bio"] or {}).get("versions") or []),
            ((data["bio"] or {}).get("phase") or {}).get("phase")))
    except Exception as _e:                       # noqa: BLE001
        print("  传记段跳过：%s: %s" % (type(_e).__name__, _e))
    try:
        data["sample_truth"] = {"n": len(posts), "m": int(top.get("n_posts") or 0),
                                "days": float(a.days or 3)}
    except Exception as _e0:                  # noqa: BLE001
        print("  样本真相行跳过：%s" % _e0)
    card = PL.build("claim", _title(top["rep"]), data,
                    verdict=LABEL.get(key, key),
                    scale="%d 帖 / %d 号 / 转发边 %d" % (top["n_posts"], top["n_uids"],
                                                      (data["diff"] or {}).get("n") or 0),
                    contrast=True, contrast_unit="claim", contrast_key=top.get("cid") or "",
                    contrast_rows=top.get("posts") or [])
    card.metrics = {"claim": top["cid"], "edges": (data["diff"] or {}).get("n") or 0}
    card.evidence_key = "claim:%s" % top["cid"]
    mids = [str(p.get("mid")) for p in top["posts"][:6] if p.get("mid")]
    if a.write:
        p = card.write(db=db, mids=mids)
        print("  → %s" % p)
    else:
        print(CC.render(data)[:2500])
        print("\n（未落盘：这次只是预览。要写文件加 --write）")
    return 0



def _kw_expand(db, seeds, claim: str = "", limit: int = 300):
    """从卡面文本抽关键词再回库捞帖（用户 2026-12-06 提的 E 方案）。

    为什么不用实体词典：同一件事的帖子不共享 n-gram（「冠军时刻」那张卡 8 条帖
    4-gram 全不同），但共享**词**（冠军/游泳/张展硕…）。
    """
    import collections as _c
    import re as _re
    import time as _t
    STOP = {"这个", "那个", "什么", "自己", "我们", "你们", "他们", "就是", "还是", "但是",
            "因为", "所以", "如果", "已经", "可以", "这样", "那样", "不是", "没有", "一个",
            "真的", "其实", "现在", "时候", "问题", "事情", "网友", "大家", "感觉", "觉得"}
    cnt = _c.Counter()
    for r in (seeds or [])[:200]:
        for m in _re.finditer(r"[一-龥]{2,4}", str(r.get("text") or "")[:200]):
            if m.group(0) not in STOP:
                cnt[m.group(0)] += 1
    for m in _re.finditer(r"[一-龥]{2,4}", str(claim or "")):
        cnt[m.group(0)] += 2
    kws = [w for w, n in cnt.most_common(24) if n >= 2][:6]
    if not kws or db is None:
        return [], kws
    try:
        q = {"$or": [{"text": {"$regex": _re.escape(w)}} for w in kws],
             "when_ts": {"$gte": _t.time() - 7 * 86400}}
        rows = list(db.client["monitor"]["posts"].find(
            q, {"text": 1, "uid": 1, "name": 1, "mid": 1, "when": 1, "when_ts": 1,
                "likes": 1, "reposts": 1, "comments": 1, "topic": 1}).limit(limit))
        return rows, kws
    except Exception as e:                        # noqa: BLE001
        print("  关键词回捞失败：%s" % e)
        return [], kws


if __name__ == "__main__":
    raise SystemExit(main())
