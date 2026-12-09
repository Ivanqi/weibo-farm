"""级联观测器：给「刚出现的帖」加密采样，攒出可拟合的 n(t) 曲线。

## 为什么单独写一个

要拟合 Hawkes、或者做「前 6 小时预测 24 小时总量」，需要的不是**历史转发记录**，
而是**同一条帖在不同时刻的热度**。现有的 `post_stats` 里只有 19 条帖有 ≥3 个点，
因为回访池（`REVISIT_N=6`）被「最热的先看」占满了：热帖永远排前面，新帖轮不到。

实测过历史转发时刻能不能替代（`when` 是转发者自己的时间，与抓取节奏无关）：

    261 条 ≥5 转发的级联，前 0.5h/1h/3h 的转发条数中位 = 0
    前 1 小时条数 vs 最终条数 Spearman = -0.09（没有信号）

原因：搜索接口按相关度返回**历史爆款**，原帖发布日期横跨 88 天。这些不是级联，
是「一条老帖断断续续被转了一年」的累积。所以早期窗口里什么都没有。

## 它做什么

每 `--every` 秒跑一次，挑「`fetched_at` 在 `--window` 小时内 + 热度 ≥ `--min-heat`」
的帖，按「越年轻越优先、同龄里上次采样最久远优先」排序，取前 `--n` 条，逐条
`statuses/show` 取三个计数，写一个点到 `post_stats`（`n_reposters` 等需要翻转发链，
这里不翻，只有计数）。

    python -m scripts.cascade_watch --loop --every 300 --n 45 --window 6 --gap 240

## 采样密度（2026-11-23 改）

原来是 `--every 600 --n 40 --window 12`，但 12 小时里热度≥100 的帖有 166 条，
一轮 40 条 → 每条帖平均 **48 分钟**才被采到一次。而转发峰在前 1~2 小时，
48 分钟的采样粒度下，指数核 Hawkes 拟合一条缓慢上升的直线，只能给出 n=1.00
的边界解（真实微博分支比多在 0.2~0.7）。这不是模型问题，是采样问题。

现在实测池子：3h 内 48 条 / 6h 内 80 条 / 12h 内 166 条。
取 `--window 6 --n 45 --every 300` → 2 轮覆盖 80 条，每条帖 **约 10 分钟一个点**；
前 3 小时的帖每轮都会被扫到。请求量 45/300s = 0.15 qps（配合 monitor 0.10 qps，
总计 0.25 qps，仍在上限 0.4 之下）。
"""
from __future__ import annotations

import argparse
import datetime
from datetime import timezone as _tz
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("WF_LANE", "cascade")   # 跨进程请求配额的车道

from src.client import WeiboClient                     # noqa: E402
from src.config import load                            # noqa: E402
from src.mongo_store import (MongoStore, default_db, default_uri,  # noqa: E402
                             parse_when)
from src.session import Session                        # noqa: E402
from src import safe

CST = timezone(timedelta(hours=8))
UTC = timezone.utc


def _client(cfg) -> WeiboClient:
    from src.antiban import AccountStore
    store = AccountStore(cfg.path(cfg.get("storage.accounts_file")))
    for st in store.active():
        if not getattr(st, "crawl", True):
            continue
        s = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                          "fingerprint": st.fingerprint})
        s.ensure_m_weibo()
        # 只排除**明确未登录**；`login` 字段缺失（限流时整个字段消失）不等于失效——
        # 2026-11-28 就是因为这里把 None 当 False，cascade 一直起不来。
        if WeiboClient(s).logged_in() is False:
            continue
        return WeiboClient(s)
    raise RuntimeError("没有可用的采集账号（login=false 或未配置）")


def _ts(at) -> float:
    """Mongo 读回来的时序 `at` 是 **naive UTC**，直接 `.timestamp()` 会偏 8 小时
    （被当成本地时间）。这里统一按 UTC 解释，再转成秒。"""
    if at is None:
        return 0.0
    if hasattr(at, "timestamp"):
        if at.tzinfo is None:
            at = at.replace(tzinfo=UTC)
        return at.timestamp()
    return float(at)


def _pub_age_h(r: dict, now: float) -> float:
    """发布到现在多少小时。

    必须用 `when`（微博给出的发布时刻），**不能**用 `fetched_at`：
    搜索接口按相关度返回历史爆款，一条 2020 年的帖今天被我们抓到，
    `fetched_at` 也是「刚刚」—— 用它算年龄会把八个月前的旧帖当成新帖。
    """
    w = parse_when(r.get("when") or "")
    if not w:
        return 1e6            # 没有发布时间就不当新帖
    return max(0.0, (now - w.timestamp()) / 3600)


