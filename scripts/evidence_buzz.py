"""明星/词条营销证据卡（薄 CLI）。

计算在 `src.evidence.sources.buzz`，抓取在 `scripts.hot_probe`，外壳在 `src.evidence.Card`。
"""
from __future__ import annotations

import argparse
import os
import sys
import time as _time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("WF_LANE", "card")   # 证据卡补料：单独车道（一次 40~80 请求）

from src.evidence import pipeline as PL
from src.evidence import cardid as CID
from src.evidence import Card                       # noqa: E402
from src.evidence.sources import buzz                # noqa: E402
from src.mongo_store import MongoStore, as_db, default_db, default_uri  # noqa: E402
from scripts import hot_probe as HP                  # noqa: E402
from src.evidence import audience as AU              # noqa: E402
from src.evidence import demand as DM                # noqa: E402
from src.evidence import actors as AC                # noqa: E402
from src import vetting as V
from src import safe
from src import nums as NU
from src import times as T
from src import signals as SG


def _cfg():
    from src.config import load
    return load()


def _num(v) -> int:
    """微博计数字符串（"18.5万"）→ int。实现见 `src/nums.py`（R4）。"""
    return NU.to_int(v)


def _anchor_of(db, word: str, day: str, cheap: bool = False) -> dict:
    """今天这个议题的案卷锚点（spam 判定里存的那条 seed）。

    为什么要它：buzz 卡原来是自己现抓搜索的一份样本，和案卷那份（库里议题帖）
    没有共同主键，两张卡摆在一起读者找不到任何能对齐的号/时间（2026-11-28 用户提问）。
    这里只取一个 mid + 那批号，让两张卡能对账，不复制案卷的结论。
    """
    # 先问统一锚点（与案卷、说法卡同一个 mid），它自己在三个候选里投票；
    # 这一步之前是先看当天判定行、再回答案卷 —— 结果是三张卡各拿一条原帖。
    try:
        from src import anchor as AN
        _a = AN.find(db, word, day, cheap=cheap)
        if _a and _a.get("mid"):
            _p = _a.get("post") or {}
            return {"mid": str(_a["mid"]), "kind": _a.get("kind") or "seed",
                    "uids": [str(u) for u in (_a.get("uids") or [])],
                    "why": _a.get("why") or "", "bucket_at": _p.get("when") or 0,
                    "text": _p.get("text") or "", "name": _p.get("name") or ""}
    except Exception as e:                                   # noqa: BLE001
        print("   统一锚点失败（回退旧的判定行锚点）：%s" % str(e)[:60])
    try:
        row = db["spam.%s" % day].find_one({"topic": word, "module": "spam"},
                                           {"detail.anchor": 1, "detail.batch": 1})
    except Exception:                                        # noqa: BLE001
        return {}
    det = (row or {}).get("detail") or {}
    anc = det.get("anchor") or {}
    mid = str(anc.get("seed") or "")
    if not mid:
        # 当天没有 spam 判定行（这个词条没进 spam 线）时，直接问案卷：
        # 案卷的锚点就是「同一件事」的定义，buzz 跟着它走才不会各说各的。
        if cheap:
            # 快速模式：case.pick 要跑说法聚类（骨架矩阵 + 战役分轮次），
            # 2026-12-02 cProfile：整卡 110 秒里 **89.7 秒**在 case.pick 里
            # （generator.cluster 16.8s + campaign.build 8.7s + jac 12.8s）。
            # 锚点只是「和案卷对账」用的，出卡主路径不需要它。
            return {}
        try:
            from src.evidence.sources import case as CS
            ev = CS.pick(as_db(db), word, days=7, min_uids=3)
            mid = str(ev.get("anchor_mid") or "")
            if mid:
                # case.pick 返回的是 burst（那一分钟的 rows）+ clusters（骨架簇），
                # 没有现成的 anchor_uids 字段，号要从 burst.rows 里取。
                _b = ev.get("burst") or {}
                _rows = _b.get("rows") or []
                _uids = [str(r.get("uid")) for r in _rows if r.get("uid")]
                # 案卷锚点那一条可能没有转发（带货帖就是各自发帖），
                # 所以把那一分钟所有帖的 mid 都当候选，逐个试直到抓到边。
                _mids = []
                for _r in _rows:
                    _ln2 = str(_r.get("link") or "")
                    if "/detail/" in _ln2:
                        _mids.append(_ln2.rsplit("/detail/", 1)[-1].split("?")[0])
                # 外加「转发型」的 seed：posts 里同一议题带 seed 的行，
                # seed 就是那批号共同转的原帖，一定有转发可抓（案卷 §1 同文簇也是靠它）。
                _seed_mids = []
                try:
                    for _r3 in db["posts"].find(
                            {"topic": word, "topic_rel": {"$ne": False},
                             "seed": {"$ne": ""}}, {"seed": 1}).limit(40):
                        _sd = str(_r3.get("seed") or "")
                        if _sd:
                            _seed_mids.append(_sd)
                except Exception as e:
                    safe.skip(__file__, e)
                    pass
                return {"mid": mid, "kind": "case", "bucket_at": _b.get("t"),
                        "n_uids": len(_uids), "uids": _uids, "batch_uids": [],
                        "mids": list(dict.fromkeys([mid] + _mids + _seed_mids))}
        except Exception as e:
            safe.skip(__file__, e)
            pass
    if not mid:
        # 再说一遍「这批号是转发型」的情况：posts 里带 seed 的行，seed 就是它们共同转的原帖。
        # 这一条最可靠（案卷的 §1 就是靠它），而且这类 seed 一定是有转发的。
        try:
            _r2 = db["posts"].find_one(
                {"topic": word, "topic_rel": {"$ne": False}, "seed": {"$ne": ""}},
                {"seed": 1}, sort=[("when_ts", -1)])
            _sd = str((_r2 or {}).get("seed") or "")
            if _sd:
                return {"mid": _sd, "kind": "seed", "bucket_at": None, "n_uids": 0,
                        "uids": [], "batch_uids": [], "mids": [_sd]}
        except Exception as e:
            safe.skip(__file__, e)
            pass
    if not mid:
        return {}
    return {"mid": mid, "kind": anc.get("kind"), "bucket_at": anc.get("bucket_at"),
            "n_uids": anc.get("n_uids"), "uids": [str(x) for x in (anc.get("uids") or [])],
            "batch_uids": [str(x) for x in ((det.get("batch") or {}).get("batch_uids") or [])]}