def _card_rows(db, days: int = 1, cap: int = 2) -> list[dict]:
    """今天出过卡的 buzz/claim 样本 mid（2026-12-03）。

    为什么要有这条来源：卡上「曲线形状 / 首发时序」都读 `post_stats`，而
    `_due()` 一直只按热度挑帖 —— 卡样本里的帖几乎从不被跟踪，于是卡上这些
    段落永远是空的（实测 400 条被跟踪的帖里只有 5 条出自卡样本）。
    这里按「今天出过卡的 mid」补最多 `cap` 条，直接从 `evidence_cards` 读，零请求。
    """
    out: list[dict] = []
    try:
        cards = db.client["monitor"]["evidence_cards"]
        today = time.strftime("%Y%m%d")
        rows = list(cards.find({"day": today}, {"mids": 1, "kind": 1}).limit(80))
        seen: set[str] = set()
        for c in rows:
            for m in (c.get("mids") or []):
                m = str(m)
                if not m or m in seen:
                    continue
                seen.add(m)
                d = db.db["hot_posts"].find_one({"mid": m}, {"mid": 1, "text": 1, "when": 1,
                                                              "when_ts": 1, "uid": 1,
                                                              "likes": 1, "reposts": 1})
                if not d:
                    d = db.db["posts"].find_one({"mid": m}, {"mid": 1, "text": 1, "when": 1,
                                                              "when_ts": 1, "uid": 1})
                if d:
                    out.append(d)
                if len(out) >= cap:
                    return out
    except Exception as e:                                   # noqa: BLE001
        safe.skip(__file__, e)
    return out


def _dwell(db, mids: list[str], hours: float = 2.0, need_points: int = 12) -> dict[str, int]:
    """哪些帖「还没看够」——已开跟、点数不足、且开跟不到 `hours` 小时。

    为什么要这个（2026-12-03）：状态判定要「最近 30 分钟 ≥2 点 + 前 30 分钟 ≥1 点」，
    而实测 11,706 条被跟踪的帖里 5,886 条只有 1~2 个点 —— 每轮换人，没有一条被连续
    看满 2 小时，于是回溯脚本只能判出 1 条样本。这里给「没看够」的帖降门槛，
    让它们在攒够 `need_points` 或超过 `hours` 之前一直留在队列里。
    """
    out: dict[str, int] = {}
    if not mids:
        return out
    now = time.time()
    agg = db.client["monitor"]["post_stats"].aggregate([
        {"$match": {"meta.mid": {"$in": mids}}},
        {"$group": {"_id": "$meta.mid", "n": {"$sum": 1}, "first": {"$min": "$at"}}},
    ])
    for d in agg:
        mid = str(d.get("_id") or "")
        n = int(d.get("n") or 0)
        f = d.get("first")
        if not mid or n >= need_points:
            continue
        try:
            f_ts = (f.replace(tzinfo=_tz.utc) if getattr(f, "tzinfo", None) is None
                    else f).timestamp() if hasattr(f, "timestamp") else float(f)
        except Exception as e:                               # noqa: BLE001
            safe.skip(__file__, e)
            continue
        if now - f_ts <= hours * 3600:
            out[mid] = n
    return out


SLOT_N = int(os.environ.get("CASCADE_SLOT_N", "3"))
# 采样节奏：前 6 次每 2 分钟（看爆发）、7~14 次每 10 分钟（看衰减）、之后每 30 分钟
SLOT_STEPS = ((6, 120), (14, 600), (24, 1800))


def _slot_next(n: int, now: float) -> float:
    for limit, step in SLOT_STEPS:
        if n <= limit:
            return now + step
    return 0.0                                  # 0 = 退役


def _slot_coll(db):
    return db.client["monitor"]["cascade_slots"]


def slot_pick(db, now: float, k: int) -> list[dict]:
    """到点的槽位帖（连续跟踪用）。返回帖子文档，按 next_due 升序。"""
    out: list[dict] = []
    try:
        rows = list(_slot_coll(db).find({"next_due": {"$gt": 0, "$lte": now}})
                    .sort("next_due", 1).limit(max(1, k)))
    except Exception as e:                                   # noqa: BLE001
        safe.skip(__file__, e)
        return out
    for r in rows:
        mid = str(r.get("_id") or "")
        d = db.db["hot_posts"].find_one({"mid": mid}) or db.db["posts"].find_one({"mid": mid})
        if d:
            out.append(d)
        else:                                                # 帖子已查不到，退役
            try:
                _slot_coll(db).update_one({"_id": mid}, {"$set": {"next_due": 0}})
            except Exception as e:                           # noqa: BLE001
                safe.skip(__file__, e)
    return out


def slot_book(db, mids: list[str], now: float) -> None:
    """记一次采样：点数 +1，按节奏排下一次必采时刻。"""
    for m in mids:
        try:
            cur = _slot_coll(db).find_one({"_id": str(m)}) or {}
            n = int(cur.get("n") or 0) + 1
            _slot_coll(db).update_one(
                {"_id": str(m)},
                {"$set": {"n": n, "last": now,
                          "next_due": _slot_next(n, now),
                          "first": cur.get("first") or now}},
                upsert=True)
        except Exception as e:                               # noqa: BLE001
            safe.skip(__file__, e)


def _due(db, window_h: float, min_heat: int, gap_s: float, n: int,
         young_h: float = 3.0, min_heat_fresh: int = 3,
         fresh_share: float = 0.7, max_age_h: float = 6.0,
         focus: int = 0, focus_age_h: float = 2.0) -> list[dict]:
    """挑这一轮该采样的帖：真·新帖优先 → 同龄里上次采得最久远的优先。

    两个偏差是叠在一起的，缺一不可改：
    1. 「最久没采的先采」会让新帖和老帖混在同一队里，而级联的价值集中在头几小时；
    2. 热度门槛（≥100 赞）本身就在筛旧帖 —— 刚发的帖还没攒到 100 个赞。
       实测：被采样过的 400 条帖里，发布到首次采样的延迟中位数是 **76 小时**，
       2 小时以内的只有 5%。这样采出来的「级联」全是老帖缓慢渗出的尾巴，
       Hawkes 拟合只能给出 n=1.00 的边界解（真的爆款没人看着它爆）。
    所以新帖用更低的热度门槛（默认 3），并保证它们占到本轮的 `fresh_share`。
    """
    now = time.time()
    cutoff = now - window_h * 3600
    P = db.client["monitor"]["posts"]
    rows = list(P.find({"fetched_at": {"$gte": cutoff}},
                       {"mid": 1, "topic": 1, "reposts": 1, "comments": 1,
                        "likes": 1, "fetched_at": 1, "when": 1}))
    # 热搜榜里的帖是**正在被讨论**的帖，发布龄中位 28 小时但两小时内发的仍有上百条，
    # 而且 99.9% 我们没抓过（4845 条里只有 3 条进过 posts）。
    # 语料主体是搜索来的历史爆款（发布→首次采样延迟中位 76 小时），
    # 光等 monitor 搜是等不到新帖的，这里把热榜也当采样源。
    seen = {str(r["mid"]) for r in rows}
    for h in db.client["monitor"]["hot_posts"].find(
            {"ts": {"$gte": cutoff}},
            {"mid": 1, "likes": 1, "reposts": 1, "comments": 1,
             "when": 1, "word": 1}):
        mid = str(h.get("mid") or "")
        if not mid or mid in seen:
            continue
        seen.add(mid)
        rows.append({"mid": mid, "topic": h.get("word"),
                     "likes": h.get("likes"), "reposts": h.get("reposts"),
                     "comments": h.get("comments"), "when": h.get("when"),
                     "fetched_at": now})
    if not rows:
        return []
    mids = [str(r["mid"]) for r in rows]
    last: dict[str, float] = {}
    for pt in db.client["monitor"]["post_stats"].find(
            {"meta.mid": {"$in": mids}}, {"meta": 1, "at": 1}):
        mid = str((pt.get("meta") or {}).get("mid") or "")
        if not mid:
            continue
        ts = _ts(pt.get("at"))
        if ts > last.get(mid, 0):
            last[mid] = ts

    fresh, old = [], []
    for r in rows:
        age = _pub_age_h(r, now)
        # 只采真级联：发布超过 max_age_h 的帖不进序列。
        # 实测（2026-11-25）发布→首次采样中位 22.6 小时，采到的全是老帖尾巴，
        # Hawkes 拟合只能给 n=1.00 的边界解、且 MAE 2.007 输给线性外推 0.969。
        if max_age_h > 0 and age > max_age_h:
            continue
        heat = (int(r.get("reposts") or 0) + int(r.get("comments") or 0)
                + int(r.get("likes") or 0))
        # 刚发的帖还没赞，门槛必须降；否则「新」和「热」是互斥条件
        need = min_heat_fresh if age <= young_h else min_heat
        if heat < need:
            continue
        (fresh if age <= young_h else old).append((age, r))

    # 2026-11-26 改优先级：**全量按发布龄升序**，不再先填满「新帖配额」。
    # 起因：6h 内新帖有 672 条，而每轮只采 45 条 —— 旧逻辑先给 age≤young_h 留 70% 名额，
    # 再用「最久没采」补剩余，结果刚发布的高价值帖排在老帖后面，采样点全落在尾巴上。
    # 现在：谁的龄短谁先；同一条帖仍受 gap_s 限制（1 小时内用一半间隔）。
    #
    # 但纯按龄排序会饿死「不够新、又还没采过」的那批：每轮的请求数是**配额定死的**
    # （cascade 车道 0.104 qps，n=90 也要 14 分钟），纯队列尾部的帖永远轮不到。
    # 所以加一条饥饿保护：超过 STARVE_S 没采到的，插到队首。它保证的是
    # 「优先采新帖」，不是「只采新帖」。
    # 2026-11-27「窄而深」：focus>0 时只跟最热的 focus 条（发布 ≤focus_age_h）。
    # 起因（实测）：6 小时内候选 688 条议题帖 + 9,471 条热搜帖，一轮 25 条 →
    # 每帖每小时只有 1 个点（近 1h：300 点 / 290 帖）。Hawkes 要的是「少而密」，
    # 撒胡椒面采出来的还是老帖尾巴。现在改成盯住 8 条，5~7 分钟一个点。
    CARD_SLOTS = int(os.environ.get("CASCADE_CARD_SLOTS", "2"))
    if focus > 0:
        pool = []
        for r in rows:
            age = _pub_age_h(r, now)
            if focus_age_h > 0 and age > focus_age_h:
                continue
            heat = (int(r.get("reposts") or 0) + int(r.get("comments") or 0)
                    + int(r.get("likes") or 0))
            pool.append((heat, age, r))
        pool.sort(key=lambda x: (-x[0], x[1]))
        # 卡样本优先（2026-12-03）：这个分支在下面那条 return 之前就返回，
        # 所以「卡样本优先」必须在这里也接一次，否则 --focus 一开整条逻辑失效。
        keep, seen_mid = [], set()
        for r in slot_pick(db, now, SLOT_N):            # ① 到点的槽位帖最先
            _m = str(r.get("mid") or "")
            if _m and _m not in seen_mid:
                seen_mid.add(_m)
                keep.append(r)
        for r in _card_rows(db, cap=CARD_SLOTS):
            _m = str(r.get("mid") or "")
            if _m in seen_mid:
                continue
            if now - last.get(_m, 0) < gap_s / 2:
                continue
            seen_mid.add(_m)
            keep.append(r)
        _dw = _dwell(db, [str(r["mid"]) for r in rows])
        pool.sort(key=lambda x: (0 if str(x[2].get("mid")) in _dw else 1, -x[0], x[1]))
        for heat, age, r in pool:
            if len(keep) >= focus:
                break
            mid = str(r["mid"])
            if mid in seen_mid:
                continue
            seen_mid.add(mid)
            keep.append(r)
        return keep

    CARD_SLOTS = int(os.environ.get("CASCADE_CARD_SLOTS", "2"))
    STARVE_S = max(1800.0, gap_s * 4)
    cand = fresh + old
    # 卡样本里的帖优先跟：它们才是卡上要展示的对象。
    # 注意：不能只 insert(0) —— 下面那轮 sort 会按 (饥饿, age, last) 重排，
    # age=0 的卡样本会被「发布 ≤3h 的新帖」挤到后面（2026-12-03 实测：插了 3 条，
    # 排完一条不剩）。所以这里单独存一份，最后直接拼到 keep 前面。
    _card = []
    _have = {str(r["mid"]) for _, r in cand if r.get("mid")}
    for r in _card_rows(db, cap=CARD_SLOTS):
        _m = str(r.get("mid") or "")
        if _m and _m not in _have:
            _card.append(r)
            _have.add(_m)
    cand.sort(key=lambda x: (0 if (now - last.get(str(x[1]["mid"]), 0)) >= STARVE_S else 1,
                             x[0],
                             last.get(str(x[1]["mid"]), 0)))

    keep: list[dict] = []
    for r in _card:                                  # 卡样本先占位（受 gap 约束）
        if len(keep) >= n:
            break
        if now - last.get(str(r["mid"]), 0) >= gap_s / 2:
            keep.append(r)
    for age, r in cand:
        if len(keep) >= n:
            break
        if str(r.get("mid") or "") in {str(x.get("mid")) for x in keep}:
            continue
        need = gap_s / 2 if age <= 1.0 else gap_s      # 一小时内的用一半间隔
        if now - last.get(str(r["mid"]), 0) >= need:
            keep.append(r)
    return keep