SMALL_TOTAL = 200          # 转发总数 ≤ 这个数就把整条链翻完（对账要能看到最早那批号）
MAX_PAGES_DEEP = 25



def _anchor_posts(db, word: str, mid: str, days: int = 14, limit: int = 300) -> list[dict]:
    """锚点周边样本：锚点帖本身 + 本议题里转发它的行（库里已有，零请求）。

    为什么需要：buzz 原来的样本是**现抓搜索**的 30 来条，和案卷（库里该议题的帖）
    没有交集 —— 于是「五个带货号同发同一段」这种最该出现的簇永远不在 buzz 的样本里
    （2026-11-28 用户实测：卫生巾 31 条聚成 31 簇，全是个人号）。这里把锚点那一簇补进去，
    §2 才可能聚出「同一件事」。不替换原样本，只追加并去重（各段口径仍写着样本量）。
    """
    cut = _time.time() - days * 86400
    out, seen = [], set()
    for coll, key in (("posts", "topic"), ("hot_posts", "word")):
        q = {key: word, "$or": [{"mid": str(mid)}, {"seed": str(mid)}]}
        try:
            rows = list(db[coll].find(q).limit(limit))
        except Exception:                                    # noqa: BLE001
            rows = []
        for r in rows:
            if r.get("topic_rel") is False:
                continue
            t = float(r.get("when_ts") or r.get("ts") or 0)
            if t and t < cut:
                continue
            _m = str(r.get("mid") or r.get("id") or "")
            if not _m or _m in seen:
                continue
            seen.add(_m)
            out.append({"mid": _m, "sort": "anchor",
                        "uid": str(r.get("uid") or ""), "name": r.get("name") or "",
                        "followers": _num(r.get("followers")),
                        "likes": int(r.get("likes") or 0),
                        "reposts": int(r.get("reposts") or 0),
                        "comments": int(r.get("comments") or 0),
                        "when": t, "text": (r.get("text") or "").strip(),
                        "tags": r.get("tags") or [], "pic_num": int(r.get("pic_num") or 0)})
    return out