def one_cycle(db, cli, window_h: float, min_heat: int, gap_s: float,
              n: int, sleep_s: float, young_h: float = 3.0,
              min_heat_fresh: int = 3, fresh_share: float = 0.7,
              max_age_h: float = 6.0, focus: int = 0,
              focus_age_h: float = 2.0) -> tuple[int, int]:
    got = failed = 0
    for r in _due(db, window_h, min_heat, gap_s, n, young_h,
                  min_heat_fresh, fresh_share, max_age_h, focus, focus_age_h):
        mid = str(r["mid"])
        try:
            j = cli.status_show(mid)
            if not j:
                failed += 1
                continue
            db.add_post_stats(mid, {
                "reposts": j.get("reposts_count"),
                "comments": j.get("comments_count"),
                "likes": j.get("attitudes_count"),
            })
            got += 1
            # 槽位记账（2026-12-03）：采到一次就按节奏排下一次必采时刻，
            # 让同一条帖在 6 小时内被分散采到 6~24 次（连续性是状态判定的前提）。
            slot_book(db, [mid], time.time())
        except Exception as e:                            # noqa: BLE001
            failed += 1
            print(f"  {mid} 失败 {type(e).__name__}: {e}"[:120], flush=True)
        time.sleep(sleep_s)
    return got, failed