def _reconcile(cli, anchor: dict, db=None, max_pages: int = 6) -> dict:
    """在案卷锚点上抓一次转发链，两边用同一份边做对账。"""
    from src import diffusion as DF
    get_json = getattr(getattr(cli, "s", None), "get_json", None) or cli.get_json
    ch, edges = {}, []
    for _m in (anchor.get("mids") or [anchor["mid"]]):
        try:
            ch = DF.fetch_chain(get_json, _m, max_pages=max_pages)
        except Exception as e:
            safe.skip(__file__, e)
            continue
        edges = ch.get("edges") or []
        if edges:
            anchor = dict(anchor, mid=_m)
            # repostTimeline 第 1 页是**最新**的转发。案卷那批号往往是一两天前齐发的，
            # 只看第 1 页永远对不上（实测 48 条转发只取到最新 10 条 → 重合 0）。
            # 总量小（≤SMALL_TOTAL）时把整条链翻完，对账才有意义。
            _tot = int(ch.get("total") or 0)
            _ps = max(1, int(ch.get("psize") or 10))
            if 0 < _tot <= SMALL_TOTAL:
                _need = min(MAX_PAGES_DEEP, -(-_tot // _ps))
                if _need > 1:
                    try:
                        ch = DF.fetch_chain(get_json, _m, max_pages=_need)
                        edges = ch.get("edges") or edges
                    except Exception as e:
                        safe.skip(__file__, e)
                        pass
            break
    who = set(str(e.get("uid")) for e in edges if e.get("uid"))
    case_uids = set(anchor.get("uids") or []) | set(anchor.get("batch_uids") or [])
    # 锚点是「那批号共同转的原帖」时，案卷那批号应该从库里取「seed = 这条」的号，
    # 而不是拿案卷卡里另一簇的 4 个号来比 —— 否则「重合 0」是定义不同，不是事实。
    if db is not None:
        try:
            _u = [str(x.get("uid")) for x in db["posts"].find(
                {"seed": anchor["mid"]}, {"uid": 1}).limit(400) if x.get("uid")]
            if _u:
                case_uids = set(_u)
        except Exception as e:
            safe.skip(__file__, e)
            pass
    fans = sorted([_num(e.get("fans")) for e in edges]) or [0]
    small = sum(1 for f in fans if f < 500)
    # 齐发那一分钟：用案卷记的 bucket_at（秒级），取该分钟内的边
    def _ts_of(v):
        """锚点的时间可能是秒级 float，也可能是微博的 `when` 字符串
        （`Fri Nov 20 03:12:36 +0800 2026`）—— 直接 float() 会 ValueError，
        整个对账段就静默失败了（表现成「用户看不到对账」）。"""
        if isinstance(v, (int, float)):
            return float(v)
        if not v:
            return 0.0
        # 唯一实现（R4/R27）：微博串、epoch、ISO 都由 times 认，别再各写一份。
        _t2 = T.pub_ts({"when": v})
        if _t2 > 0:
            return _t2
        try:
            return float(v)
        except Exception:                                # noqa: BLE001
            return 0.0

    at = _ts_of(anchor.get("bucket_at"))
    # 「同一分钟最多几个号」不能用案卷的 bucket_at 去比：
    # 锚点常是 seed（转发型），案卷那一分钟记的是**发帖**时间，和转发时间不在一条轴上
    # （实测恒 0）。改成直接在链上找最挤的一分钟 + 最早 12 条的跨度。
    by_min: dict[int, set] = {}
    for e in edges:
        _t = float(e.get("at") or 0)
        if _t:
            by_min.setdefault(int(_t // 60), set()).add(str(e.get("uid")))
    peak = max([len(v) for v in by_min.values()] or [0])
    _ts_sorted = sorted([float(e.get("at") or 0) for e in edges if e.get("at")])
    first_span = ((_ts_sorted[min(11, len(_ts_sorted) - 1)] - _ts_sorted[0]) / 60.0) if len(_ts_sorted) > 1 else 0.0
    return {
        "mid": anchor["mid"], "n_edges": len(edges), "n_uids": len(who),
        "total": ch.get("total"), "pages": ch.get("pages"), "complete": ch.get("complete"),
        "fans_median": fans[len(fans) // 2], "small_share": round(small / len(fans), 3),
        "overlap": len(who & case_uids), "case_n": len(case_uids),
        "minute_peak": peak, "first_span_min": round(first_span, 1), "edges": edges,
    }


def _spread_from_edges(db, anchor: dict, edges: list[dict]) -> dict:
    """用**锚点链的边**直接算 §2.5 扩散分层与 §2.6 转发者画像。

    为什么不另抓：`audience.collect()` 是「从这批帖里挑转发最多的 N 条各抓一页」，
    抓到的转发者跟案卷那批号没关系（2026-11-28 用户要求三张卡共用同一份样本）。
    锚点链已经是同一条原帖的转发，分层和画像直接在这上面算，两张卡的号能对上。
    """
    from src.evidence import audience as AU
    if not edges:
        return {}
    items = [{"uid": str(e.get("uid") or ""), "fans": e.get("fans"),
              "t": e.get("at"), "gender": e.get("gender") or "?"} for e in edges]
    # 原帖发布时刻：优先库里的 when_ts，其次链上最早那条转发（退化成「相对最早」）
    origin = 0.0
    try:
        for coll in ("posts", "hot_posts"):
            r = db[coll].find_one({"mid": anchor["mid"]}, {"when_ts": 1, "ts": 1})
            if r:
                origin = float(r.get("when_ts") or r.get("ts") or 0.0)
                if origin:
                    break
    except Exception as e:
        safe.skip(__file__, e)
        pass
    ts = [x["t"] for x in items if x.get("t")]
    anchor_kind = "原帖发布时刻"
    # 拿到的 when_ts 可能是「抓取时间」或那条转发本身的时间，比转发还晚 → 延迟变负数，
    # 45 条边只有 6 条落进分层（实测）。所以只要它比最早一条转发还晚，就退回用最早转发当参照。
    if ts and (not origin or origin > min(ts) - 1):
        origin = min(ts)
        anchor_kind = "链上最早一条转发（库里的时间比转发还晚，只能相对比）"
    elif not origin and ts:
        origin = min(ts)
        anchor_kind = "链上最早一条转发"
    lay = AU.layers(items, origin) if origin else []
    return {
        "used": [{"mid": anchor["mid"], "name": anchor.get("name") or "案卷锚点",
                  "reposts": len(edges), "picked": len(edges)}],
        "layers": lay,
        "audience": AU.audience(items),
        "items": items,
        "_origin_kind": anchor_kind, "_origin": origin,
    }


def _crew_of(*spreads) -> dict:
    """「谁在团建」：同批注册 + 同套话术（见 src/evidence/crew.py）。

    转发者 ID 要**合并多个来源**：锚点链（`spread["items"]`）常常只有 1 条边
    （接口只给最新一页），而 §2.6 的样本来自 `audience.collect` 的回退路径。
    只认前者会得出「1 个号，无组织痕迹」这种假结论（2026-12-01 实测）。
    """
    from src.evidence import crew as CW
    from src.evidence import demog as DG0
    edges = []
    uids = []
    for sp in spreads:
        if isinstance(sp, list):
            edges = sp
            continue
        if not isinstance(sp, dict):
            continue
        for x in (sp.get("items") or []):
            u = str(x.get("uid") or "")
            if u:
                uids.append(u)
    uids = list(dict.fromkeys(uids))
    if not uids:
        return {}
    cache = DG0.load_cache()
    batch = CW.same_batch(uids, cache)
    words = CW.same_words([{"uid": e.get("uid"), "text": e.get("text")} for e in (edges or [])])
    return {"batch": batch, "words": words, "lines": CW.lines(batch, words)}


def _topup_domains(cli, spread: dict, cap: int = 12) -> dict:
    """出卡前给**这张卡的转发者**补领域画像（第 1 问的收尾）。

    为什么放在这里：领域画像要逐号翻一页博文（1 请求/号），全局补料任务
    （`cards_watch --domains-every`）按运气轮转，轮到这张卡可能是三天后；
    而卡片渲染只读缓存 → §2.6 长期印「没核到」。这里按需补，最多 `cap` 个号。
    """
    from src.evidence import domains as DMS
    from src import domain_profile as DP
    uids = [str(x.get("uid")) for x in ((spread or {}).get("items") or []) if x.get("uid")]
    if not uids:
        print("  领域补料：跳过（这一跑没有转发者样本）")
        return {"n": 0, "n_total": 0}
    cache = DMS.load()
    miss = [u for u in dict.fromkeys(uids) if not (DMS.one(cache, u) or {}).get("domains")]
    if not miss:
        print("  领域补料：%d 个转发者都已有领域画像（缺 0）" % len(uids))
        return {"n": 0, "n_total": len(uids), "hit": 0}
    # 传的是 get_json，不是 cli 对象：`DP.verify(get_json, …)` 内部 `get_json(url)`
    # 直接调用，传 cli 会抛 TypeError 被 `_page_texts` 吞掉 → 全部记成 ns=0
    # （2026-12-01 实测：卡片仍印「0 / 17」，缓存里多出 10 条空记录）。
    get_json = getattr(getattr(cli, "s", None), "get_json", None) or cli.get_json
    try:
        res = DP.verify(get_json, miss[:max(0, cap)], cap=cap)
    except Exception as e:                               # noqa: BLE001
        print("  领域补料失败：%s: %s" % (type(e).__name__, e))
        return {"n": 0, "n_total": len(uids), "err": str(e)[:60]}
    print("  领域补料：%d / %d 个转发者（缺 %d）" % (res.get("n", 0), len(uids), len(miss)))
    return res


def _topup_comments(db, cli, rows, n: int) -> int:
    """给卡内评论最多的 N 条帖各抓 1 页评论，写进 monitor.comments。

    复用 `scripts.comment_probe.probe_one`（它同时写 comment_probe 一行，无害）。
    返回写入的评论条数；任何异常只打印，不阻断出卡。
    """
    if n <= 0 or not rows:
        return 0
    try:
        from scripts.comment_probe import probe_one
    except Exception as e:                                          # noqa: BLE001
        print("  ! 定向抓评论不可用：%s" % e)
        return 0
    picked = sorted(rows, key=lambda p: -(int(p.get("comments") or 0)))[:n]
    got = 0
    for p in picked:
        if not p.get("mid"):
            continue
        try:
            r = probe_one(db, cli, {"mid": p["mid"]}, pages=1, prof=0) or {}
            got += int(r.get("n") or 0)
        except Exception as e:                                      # noqa: BLE001
            print("  ! 抓评论失败 %s: %s: %s" % (p["mid"], type(e).__name__, e))
    print("  定向抓评论：%d 条帖 → %d 条评论" % (len(picked), got))
    return got


def main() -> int:
    ap = argparse.ArgumentParser(description="明星/词条营销证据卡")
    ap.add_argument("--slow", action="store_true",
                    help="跑全部补料（转发链/评论/属性/注册日/领域），单卡 15 分钟以上")
    ap.add_argument("--word", required=True)
    ap.add_argument("--pages", type=int, default=3)
    ap.add_argument("--no-write", action="store_true")
    ap.add_argument("--no-contrast", dest="no_contrast", action="store_true",
                    help="不生成 §0.6 对抗性对照段（默认生成，与定时链路一致）")
    ap.add_argument("--layers", action="store_true",
                    help="抓转发链，出「扩散分层 + 转发者画像」（每条帖 1 页 × 3 条）")
    # 默认 20 条帖（2026-12-02 用户：「扩散分层的抽样帖，能再提高点数量吗？比如 20」）。
    # 成本：每帖 1 页 ≈ 1 个请求 → 多 17 个请求；但 3 条帖算出来的「分层」样本太薄，
    # 一层只有个位数转发时，比例（85% 小号之类）完全靠运气。
    ap.add_argument("--layer-mids", type=int,
                    default=int(os.environ.get("BUZZ_LAYER_MIDS", "20")),
                    help="抓几条帖的转发链（默认 20，至少覆盖 50 条转发才谈得上分层）")
    # 代码用 getattr(args, "layer_pages", 1) 兜底却没声明 → 传 --layer-pages 报 unrecognized（2026-11-25）
    ap.add_argument("--layer-pages", type=int, default=1, help="每条帖翻几页转发")
    # 出卡时给卡内帖子定向抓评论（默认 0 = 不抓）。为什么需要：`monitor.comments`
    # 里的评论来自 cprobe 的选帖，与 buzz 卡样本从不重叠 —— 实测四张卡 290 条帖
    # 「有评论的帖 0 条」，因果账本的「评论通道」永远是空的（2026-12-06）。
    # 2026-12-11：默认 0 → 6。情绪段门槛是 50 条可判文本，实测 0 帖时只有
    # 发帖正文 17~39 条，永远判「样本不足」；6 帖约 60~90 条才够出比例。
    ap.add_argument("--comment-mids", type=int,
                    default=int(os.environ.get("BUZZ_COMMENT_MIDS", "6")),
                    help="给卡内前 N 条帖各抓 1 页评论（每帖 ~1 请求）")
    ap.add_argument("--no-comments", dest="no_comments", action="store_true",
                    help="不抓评论区（默认抓首页 1 页 × 2 帖，补 §2.7 的评论层）")
    ap.add_argument("--demand", action="store_true",
                    help="抓评论区，量「谁在为它花钱」（交易词/意愿词/说话者画像）")
    ap.add_argument("--demand-mids", type=int, default=5, help="抓几条帖的评论区")
    ap.add_argument("--demand-pages", type=int, default=2, help="每条帖翻几页评论")
    ap.add_argument("--no-domains", action="store_true",
                    help="不给出卡前的转发者领域补料（默认补，最多 12 个号）")
    ap.add_argument("--dom-cap", type=int, default=12,
                    help="出卡前最多补几个转发者的领域画像")
    ap.add_argument("--demog", action="store_true",
                    help="给评论者/转发者采性别与粉丝属性（每号 1.2 秒）")
    ap.add_argument("--demog-cap", type=int, default=30)
    ap.add_argument("--reg", action="store_true",
                    help="核注册日（批次注册：同一天建的号）")
    ap.add_argument("--reg-budget", type=int, default=40, help="最多核多少个号的注册日")
    ap.add_argument("--deep", action="store_true",
                    help="深度模式：转发链 3 页×5 帖、评论 4 页×5 帖，并报意愿指数的历史百分位")
    args = ap.parse_args()
    # 交互式出卡：先给自己补 20 个令牌（见 src/ratelimit.py::burst 的注释）。
    # 后台（cards_watch 传 WF_DAEMON=1）一律不补，否则每次批量都会抢走别的车道。
    if os.environ.get("WF_DAEMON") != "1":
        from src import ratelimit as _RL
        _RL.burst("card", int(os.environ.get("WF_CARD_BURST", "20")), why="interactive")

    # ── 快速模式（默认）────────────────────────────────────────────
    # 一张卡跑 15 分钟的原因是尾部串行补料（锚点链/12 个号领域/注册日/属性），
    # 全走 card 车道约 7 秒/请求；而卡片正文的前三节根本不依赖它们。
    # 所以默认只出「能出的那部分」，补料交给 `bash mongo.sh fill --uid <卡片编号>`。
    if not args.slow:
        for _k in ("layers", "demog", "reg", "demand"):
            setattr(args, _k, False)
        args.no_comments = True
        args.no_domains = True
        # 这两个是「默认开着」的开关（后面有 `if not args.no_layers: args.layers = True`
        # 和 `if not args.no_demog: args.demog = True`），只清 args.layers 会被立刻打回去。
        args.no_layers = True
        args.no_demog = True
        print("  快速模式：跳过转发链/评论/属性/注册日/领域补料"
              "（要全量加 --slow，或出卡后 bash mongo.sh fill --uid <卡片编号>）")
    if args.deep:
        args.layers = args.demand = True
        args.layer_pages = 3
        args.layer_mids = max(args.layer_mids, 5)
        args.demand_mids = max(args.demand_mids, 5)
        args.demand_pages = max(args.demand_pages, 4)
        args.pages = max(args.pages, 4)
        print("深度模式：转发链 3 页 × %d 帖、评论 %d 页 × %d 帖"
              % (args.layer_mids, args.demand_pages, args.demand_mids))

    _anc: dict = {}
    _rec: dict = {}
    _day = _time.strftime("%Y%m%d")      # 案卷互引/对账都要用它，必须比两段都早
    print("抓取「%s」…" % args.word)
    d = HP.probe(args.word, pages=args.pages)
    print("  样本 %d 条" % d["n"])
    db = MongoStore(default_uri(), default_db()).db
    # 与案卷用同一份证据：锚点一致 → 两边对账（而不是各说各的，2026-11-28 用户要求）
    try:
        _anc = _anchor_of(db, args.word, _day, cheap=not args.slow)
        if _anc:
            _cli2 = locals().get("cli") or HP._client(_cfg())
            # 对账要抓锚点那条帖的整条转发链（小帖顺序翻页、大帖二分探深页）——
            # 这是快速模式下最贵的一步（实测一张卡卡在这里几分钟），默认跳过：
            # 链上有多少边不影响 §0/§1/§2 的判断，只影响「与案卷重合几号」这一行。
            _rec = _reconcile(_cli2, _anc, db=db) if args.slow else {}
            d.setdefault("link_case", {})["recon"] = _rec
            # 把锚点那一簇补进样本：否则「五个带货号同发同一段」永远不在 buzz 样本里
            _ap = _anchor_posts(db, args.word, _anc.get("mid") or "")
            if _ap:
                d["anchor_posts"] = _ap
                print("  锚点周边样本 %d 条（库里同一议题 + 同一条原帖）" % len(_ap))
            if not _rec:
                print("  锚点对账：快速模式跳过（要跑加 --slow）")
            elif not _rec.get("n_edges"):
                # 0 边时印「与案卷 0 号重合 / 最挤一分钟 0 号」只会让人以为「没有协同」，
                # 真相多半是接口没返回（老帖的转发时间线会关）。分开说。
                print("  锚点对账：这条锚点帖没取到转发边（接口没给，通常老帖时间线已关闭），跳过对账")
            else:
                print("  锚点对账：链上 %d 边 / %d 号 · 与案卷 %d 号重合 %d · 最挤一分钟 %d 号" % (
                    _rec["n_edges"], _rec["n_uids"], _rec["case_n"], _rec["overlap"],
                    _rec.get("minute_peak") or 0))
    except Exception as _e:                                       # noqa: BLE001
        print("  锚点对账失败：%s: %s" % (type(_e).__name__, _e))
    spread = {}
    # §2.5/§2.6 默认用**锚点链的边**（和案卷同一份样本），拿不到锚点才退回另抓 3 帖转发链。
    if _anc and _rec and _rec.get("n_edges"):
        try:
            spread = _spread_from_edges(db, _anc, _rec.get("edges") or [])
            if spread:
                print("  转发链：锚点链 %d 条边（%s）" % (
                    _rec.get("n_edges"), spread.get("_origin_kind")))
        except Exception as e:                               # noqa: BLE001
            print("  锚点链转 spread 失败：%s: %s" % (type(e).__name__, e))
            spread = {}
    if not spread and not getattr(args, "no_layers", False):
        args.layers = True
        # 默认 2 帖、1 页：足够填 §2.5 扩散分层与 §2.6 转发者画像，成本 2~6 个请求
        if not getattr(args, "layer_mids", None):
            args.layer_mids = int(os.environ.get("BUZZ_LAYER_MIDS", "20"))
        if not getattr(args, "layer_pages", None):
            args.layer_pages = 1
    if getattr(args, "comment_mids", 0):
        # 必须在 build 之前：因果账本的「评论通道」直接从 monitor.comments 读，
        # 抓完再 build 才有数据（顺序反了会印「评论没采到」）。
        try:
            _cli = locals().get("cli") or HP._client(HP._cfg())
            _topup_comments(db, _cli, d.get("posts") or [], args.comment_mids)
            cli = _cli
        except Exception as e:                      # noqa: BLE001
            print("  定向抓评论失败：%s: %s" % (type(e).__name__, e))
    if args.layers:
        try:
            from src.config import load as _load
            cli = HP._client(HP._cfg())
            spread = AU.collect(cli, d["posts"], pages=getattr(args, "layer_pages", 1),
                                top=args.layer_mids, adaptive=True)
            print("  转发链：%d 条帖 · %d 次转发" % (
                len(spread.get("used") or []), (spread.get("audience") or {}).get("n", 0)))
        except Exception as e:                      # noqa: BLE001
            print("  转发链抓取失败：%s: %s" % (type(e).__name__, e))
    dem = {}
    # 评论区默认抓「首页 1 页 × 2 帖」：§2.7「谁在为它花钱」原来拿发帖层正文里的交易词
    # 当代理，那个不是评论区行为；真钱味是评论区里有没有人接「哪里买 / 私我」。
    # 成本 2~4 个请求，走 card 车道。
    _pages = args.demand_pages if args.demand else 1
    _top = args.demand_mids if args.demand else 2
    if args.demand or not args.no_comments:
        try:
            cli = locals().get("cli") or HP._client(_cfg())
            dem = DM.demand(cli, d["posts"], pages=_pages, top=_top,
                            is_commerce=lambda p: any(w in (p.get("text") or "")
                                                     for w in AC.COMMERCE))
            cm, ct = dem.get("commerce") or {}, dem.get("content") or {}
            print("  评论：商业帖 %d 条（交易词 %.0f%%）· 内容帖 %d 条（交易词 %.0f%%）" % (
                cm.get("n", 0), cm.get("transact_share", 0) * 100,
                ct.get("n", 0), ct.get("transact_share", 0) * 100))
        except Exception as e:                          # noqa: BLE001
            print("  评论区抓取失败：%s: %s" % (type(e).__name__, e))
    dg = {}
    if not getattr(args, "no_demog", False):
        args.demog = True
    if args.demog:
        cli = locals().get("cli") or HP._client(HP._cfg())
        from src.evidence import demog as DG
        uids = [x.get("uid") for x in ((dem or {}).get("commenters") or [])]
        uids += [x.get("uid") for x in ((spread or {}).get("items") or [])]
        uids = [u for u in uids if u]
        try:
            cache = DG.load_cache()
            got = DG.harvest(cli.s.get_json, uids, cap=args.demog_cap, cache=cache)
            # 生日/属地要另一个接口，且**必须带 Referer: https://weibo.com/**
            # （带 m.weibo.cn 一律 403，与账号无关——2026-11-25 实测两个号同结论）
            # profile_detail() 自己拼 URL、自己带 extra_headers，这里只要把 get_json 传进去。
            # 别再套一层 `lambda uid: ... % uid` —— 它拿到的第一个参数是**完整 URL**（踩过）。
            dget = cli.s.get_json
            det = DG.harvest_details(dget, [g["uid"] for g in got if g.get("ok")],
                                     cap=args.demog_cap, cache=cache)
            dg = DG.summarize(got, det)
            DG.save_cache(cache)
            print("  属性：问到 %d 个号 · 女 %.0f%% · 生日 %d/%d · 属地 %d 种" % (
                dg["n"], 100 * (dg.get("female_share") or 0),
                round((dg.get("birthday_share") or 0) * (dg.get("n_detail") or 0)),
                dg.get("n_detail") or 0, len(dg.get("ip") or {})))
        except Exception as e:                     # noqa: BLE001
            print("  属性采集失败：%s: %s" % (type(e).__name__, e))
    rg = {}
    if args.reg:
        from src.evidence import regday as RD
        cli2 = locals().get("cli") or HP._client(HP._cfg())
        accts = [{"uid": str(x.get("uid") or ""), "name": x.get("name"),
                  "fans": x.get("followers")} for x in d["posts"]]
        uids = [a["uid"] for a in accts if a["uid"]]
        try:
            cache = V.load_cache()
            pend = RD.missing(accts, cache)
            RD.harvest(pend, cli2.s.get_json, cache, budget=args.reg_budget)
            V.save_cache(cache)
            gs = RD.groups(accts, cache)
            checked = sum(1 for u in uids if (cache.get(u) or {}).get("reg_day"))
            rg = {"groups": gs, "checked": checked, "total": len(uids)}
            print("  注册日：核了 %d/%d 个号 · 同批 %d 组" % (checked, len(uids), len(gs)))
        except Exception as e:                     # noqa: BLE001
            print("  注册日核验失败：%s: %s" % (type(e).__name__, e))
    # 量虚度：账号级贴标行为（与词条类型无关，见 src/evidence/tagstuff.py）
    stuffed = {}
    try:
        from src.evidence import tagstuff as TS
        uids = TS.flagged_uids(db, 24)
        if uids:
            stuffed = TS.stuffed_share(db, d["kw"], uids, 24)
    except Exception as e:
        print(f"[warn] 贴标率算不出来：{type(e).__name__}: {e}")
    # 诊断：这三层的人数决定 §2.8 有没有内容（曾出现「抓到了 18 转发但卡里 0 号」）。
    # 2026-12-11：卡上的转发/评论层现在还会用库里已有的数据补（`buzz._layer_rows_from_db`），
    # 所以这里印的是「抓来的原始输入」，与卡上人数不一定相等 —— 补了多少在下一行印。
    print("  触达层输入：发帖 %d · 转发 %d · 评论 %d · 属性号 %d" % (
        len(d.get("posts") or []), len((spread or {}).get("items") or []),
        len((dem or {}).get("commenters") or []), (dg or {}).get("n") or 0))
    # 与同词条的案卷互引：buzz 讲「词条」，案卷讲「一分钟」，两张卡原来互不相认。
    # 这里只做一个指针 + 一句「为什么两份样本对不上」，不复制案卷内容。
    try:
        _root = Path(__file__).resolve().parents[1]
        _day = _time.strftime("%Y%m%d")
        _cp = _root / "article" / "evidence" / _day / ("case-%s.md" % args.word)
        if True:
            _mid = ""
            try:
                _row = db["spam.%s" % _day].find_one({"topic": args.word, "module": "spam"})
                _mid = str((((_row or {}).get("detail") or {}).get("anchor") or {}).get("seed") or "")
            except Exception as e:
                safe.skip(__file__, e)
                pass
            # **合并**而不是覆盖：`recon`（对账结果）是前面算好放进去的，
            # 这里直接赋值会把它整段抹掉 —— 卡上就只剩互引段落、没有对账表（2026-11-28 实测）。
            _lc0 = d.setdefault("link_case", {})
            _lc0.update({
                "path": str(_cp.relative_to(_root)),
                "mid": _mid,
                "why": "先在案卷里确认「这一分钟是不是同一批人齐发」；确认了再回本卡看"
                       "「这个词条整体的小号占比与钱味」，否则本卡的数字会被当成同一件事的统计。",
            })
    except Exception as _e:                                       # noqa: BLE001
        print("  案卷互引失败：%s: %s" % (type(_e).__name__, _e))
    c = buzz.build(d, db=db, spread=spread, dem=dem, demog=dg, reg=rg, stuffed=stuffed)
    # 意愿指数：先算，再记台账，再把百分位写回卡片
    from src.evidence import iscale as IS
    _pool = (dem.get("content") or {}) if (dem.get("content") or {}).get("n") else (dem.get("commerce") or {})
    _ix = DM.index(_pool)
    if _ix.get("score") is not None:
        try:
            IS.record(args.word, _ix["score"], _ix["transact"], _ix["desire"], _pool.get("n") or 0)
            _pct, _n = IS.pct(_ix["score"])
            c["index_pct"], c["index_n"] = _pct, _n
            print("  意愿指数 %d/100（%s）%s" % (
                _ix["score"], _ix["band"],
                ("· 历史排第 %d 百分位（%d 张卡）" % (_pct, _n)) if _pct is not None
                else ("· 台账样本 %d 张，不足 8 张不给百分位" % _n)))
        except Exception as e:                          # noqa: BLE001
            print("  指数台账写入失败：%s: %s" % (type(e).__name__, e))

    gram = c.get("name_gram") or ""
    if c["shill"].get("hit") and gram:
        verdict = "粉丝团控评／打投形态"
    elif c["shill"].get("hit"):
        verdict = "商业投放迹象"
    else:
        # 只有「≥3 个号 + 10 分钟内」才算同模板齐发；零星同稿是转载，不是协同
        verdict = "未发现协同"
    if c["shill"].get("hit"):
        scale = "%d 号 · %s 分钟同栈" % (len(c["group"]), c.get("span_min", "-"))
    else:
        # 2026-12-02 用户看到「未发现协同 · 规模 0 号」以为没采到样本。
        # 「0 号」说的是齐发组为 0，不是样本为 0 —— 这里改成如实写样本量。
        _ps = c.get("sample") or c.get("posts") or []
        _nu = len({str(p.get("uid")) for p in _ps if p.get("uid")})
        scale = ("%d 帖 / %d 号（无齐发组）" % (len(_ps), _nu)) if _ps else "无样本"

    # 唯一出口（R23）：对照段/默认开关都由 `pipeline` 决定，本脚本只声明「这次要不要」。
    # 2026-11-29 之前这里自己算 contrast，与定时链路各写一遍默认值 → 同一天两张卡不一样。
    # 2026-12-01：`_rows` 只在「读库」分支里定义过，走「现抓」分支时不存在
    # （`NameError: name '_rows' is not defined`，非遗卡触发）。样本统一从 c 里取。
    # 领域画像：转发者优先，缺多少补多少（最多 12 个号），失败不影响出卡。
    if not getattr(args, "no_domains", False):
        # 两处都要看：先抓分支的 `spread`、读库分支的 `c["spread"]`；
        # 只认前者会「跳过」，卡片就一直是「没核到（0 / N）」（2026-12-01 踩过）。
        _sp = spread or (c.get("spread") or {})
        _cli3 = locals().get("cli") or HP._client(HP._cfg())
        c["domains_up"] = _topup_domains(_cli3, _sp, cap=getattr(args, "dom_cap", 12))
        # "crew" 由 buzz.build 自己算（见该文件注释），脚本不再插手
        _cw = c.get("crew") or {}
        _bt, _wd = (_cw.get("batch") or {}), (_cw.get("words") or {})
        print("  团建：转发者 %d · 注册日已知 %d · 话术骨架簇 %d 个号" % (
            _cw.get("n_uids") or 0, _bt.get("n_known") or 0, _wd.get("n_uids") or 0))

    # c["sample"] 是 build 里存的全样本（§1.5/§2.5 用的就是它）；
    # 只认 c["posts"] 会拿到空表 → 总闸印成「样本不足（0 条）」而卡上明明有 23 帖（2026-12-02 实测）。
    _sig_rows = (c.get("sample") or c.get("posts") or c.get("anchor_posts") or [])
    c["sig"] = SG.signals(_sig_rows)
    # 卡片日期固定为「今天」：buzz 卡的正文里全是证据帖的发布时间，
    # 若让 PL.build 从证据里推断日期，一张关于 3 天前事件的卡会落到 3 天前的目录，
    # 当天的 index 与目录结构就跟不上（用户看到的是「今天没出卡」）。
    import datetime as _dt
    _at = _dt.datetime.now(_dt.timezone(_dt.timedelta(hours=8)))
    card = PL.build("buzz", args.word, c, verdict, scale, at=_at,
                    contrast=not getattr(args, "no_contrast", False))
    # 卡上实际的三层号数（含上面从库里补的转发/评论），与上一行「抓到的输入」分开印，
    # 否则会读成「抓了 72 条评论但卡上 0」（2026-12-11 用户就是被这一对数字困住的）。
    try:
        _ts = ((c.get("reach") or {}).get("tiers") or {})
        print("  触达层成卡：发帖 %d · 转发 %d · 评论 %d"
              % ((_ts.get("发帖") or {}).get("n_uids") or 0,
                 (_ts.get("转发") or {}).get("n_uids") or 0,
                 (_ts.get("评论") or {}).get("n_uids") or 0))
    except Exception as e:                                   # noqa: BLE001
        print("[warn] 触达层成卡读数失败：%s: %s" % (type(e).__name__, e))
    # 记一张「卡片边上记录」：这张卡里出现过的号 + 重建命令。
    # 出卡时画像常常没补齐（15 分钟里有 10 分钟在逐个问主页），事后用
    # `python -m scripts.card_fill --uid <uid> --rebuild` 补完再重建同一张卡。
    try:
        _ru = [str(x.get("uid")) for x in ((c.get("spread") or {}).get("items") or []) if x.get("uid")]
        _uids = list(dict.fromkeys(
            _ru
            + [str(x.get("uid")) for x in ((c.get("demand") or {}).get("commenters") or []) if x.get("uid")]
            + [str(p.get("uid")) for p in (c.get("sample") or c.get("posts") or []) if p.get("uid")]))
        CID.save(CID.uid_of("buzz", args.word), {
            "kind": "buzz", "subject": args.word, "uids": _uids,
            # 转发者单列（2026-12-15）：卡上「转发者画像」只印聚合数不印 uid，
            # 不单列的话 fill 只按 uids 里的发帖/评论者补，转发者的领域永远补不到。
            "reposters": _ru,
            "rebuild": "%s -u -m scripts.evidence_buzz --word \"%s\""
                       % (sys.executable, args.word),
        })
    except Exception as e:                                   # noqa: BLE001
        safe.skip(__file__, e)
    print("  小号 %.0f%% · 大V %.0f%% · 零赞 %.0f%% · 打榜 %s(%d 号) · 同稿组 %d" % (
        c["small_share"] * 100, c["bigv_share"] * 100, c["zero_share"] * 100,
        "命中" if c["shill"].get("hit") else "未命中", len(c["group"]), len(c["dup_groups"])))

    if args.no_write:
        print(card.render()[:800])
        return 0
    mids = [str(x) for g in (c.get("dup_groups") or [])
            for x in (g if isinstance(g, (list, tuple)) else (g.get("mids") or []))][:200]
    p = card.write(db, mids, extra=args.word)
    print("卡片 → %s" % p.relative_to(ROOT))
    print("  词表口径：%s · 规模 %s" % (card.verdict, scale))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