def main() -> int:
    ap = argparse.ArgumentParser(description="给新帖加密采样，攒级联曲线")
    ap.add_argument("--loop", action="store_true", help="常驻，每 --every 秒一轮")
    ap.add_argument("--every", type=float, default=120, help="常驻间隔秒数")
    ap.add_argument("--window", type=float, default=6, help="只采这么多小时内出现的帖")
    ap.add_argument("--min-heat", type=int, default=100, help="转评赞合计门槛")
    ap.add_argument("--gap", type=float, default=60,
                    help="同一条帖两次采样至少隔这么多秒（focus 模式下一轮 8 条，约 100 秒一轮）")
    ap.add_argument("--n", type=int, default=8,
                    help="单轮最多采几条；focus 模式下就是「盯住几条」，8 条约 100 秒")
    ap.add_argument("--young", type=float, default=3.0, help="发布这么多小时内的帖算「新帖」，优先且降门槛")
    ap.add_argument("--min-heat-fresh", type=int, default=3, help="新帖的热度门槛（刚发的帖还没赞）")
    ap.add_argument("--fresh-share", type=float, default=0.7, help="本轮给新帖留的采样位占比")
    ap.add_argument("--sleep", type=float, default=1.8, help="请求间隔秒")
    ap.add_argument("--focus", type=int, default=8,
                    help="只跟最热的 N 条（0=不启用，回到全量撒胡椒面）；默认 8")
    ap.add_argument("--focus-age-h", type=float, default=2.0,
                    help="聚焦池的发布龄上限（小时）；超过的不进聚焦池")
    ap.add_argument("--max-age-h", type=float, default=6.0,
                    help="只采发布这么多小时内的帖（0=不限）；超过的不进级联序列")
    a = ap.parse_args()

    cfg = load()
    db = MongoStore(default_uri(), default_db())
    cli = _client(cfg)

    while True:
        t0 = time.time()
        got, failed = one_cycle(db, cli, a.window, a.min_heat, a.gap, a.n,
                                a.sleep, a.young, max_age_h=a.max_age_h,
                                focus=a.focus, focus_age_h=a.focus_age_h)
        try:
            from src import heartbeat as HB
            HB.beat("cascade", items_out=int(got), took_s=time.time() - t0,
                    ok=(failed == 0 or got > 0), extra={"failed": int(failed)})
        except Exception as e:
            safe.skip(__file__, e)
            pass
        print(f"[{datetime.now(CST):%H:%M:%S}] 采样 {got} 条 · 失败 {failed} · "
              f"用时 {time.time()-t0:.0f}s", flush=True)
        if not a.loop:
            return 0
        time.sleep(max(30.0, a.every - (time.time() - t0)))


if __name__ == "__main__":
    raise SystemExit(main())
