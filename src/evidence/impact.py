"""影响卡的数据层（2026-12-09）：一个热搜词「影响了谁」。

与 buzz 卡的分工（写死，别再混）：
  buzz  = 这个词下面有没有人在协同（六信号；已降级为特征）
  impact= 这个词被多少人看到、看到的是哪些人、谁的内容被转最多、代价落在谁身上

五段（顺序即阅读顺序，先结论后证据）：
  §1 曝光强度   只用 `monitor.hot_items` 的位次序列（5 分钟一张，可靠）
  §2 受众构成   只读 demog 缓存，**每一项都带平台基线**
  §3 受益代理   谁的内容被转最多（措辞固定，不写「受益」）
  §4 一个人     ≤120 字；材料里没有就直说没有
  §5 不能说的   沉默大多数 / 转化不可测 / 因果无证据

为什么不用转发曲线做趋势：`post_stats` 采样点取决于「我们什么时候跟它」，
2026-12-09 复测 800 帖里 732 条斜率为 0 —— 只能给存量，不能给趋势。
"""
from __future__ import annotations

import datetime as dt
import json
import statistics as _st
from pathlib import Path

from src.mongo_store import plain_text

ROOT = Path(__file__).resolve().parents[2]
DEMOG = ROOT / "data" / "vet" / "demog.json"

AGE_BUCKETS = ((0, 17, "≤17"), (18, 24, "18-24"), (25, 29, "25-29"),
               (30, 39, "30-39"), (40, 100, "≥40"))
FANS_TIERS = ((0, 99, "<100"), (100, 999, "100-999"), (1000, 9999, "1k-1万"),
              (10000, 99999, "1万-10万"), (100000, 10 ** 9, "≥10万"))
BLOCK = "▁▂▃▄▅▆▇█"


def _fans(v) -> int | None:
    """「1.4万」→ 14000；拿不到 None（缺失≠0）。"""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return int(v)
    s = str(v).strip()
    if not s:
        return None
    try:
        if s.endswith("万"):
            return int(float(s[:-1]) * 10000)
        if s.endswith("亿"):
            return int(float(s[:-1]) * 100000000)
        return int(float(s))
    except ValueError:
        return None


def _bucket(v: float, table) -> str:
    for lo, hi, name in table:
        if lo <= v <= hi:
            return name
    return "未知"


def _age(birthday) -> int | None:
    if not birthday:
        return None
    s = str(birthday)[:10]
    try:
        y = int(s[:4])
    except ValueError:
        return None
    now = dt.datetime.now().year
    a = now - y
    return a if 0 < a < 120 else None


def load_demog() -> dict:
    """账号属性缓存（2026-12-11 起在库里，`monitor.demog_cache`）。"""
    try:
        from src.evidence import demog as _DG
        return _DG.load_cache()
    except Exception:                                        # noqa: BLE001
        return {}


# ---------- §1 曝光强度 ----------

def snap_grid(db, cut: float) -> dict:
    """榜单快照的时间网格（全局口径，不是某个词条自己的）。

    ## 为什么要单独算（2026-12-12 用户问「位次是什么时间统计出来的」）

    卡上原来写「快照数 N（每 5 分钟一张）」——**错的**。5 分钟是**抓帖**节奏；
    拍榜节奏是 `HOT_SLEEP=900`（15 分钟），实测近 24 小时 78 张、相邻间隔中位
    **18.7 分钟**、最长 30.7 分钟。所有「位次」「在榜时长」都以这个网格为分辨率：
    两次快照之间发生的事我们看不到，短于一个间隔的冲榜可能整段漏掉。
    """
    try:
        rows = list(dbref(db)["hot_items"].aggregate([
            {"$match": {"ts": {"$gte": cut}}},
            {"$group": {"_id": "$ts", "n": {"$sum": 1}}},
            {"$sort": {"_id": 1}},
        ]))
    except Exception as e:                                  # noqa: BLE001
        from src import safe as _sf
        _sf.skip(__file__, e)
        return {}
    ts = [float(r["_id"]) for r in rows if r.get("_id")]
    gaps = [b - a for a, b in zip(ts, ts[1:]) if b > a]
    board = _st.median([int(r.get("n") or 0) for r in rows]) if rows else 0
    return {"ts": ts, "n": len(ts), "gap_s": _st.median(gaps) if gaps else 0.0,
            "asof": ts[-1] if ts else 0.0, "board_n": board}


def rank_curve(db, word: str, hours: float = 48) -> dict:
    """位次序列与生命史。数字越小越靠前。

    ## 每个量是「什么时间的」
    - `best` / `worst`：`hours` 窗口内**每一次快照**（实测间隔 ~18.7 分钟）的极值，
      不是「全天的最好成绩」。`best_ts` / `worst_ts` 给出各自发生在哪一刻。
    - `rank_med`：把窗口按小时切档，每档取最好那次，再取这些档值的中位。
    - `t0` / `t1`：这个词**第一次 / 最近一次**被拍到的时刻；`asof` 是榜单最新一张的时间。
    - `span_s` = t1−t0（首末相接）；`presence` = 自己出现张数 / 窗口内总张数（在榜率）。
    - `segs`：掉榜会把序列打断，间隔 > 2.5×拍榜周期 就切一段 —— 「一次在榜」与
      「掉下去又回来」是两种命运，合并成一段会把中间的空档算成在榜。
    """
    cut = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=hours)).timestamp()
    rows = list(dbref(db)["hot_items"].find({"word": word, "ts": {"$gte": cut}},
                                            {"ts": 1, "rank": 1, "board": 1}))
    if not rows:
        return {"n": 0, "word": word}
    pairs = sorted((float(r.get("ts") or 0), int(r.get("rank") or 0))
                   for r in rows if r.get("ts") and r.get("rank"))
    if not pairs:
        return {"n": 0, "word": word}
    grid = snap_grid(db, cut)
    gap_s = float(grid.get("gap_s") or 300.0)
    asof = float(grid.get("asof") or pairs[-1][0])
    by_hour: dict = {}
    for ts, rk in pairs:
        h = int(ts // 3600)
        cur = by_hour.get(h)
        if cur is None or rk < cur[0]:
            by_hour[h] = (rk, ts)
    hours_sorted = sorted(by_hour)
    ranks = [by_hour[h][0] for h in hours_sorted]
    boards = {str(r.get("board") or "realtimehot") for r in rows}
    # 分段：一次掉榜 + 回来 = 两段
    segs: list[list[float]] = []
    _start = _prev = pairs[0][0]
    for ts, _rk in pairs[1:]:
        if ts - _prev > 2.5 * gap_s:
            segs.append([_start, _prev])
            _start = ts
        _prev = ts
    segs.append([_start, _prev])
    best_ts = min(pairs, key=lambda p: (p[1], p[0]))[0]
    last_ts, last_rank = pairs[-1]
    _older = [p for p in pairs if p[0] <= last_ts - 3600]
    _tail = pairs[-3:]
    return {
        "n": len(rows), "word": word,
        "n_hours": len(hours_sorted),
        "best": min(ranks) if ranks else 0,
        "worst": max(ranks) if ranks else 0,
        "span_h": (hours_sorted[-1] - hours_sorted[0] + 1) if len(hours_sorted) > 1 else 0,
        "hours": hours_sorted, "ranks": ranks,
        "boards": sorted(boards),
        "t0": pairs[0][0], "t1": last_ts,
        "rank_med": _st.median(ranks) if ranks else 0,
        # —— 以下为 2026-12-12 加：分辨率、在榜率、分段、速度、峰值
        "asof": asof,
        "gap_min": round(gap_s / 60.0, 1),
        "grid_n": int(grid.get("n") or 0),
        "board_n": int(grid.get("board_n") or 0),
        "presence": (len(pairs) / float(grid["n"])) if grid.get("n") else 0.0,
        "span_s": last_ts - pairs[0][0],
        "best_ts": best_ts,
        "worst_ts": max(pairs, key=lambda p: (p[1], -p[0]))[0],
        "ascend_min": round((best_ts - pairs[0][0]) / 60.0, 0),
        "since_peak_min": round((asof - best_ts) / 60.0, 0),
        "segs": segs, "n_seg": len(segs),
        "longest_seg_min": round(max(b - a for a, b in segs) / 60.0, 0),
        "on_board": bool(asof - last_ts <= 1.5 * gap_s),
        "last_rank": last_rank,
        "delta_1h": (last_rank - _older[-1][1]) if _older else None,
        "climbing": bool(len(_tail) == 3 and _tail[0][1] > _tail[1][1] > _tail[2][1]),
        "top10_share": (sum(1 for _t, r in pairs if r <= 10) / float(len(pairs))),
    }


def refs(db, curve: dict, hours: float = 48) -> dict:
    """曝光强度的三个参照（2026-12-09 用户要求：光说「第 39 名」读者没有尺度）。

    ① 同期词条位次中位数：同窗口里所有上过榜的词，各自最好位次的中位数；
    ② 同期在榜时长中位数：同上，各自(末次-首次)小时数的中位数；
    ③ 自身首末两小时对比：这个词自己「头两小时平均位次 → 末两小时平均位次」。

    全部来自 `hot_items`，零新请求。取不到就返回 `{}`，渲染层会印「参照不可用」。
    """
    # 2026-12-12 用户第二次追问「同期参照怎么都是一样的数字，我要真实中位数和真实在榜时间」。
    # 根因有两层：
    #   ① 参照窗口取的是「最近 48 小时（= 现在往前推）」，同批出的卡窗口端点相同 → 分布相同；
    #   ② 那条「在榜时长中位数 1.6 小时」把**只出现过一次快照**的词条也算进去了
    #      （它们 t1-t0 = 0），等于用一堆 0 去拉低中位数。
    # 改法：窗口用**这个词自己在榜的那段时间**（t0~t1），并且时长中位数只统计
    # 至少被两次快照抓到的词条；只出现一次的单列出来，不混进中位数。
    _has_win = int(curve.get("n_hours") or 0) >= 2
    _hs = curve.get("hours") or []
    if _has_win and _hs:
        lo = float(_hs[0]) * 3600.0
        hi = float(_hs[-1] + 1) * 3600.0
        win_h = float(_hs[-1] - _hs[0] + 1)
    else:
        _now = dt.datetime.now(dt.timezone.utc).timestamp()
        lo, hi, win_h = _now - hours * 3600.0, _now, hours
    bests: list[float] = []
    meds: list[float] = []
    spans: list[float] = []
    age_pool: list[tuple[float, float, float]] = []
    _asof = float(curve.get("asof") or dt.datetime.now(dt.timezone.utc).timestamp())
    n_single = 0
    try:
        cur = dbref(db)["hot_items"].aggregate([
            {"$match": {"ts": {"$gte": lo, "$lte": hi}, "rank": {"$gt": 0}}},
            {"$group": {"_id": "$word", "ranks": {"$push": "$rank"},
                        "t0": {"$min": "$ts"}, "t1": {"$max": "$ts"},
                        "n": {"$sum": 1}}},
        ])
        for r in cur:
            rs = sorted(int(x) for x in (r.get("ranks") or []) if x)
            if rs:
                bests.append(float(rs[0]))
                # 2026-12-12：口径要对齐 —— 我们拿「本词条的**中位位次**」去比，
                # 参照侧也必须用「每个词条自己的中位位次」，不能拿它们的**最好**位次
                # （最好位次天然更靠前，这么比等于给参照方开挂，卡片会集体显得差）。
                meds.append(float(_st.median(rs)))
            if int(r.get("n") or 0) < 2:
                n_single += 1
                if rs and r.get("t0"):
                    age_pool.append((0.0, float(_st.median(rs)), 0.0))
                continue
            t0, t1 = r.get("t0"), r.get("t1")
            if t0 and t1:
                _sp = max(0.0, float(t1) - float(t0))
                spans.append(_sp / 3600.0)
                if rs:
                    # 同龄池按「第一次被拍到到现在多久」分桶（不是按在榜跨度）：
                    # 跨度对仍在榜的词是截断值，拿它分桶会把「刚上榜」与「快掉了」混在一起。
                    age_pool.append((float(_asof) - float(t0), float(_st.median(rs)), _sp))
    except Exception as e:                                  # noqa: BLE001
        from src import safe as _sf
        _sf.skip(__file__, e)
        return {}
    if len(bests) < 5:
        return {}
    out = {
        "n_words": len(bests),
        "n_single": n_single,
        "rank_med": _st.median(meds) if meds else 0.0,
        "rank_best_med": _st.median(bests),
        "rank_p25": sorted(meds)[max(0, int(len(meds) * 0.25) - 1)] if meds else 0.0,
        "rank_p75": sorted(meds)[min(len(meds) - 1, int(len(meds) * 0.75))] if meds else 0.0,
        "span_med": _st.median(spans) if spans else 0.0,
        "span_n": len(spans),
        "win_h": win_h,
        "fallback": not _has_win,
        "window_h": hours,
    }
    # 本卡在这批分布里的位置（这两行才会随卡片变化）
    _best = float(curve.get("best") or 0)
    if _best and bests:
        out["rank_pct"] = round(100.0 * sum(1 for x in bests if x > _best) / len(bests), 0)
        out["self_best"] = _best
    _rank_med = float(curve.get("rank_med") or 0)
    if _rank_med and meds:
        out["rank_med_pct"] = round(100.0 * sum(1 for x in meds if x > _rank_med) / len(meds), 0)
    _span = float(curve.get("span_h") or 0)
    if spans:
        out["span_pct"] = round(100.0 * sum(1 for x in spans if x < _span) / len(spans), 0)
    # ③ 自身首末两小时：用每小时最好位次（curve["ranks"] 已按小时升序）
    ranks = curve.get("ranks") or []
    if len(ranks) >= 3:
        head = ranks[:2]
        tail = ranks[-2:]
        out["self_head"] = sum(head) / len(head)
        out["self_tail"] = sum(tail) / len(tail)
        out["self_delta"] = out["self_tail"] - out["self_head"]   # 正=往后掉（变差）
    # ④ 同龄参照（2026-12-12 用户点出「曝光强度要能当预测用」）：
    #   全池对照会把「刚上榜 20 分钟」和「在榜 20 小时」放一起比 —— 前者必然显得差，
    #   因为它的生命还没展开（右截断）。同龄池只取「已观察时长与它相差 ±30%
    #   （或 1 小时以内）」的词条，比的是同一生命阶段的位次与在榜率。
    _self_age = max(0.0, _asof - float(curve.get("t0") or 0.0))
    _tol = max(3600.0, 0.3 * _self_age)
    _coh = [p for p in age_pool if abs(p[0] - _self_age) <= _tol]
    if len(_coh) >= 5:
        _cm = [p[1] for p in _coh]
        out["coh_n"] = len(_coh)
        out["coh_med"] = _st.median(_cm)
        out["coh_span_med"] = _st.median([p[2] / 3600.0 for p in _coh])
        out["coh_age_h"] = _self_age / 3600.0
        out["coh_alive"] = round(100.0 * sum(
            1 for p in _coh if p[2] >= _self_age - 3600.0) / len(_coh), 0)
        _self_med = float(curve.get("rank_med") or 0)
        if _self_med:
            out["coh_pct"] = round(100.0 * sum(1 for x in _cm if x > _self_med) / len(_cm), 0)
    return out


AGE_BINS = (1.0, 2.0, 4.0, 8.0, 16.0)      # 上线时长分档（小时上限）
RANK_BINS = (10, 30, 60, 100)               # 位次分档（名次上限）


def _bin_of(v: float, table) -> int:
    for i, up in enumerate(table):
        if v <= up:
            return i
    return len(table)


def _age_label(i: int) -> str:
    lo = 0.0 if i == 0 else AGE_BINS[i - 1]
    return "前 %.0f 小时" % AGE_BINS[i] if i == 0 else \
        ("%.0f~%.0f 小时" % (lo, AGE_BINS[i]) if i < len(AGE_BINS) else "16 小时以上")


def _rank_label(i: int) -> str:
    lo = 0 if i == 0 else RANK_BINS[i - 1]
    return "前 %d 名" % RANK_BINS[0] if i == 0 else \
        ("第 %d~%d 名" % (lo + 1, RANK_BINS[i]) if i < len(RANK_BINS) else "100 名以后")


def _at_age(series: list[tuple[float, int]], target: float) -> tuple[float, int] | None:
    """取「上线后第 target 秒」最近的一次观测。"""
    best = None
    for ts, rk in series:
        if best is None or abs(ts - target) < abs(best[0] - target):
            best = (ts, rk)
    return best


def forecast(db, curve: dict, ahead_min: float = 60.0, hours: float = 48) -> dict:
    """**经验生命表**：处在「同样上线多久 + 同样档位」的词条，一小时后怎么样了。

    ## 为什么这么做（2026-12-12 用户：曝光强度要能当「另类预测」）

    我们没有平台排序权重，做不了机制预测；能做的是**条件经验分布**：把过去 48 小时
    里所有「词条 × 快照」当成观测点，按（上线时长档 × 位次档）分格，统计同一格里
    的一小时后：还在榜的比例、位次中位、往前走的比例。这就是保险公司的生命表做法
    —— 回测出来的条件概率，不是模型。

    两个必须处理的形态（都实测踩过）：
    1. **右截断**：`target > asof` 的观测点没有结局，直接丢弃，否则「还在榜」会被算成掉榜；
    2. 同一点要求「一小时后确有观测」，`1.5 个拍榜周期` 内没有下文才算掉榜。

    样本 <8 返回 `{}`（渲染层印「样本不够」），绝不拿 1~2 个点冒充预测。
    """
    asof = float(curve.get("asof") or 0)
    t0 = float(curve.get("t0") or 0)
    gap_s = float(curve.get("gap_min") or 19) * 60.0
    ref_rank = int(curve.get("last_rank") or curve.get("best") or 0)
    if not asof or not t0 or not ref_rank:
        return {}
    cut = asof - hours * 3600.0
    try:
        rows = list(dbref(db)["hot_items"].find({"ts": {"$gte": cut}},
                                                {"word": 1, "ts": 1, "rank": 1}))
    except Exception as e:                                  # noqa: BLE001
        from src import safe as _sf
        _sf.skip(__file__, e)
        return {}
    by: dict[str, list[tuple[float, int]]] = {}
    for r in rows:
        if not r.get("ts") or not r.get("rank"):
            continue
        by.setdefault(str(r.get("word") or ""), []).append((float(r["ts"]), int(r["rank"])))
    ahead_s = ahead_min * 60.0
    cells: dict[tuple[int, int], dict] = {}

    def _cell(ai: int, ri: int) -> dict:
        return cells.setdefault((ai, ri),
                                {"n": 0, "alive": 0, "up": 0,
                                 "next": [], "d_age": [], "d_rank": []})

    for w, series in by.items():
        if w == curve.get("word"):
            continue
        series.sort()
        w_t0 = series[0][0]
        last = series[-1][0]
        for i, (ts, rk) in enumerate(series):
            target = ts + ahead_s
            if target > asof:
                continue                    # 右截断：还没到能看结局的时候
            nxt = None
            for ts1, rk1 in series[i + 1:]:
                if ts1 >= target - 1.5 * gap_s:
                    nxt = (ts1, rk1) if ts1 <= target + 1.5 * gap_s else None
                    break
            if nxt is None and last >= target - 1.5 * gap_s:
                nxt = None                  # 有观测但不在窗口内 → 当作掉榜
            c = _cell(_bin_of((ts - w_t0) / 3600.0, AGE_BINS),
                      _bin_of(float(rk), RANK_BINS))
            c["n"] += 1
            c["d_age"].append((ts - w_t0) / 3600.0)
            if nxt:
                c["alive"] += 1
                c["next"].append(float(nxt[1]))
                c["d_rank"].append(float(rk - nxt[1]))
                if nxt[1] < rk:
                    c["up"] += 1
    age_self = asof - t0
    ai = _bin_of(age_self / 3600.0, AGE_BINS)
    ri = _bin_of(float(ref_rank), RANK_BINS)
    c = cells.get((ai, ri)) or {}
    if int(c.get("n") or 0) < 8:
        return {}
    return {
        "n": int(c["n"]), "ahead_min": ahead_min, "ref_rank": ref_rank,
        "alive_pct": round(100.0 * c["alive"] / max(1, c["n"]), 0),
        "next_med": _st.median(c["next"]) if c["next"] else 0.0,
        "improve_pct": round(100.0 * c["up"] / max(1, c["alive"]), 0),
        "age_h": round(age_self / 3600.0, 1),
        "cell": "%s · %s" % (_age_label(ai), _rank_label(ri)),
        "cells": len(cells), "base": sum(x["n"] for x in cells.values()),
    }


def _hhmm(ts) -> str:
    """epoch 秒 → 北京时间 `HH:MM`（不是今天的带月日）。国内读者不需要时区后缀。"""
    try:
        t = float(ts or 0)
    except (TypeError, ValueError):
        return "-"
    if not t:
        return "-"
    _tz = dt.timezone(dt.timedelta(hours=8))
    d = dt.datetime.fromtimestamp(t, _tz)
    if d.date() == dt.datetime.now(_tz).date():
        return d.strftime("%H:%M")
    return d.strftime("%m-%d %H:%M")


def _first_post_ts(rows, word: str = "") -> tuple[float, float]:
    """样本里最早一条帖的**发布时间**，返回 `(真在说这件事的最早, 全部样本的最早)`。

    2026-12-13 用户问「观察窗 15:48 → 15:48，可首发时序最早是 10:00」：帖子的时间线与
    榜单的时间线是两条线，卡上不写清楚就会被读成「数据坏了」。

    但第一版只取「样本里最早的帖」，拿到 12-12 21:15 —— 那是一条把话题挂进 `#…#`、
    正文说别的事的帖（首发时序里已被 `own_about` 剔除，最早是 12-13 10:00）。
    同一张卡上两个「最早」差 18 小时，比不说更糟。所以这里也用**同一份判定**
    （`src/evidence/about.py`，R4），并把两个数都带出去，让渲染层能说清差额。
    """
    from src.times import pub_ts as _pub
    from src.evidence.about import own_about as _about
    t_all = 0.0
    t_about = 0.0
    for r in (rows or []):
        if not isinstance(r, dict):
            continue
        t = _pub(r)
        if not t:
            continue
        if not t_all or t < t_all:
            t_all = t
        if _about(word, r.get("text") or "") and (not t_about or t < t_about):
            t_about = t
    return (t_about or t_all), t_all


def spark(curve: dict) -> str:
    """把每小时最好位次画成一行（第 1 名最高）。"""
    ranks = curve.get("ranks") or []
    if not ranks:
        return ""
    hi, lo = max(ranks), 1
    out = []
    for r in ranks:
        t = 0.0 if hi == lo else (hi - r) / (hi - lo)
        out.append(BLOCK[min(len(BLOCK) - 1, int(t * (len(BLOCK) - 1)))])
    return "".join(out)


# ---------- §2 受众构成 ----------

def _merged(demog: dict) -> dict:
    """把缓存里同一号的 `u:`/`d:`/`p:`（以及裸 uid）合成一行。

    ## 为什么必须合（2026-12-12）

    缓存键有三种前缀：`u:` 资料卡（性别/粉丝）、`d:` 明细（生日/属地/注册日）、
    `p:` 领域画像。`audience()` 只看 `u:`，于是年龄一栏永远 0%（生日在 `d:` 里）；
    `baseline()` 反过来把每个键都当一个号，分母被撑成条目数（37,865）而不是号数。
    同一节里两种算法，读数必然自相矛盾 —— 这里一次合好，两边都吃同一行。
    """
    out: dict[str, dict] = {}
    for k, v in (demog or {}).items():
        if not isinstance(v, dict):
            continue
        key = str(k)
        for pre in ("u:", "d:", "p:"):
            if key.startswith(pre):
                key = key[2:]
                break
        row = out.setdefault(key, {})
        for f, val in v.items():
            if val not in (None, "", [], {}) and not row.get(f):
                row[f] = val
    return out


def baseline(demog: dict) -> dict:
    """平台基线：缓存里所有核验过的**号**（按 uid 合并三份画像）。分母只算有该字段的。"""
    g = {"f": 0, "m": 0}
    age: dict = {}
    fans: dict = {}
    dom: dict = {}
    n = 0
    for p in _merged(demog).values():
        if not p.get("ok"):
            continue
        n += 1
        gd = p.get("gender")
        if gd in ("f", "m"):
            g[gd] += 1
        a = _age(p.get("birthday"))
        if a:
            age[_bucket(a, AGE_BUCKETS)] = age.get(_bucket(a, AGE_BUCKETS), 0) + 1
        f = _fans(p.get("fans"))
        if f is not None:
            fans[_bucket(f, FANS_TIERS)] = fans.get(_bucket(f, FANS_TIERS), 0) + 1
        for d in (p.get("domains") or []):
            key = d[0] if isinstance(d, (list, tuple)) else str(d)
            dom[key] = dom.get(key, 0) + 1
    return {"n": n, "gender": g, "age": age, "fans": fans, "domains": dom}


def audience(rows: list[dict], demog: dict, base: dict) -> dict:
    """这批发帖人的构成 + 与基线的差（百分点）。"""
    merged = _merged(demog)
    uids = []
    for r in rows:
        u = str(r.get("uid") or "")
        if u and u not in uids:
            uids.append(u)
    g = {"f": 0, "m": 0}
    age: dict = {}
    fans: dict = {}
    dom: dict = {}
    known = 0
    fans_all: dict = {}
    for u in uids:
        # 缓存里三种键：`u:<uid>` 资料卡（性别/粉丝）、`d:<uid>` 明细（生日/属地）、
        # `p:<uid>` 领域画像。这里吃 `_merged()` 合过的那一行 —— 只看 `u:` 会让
        # 「年龄」一栏永远 0%（生日在 `d:` 里），2026-12-12 实测就是这样。
        p = merged.get(u) or {}
        if p.get("ok"):
            gd = p.get("gender")
            a = _age(p.get("birthday"))
            f = _fans(p.get("fans"))
            has = False
            if gd in ("f", "m"):
                g[gd] += 1
                has = True
            if a:
                b = _bucket(a, AGE_BUCKETS)
                age[b] = age.get(b, 0) + 1
                has = True
            if f is not None:
                b = _bucket(f, FANS_TIERS)
                fans[b] = fans.get(b, 0) + 1
                has = True
            for d in (p.get("domains") or []):
                key = d[0] if isinstance(d, (list, tuple)) else str(d)
                dom[key] = dom.get(key, 0) + 1
            if has:
                known += 1

    # 粉丝数有两份来源：补画像问来的（慢、只有一部分号），以及搜索接口本来就带回来的
    # `posts.followers`（零请求、覆盖全部样本）。两张表各自算分母，**不合并** ——
    # 混在一起算百分比，就又是「同一节两套算法」（2026-12-12 修过一次的坑）。
    for r in rows:
        u = str(r.get("uid") or "")
        f = _fans(r.get("followers"))
        if u and f is not None:
            _b = _bucket(f, FANS_TIERS)
            fans_all[_b] = fans_all.get(_b, 0) + 1
    return {"n_uids": len(uids), "known": known, "gender": g,
            "age": age, "fans": fans, "domains": dom, "fans_all": fans_all}


def _pct(k: int, n: int) -> str:
    return "—" if not n else "%d%%" % round(100.0 * k / n)


# ---------- §3 受益代理 ----------

def beneficiaries(rows: list[dict], cap: int = 5) -> list[dict]:
    """谁的内容被转/赞最多（代理，不写「受益」）。"""
    agg: dict = {}
    for r in rows:
        u = str(r.get("uid") or "")
        if not u:
            continue
        it = agg.setdefault(u, {"uid": u, "name": r.get("name") or "",
                                "posts": 0, "reposts": 0, "likes": 0,
                                "comments": 0})
        it["posts"] += 1
        it["reposts"] += int(r.get("reposts") or 0)
        it["likes"] += int(r.get("likes") or 0)
        it["comments"] += int(r.get("comments") or 0)
    out = sorted(agg.values(), key=lambda x: (-(x["reposts"] + x["likes"]), -x["posts"]))
    return out[:cap]


# ---------- §4 一个人 ----------

def _has_number(s: str) -> bool:
    return any(ch.isdigit() for ch in s)


def person(rows: list[dict]) -> str:
    """挑一条「第一人称 + 有数字」的帖，压到 ≤120 字；没有就直说没有。"""
    best = None
    for r in rows:
        t = plain_text(r.get("text") or "")
        if not t or len(t) < 20 or not _has_number(t):
            continue
        if "我" not in t and "咱" not in t:
            continue
        sc = int(r.get("likes") or 0) + 3 * int(r.get("reposts") or 0)
        if best is None or sc > best[0]:
            best = (sc, t)
    if not best:
        return ""
    t = best[1].replace("\n", " ")
    return t if len(t) <= 120 else t[:119] + "…"


# ---------- 渲染 ----------

def render(db, word: str, rows: list[dict], hours: float = 48,
           demog: dict | None = None, skip_ben: bool = False) -> str:
    """`skip_ben=True`：不印「谁的内容被转得最多」那一节（buzz 卡把它合进需求侧一节）。"""
    # `demog` 传空 dict 与传 None 是两种意思：None=「你去读缓存」，{} = 「这次一个也没有」。
    # 快速模式下 buzz 传的正是 `{}`，于是「受众构成」印「0 个号有主页属性（0%）」，
    # 而库里明明有 30 多个号的画像（2026-12-11 复现）。空 dict 一律当「没给」处理。
    demog = demog if demog else load_demog()
    base = baseline(demog)
    cur = rank_curve(db, word, hours)
    aud = audience(rows, demog, base)
    ben = beneficiaries(rows)
    who = person(rows)

    L: list[str] = []
    A = L.append
    A("## 1. 曝光强度（它被放在第几排、放了多久、还在不在爬）")
    A("")
    if cur.get("n"):
        _rf = refs(db, cur, hours)
        _n_self = int(cur.get("n") or 0)
        A("**统计截至 %s**（榜单最新一张快照）。这里有两组不相干的数，先说清是哪一组：" % _hhmm(cur.get("asof")))
        A("")
        A("- **这个词自己的在榜时间**：%s → %s，只被拍到 **%d 张**%s"
          % (_hhmm(cur["t0"]), _hhmm(cur["t1"]), _n_self,
             " —— 等于「只在某一刻看见过它一次」，前后没有对比，下面凡是要前后对比的行都标「不可算」"
             if _n_self < 2 else ""))
        A("- **我们看它的频率**：同期共拍 **%d 张**榜、相邻间隔中位 **%.1f 分钟**、每张约 %d 个词条"
          % (int(cur.get("grid_n") or 0), float(cur.get("gap_min") or 0),
             int(cur.get("board_n") or 0)))
        A("")
        A("> 两组数不是一回事：前者是「它被看见了几次」，后者是「我们多久看一次榜」。"
          "两次快照之间发生的事，我们没有数据 —— 所以「观察窗」为 0 分钟不等于「它只存在了一瞬间」。")
        A("")
        _fp, _fp_all = _first_post_ts(rows, word)
        _t0 = float(cur["t0"])
        if _fp and _fp < _t0 - 20 * 60:
            A("> **帖子早于上榜**：样本里最早一条**真在说这件事**的帖 %s 就发了（首发时序只排最大那一簇，"
              "起点可能比这更晚）—— 但这个词条 %s 才第一次被拍到在榜上。这一节的时刻来自**榜单**，"
              "首发时序的时刻来自**帖子**，两条线起点不同，别用这里的跨度去读「这件事什么时候开始的」。"
              % (_hhmm(_fp), _hhmm(_t0)))
            if _fp_all and _fp_all < _fp - 20 * 60:
                A("> （样本里更早还有 %s 的帖，但它只把话题挂进标签、正文说的别的事，"
                  "这一节和首发时序都把它剔掉了。）" % _hhmm(_fp_all))
            A("")
        A("### 位置（有多靠前）")
        A("")
        A("| 项 | 值 | 这份数是怎么来的 |")
        A("|---|---|---|")
        A("| 位次中位数 | **第 %.0f 名** | 窗口内每小时取最好那次，再取中位 |"
          % float(cur.get("rank_med") or 0))
        A("| 最好位次 | 第 %d 名（%s）| 每一次快照里最小的一次，不是「全天最好」|"
          % (cur["best"], _hhmm(cur.get("best_ts"))))
        A("| 最差位次 | 第 %d 名（%s）| 同上，最大的一次；榜尾被截在 %d 名 |"
          % (cur["worst"], _hhmm(cur.get("worst_ts")), int(cur.get("board_n") or 0)))
        A("| 进过前 10 的比例 | **%.0f%%** 的张数 | 自己出现的快照里，位次 ≤10 的占比 |"
          % (100.0 * float(cur.get("top10_share") or 0)))
        A("")
        A("### 上升过程（它是怎么到那儿的）")
        A("")
        A("| 项 | 值 |")
        A("|---|---|")
        A("| 首次被拍到 → 最好位次 | %s |"
          % ("**不可算**（只有 1 张快照，没有「从哪到哪」）" if _n_self < 2
             else ("**0 分钟**（第一次被拍到时就已是最好的位次，之后没再往前）"
                   if float(cur.get("ascend_min") or 0) <= 0
                   else "**%.0f 分钟**" % float(cur.get("ascend_min") or 0))))
        A("| 距峰值（最好位次）已过 | %s |"
          % ("**不可算**（1 张快照里，峰值就是那一刻）" if _n_self < 2
             else "**%.0f 分钟**" % float(cur.get("since_peak_min") or 0)))
        _d1 = cur.get("delta_1h")
        A("| 近 1 小时位次变化 | %s |"
          % ("还没到 1 小时，无法算" if _d1 is None else
             ("往前 **%d 位**" % -_d1) if _d1 < 0 else
             ("往后 **%d 位**" % _d1) if _d1 > 0 else "持平"))
        A("| 最近 3 次采样 | %s |"
          % ("**不可算**（采样 %d 次，不足 3 次）" % _n_self if _n_self < 3 else
             ("连续上爬（位次在变小）" if cur.get("climbing")
              else "没有连续上爬（可能在掉或已平）")))
        A("")
        A("### 持续（待了多久、还会不会待）")
        A("")
        A("| 项 | 值 |")
        A("|---|---|")
        A("| 首末相接跨度 | %s |"
          % ("**不可算**（只有 1 张快照，跨度恒为 0，别当「只待了一瞬间」读）" if _n_self < 2
             else "**%.1f 小时**（第一次被拍到 → 最近一次）" % (float(cur.get("span_s") or 0) / 3600.0)))
        A("| 真正在榜 | **%d/%d 张**（这个词出现的张数 / 同期全部快照张数）→ 折算 **%.1f%%** |"
          % (_n_self, int(cur.get("grid_n") or 0), 100.0 * float(cur.get("presence") or 0)))
        A("| 在榜段数 | %s |"
          % ("**不可算**（1 次采样没有「段」）" if _n_self < 2 else
             "**%d 段**，最长一段 **%.0f 分钟**%s"
             % (int(cur.get("n_seg") or 1), float(cur.get("longest_seg_min") or 0),
                "（掉过榜又回来）" if int(cur.get("n_seg") or 1) > 1 else "")))
        A("| 现在还在一张快照里吗 | %s |"
          % ("**在**，所以上面的时长到这里被截断，会继续涨" if cur.get("on_board")
             else "不在（已掉榜，时长就是最终值）"))
        if _rf:
            _coh = _rf.get("coh_n")
            if _coh:
                A("")
                A("### 参照（同龄 vs 同窗口全体）")
                A("")
                A("| 参照 | 词条数 | 位次中位数 | 说明 |")
                A("|---|---|---|---|")
                A("| **同龄**（它已上线 %.1f 小时，取首次被拍到距今相差 ±30%% 的词条）"
                  " | %d | **第 %.0f 名** | 它们的在榜时长中位 %.1f 小时，"
                  "其中 **%.0f%%** 到此刻还在榜；本词条强于 **%.0f%%** 的同龄词条 |"
                  % (float(_rf.get("coh_age_h") or 0), int(_coh),
                     float(_rf.get("coh_med") or 0),
                     float(_rf.get("coh_span_med") or 0),
                     float(_rf.get("coh_alive") or 0), float(_rf.get("coh_pct") or 0)))
                A("| 同窗口全体 | %d | 第 %.0f 名（四分位 %.0f~%.0f）| "
                  "时长中位 %.1f 小时（只算被拍到 ≥2 次的 %d 个）|"
                  % (_rf["n_words"], _rf["rank_med"], _rf["rank_p25"], _rf["rank_p75"],
                     _rf["span_med"], int(_rf.get("span_n") or 0)))
                if _rf.get("fallback"):
                    A("| ⚠ 口径 | — | — | 这个词只被拍到 **1 张快照**，没有它自己的时段，"
                      "参照退回最近 %d 小时的全局分布 |" % int(_rf.get("window_h") or 48))
                if _n_self < 2:
                    A("| ⚠ 同龄池 | — | — | 它只被拍到 1 次，「已上线时长」按 0 小时算 → 同龄池就是"
                      "「跟它同一刻刚冒头的词条」。这一栏说的是那一批词条后来怎样，"
                      "**不是它的耐久度**；要看它自己的耐久，得等它被多拍几张 |")
        A("")
        _fc = forecast(db, cur)
        if _fc:
            A("### 前瞻（经验生命表，不是模型预测）")
            A("")
            A("| 项 | 值 |")
            A("|---|---|")
            A("| 参照格 | **%s**（它现在就在这里）|" % str(_fc.get("cell") or "-"))
            A("| 样本 | 过去 48 小时里落在同一格的 **%d** 个观测点"
              "（全库 %d 格 / %d 点）|"
              % (int(_fc["n"]), int(_fc.get("cells") or 0), int(_fc.get("base") or 0)))
            A("| 再过 %.0f 分钟仍在榜 | **%.0f%%** |"
              % (float(_fc["ahead_min"]), float(_fc["alive_pct"])))
            A("| 那时它们的位次中位数 | **第 %.0f 名**（本词条现在是第 %d 名）|"
              % (float(_fc["next_med"]), int(cur.get("last_rank") or 0)))
            A("| 位次往前走的比例 | **%.0f%%**（在仍在榜的那些里）|" % float(_fc["improve_pct"]))
            A("")
            A("> 读法：这是把过去 48 小时所有「词条 × 快照」按（上线时长档 × 位次档）分格后"
              "回测出来的条件比例 —— 处在同一格的词条，一小时后有多少还在榜、位次中位多少。"
              "它不给因果，也不能外推到平台改了规则之后。")
        else:
            A("> 前瞻：与本词条同格的观测点不足 8 个，**不给数字**（拿两三个点当预测等于编）。")
        A("```")
        A("每小时最好位次  %s  （左早右晚，越高越靠前）" % spark(cur))
        A("```")
        A("")
        A("> **这些数能当「预测」用的部分，只有「上升过程」那三行**：首次→峰值的用时、距峰值多久、"
          "最近三次是不是还在往上爬。它们说的是「这条曲线还没走完，往哪边走」；"
          "至于平台会不会继续推它、会不会被新的词条挤下去，我们的数据里没有那个变量。")
        A("> 「持续」里的时长有**右截断**：还在榜的词条，时长只算到 %s，越新的词条必然越短 ——"
          "所以要比就比 **「参照」里的同龄**，不要拿它去比全池的最长记录。"
          % _hhmm(cur.get("asof")))
        A("> 位次只用 `hot_items`（拍榜结果），不含转发/帖量；转发曲线取决于我们什么时候去跟它，"
          "不能当趋势用。")
    else:
        A("> 近 %d 小时没有这个词的位次快照（可能不在主榜，或还没被拍到）。" % hours)
    A("")

    A("## 2. 受众构成（发声的是谁）")
    A("")
    A("样本：这个词下 %d 帖 · **%d 个发帖号**，其中 %d 个号补过主页画像（%.0f%%）。"
      % (len(rows), aud["n_uids"], aud["known"],
         100.0 * aud["known"] / max(1, aud["n_uids"])))
    A("")
    # 粉丝档**不需要补画像**：搜索接口随帖带回了 `followers`。原来这一节被门槛一挡就整段消失，
    # 把本来算得出来的东西也一起藏了（2026-12-12 用户连着问两次「怎么没有受众构成」）。
    _fa = aud.get("fans_all") or {}
    _fat = sum(_fa.values())
    if _fat:
        A("### 粉丝档（全样本，%d 个号）" % _fat)
        A("")
        A("| 粉丝档 | 这个词 | 平台基线 | 差 |")
        A("|---|---|---|---|")
        _bt = sum(base["fans"].values()) or 1
        for lo, hi, name in FANS_TIERS:
            k = _fa.get(name, 0)
            b = base["fans"].get(name, 0)
            if not k and not b:
                continue
            A("| %s | %s | %s | %+d 点 |"
              % (name, _pct(k, _fat), _pct(b, _bt),
                 round(100.0 * k / _fat - 100.0 * b / _bt)))
        A("")
        A("> 这一栏用的是搜索接口随帖带回的粉丝数，覆盖**全部**发帖号，一次请求都不用发。")
        A("")
    A("### 性别与年龄（要补主页画像）")
    A("")
    if aud["known"] < MIN_KNOWN:
        _step = round(100.0 / aud["known"]) if aud["known"] >= 2 else None
        A("> **样本不足，这一栏不给**：补过画像的只有 %d 个号（门槛 %d）。"
          "%s"
          % (aud["known"], MIN_KNOWN,
             ("这个规模上，差 1 个号就是 %d 个百分点。" % _step)
             if _step else "这个规模上算百分比没有意义。"))
        A(">")
        if aud["n_uids"] >= MIN_KNOWN:
            _req = aud["n_uids"] * 3
            A("> 这张卡的快照里有 **%d 个号**，够门槛 —— 补一次就有："
              "约 %d 次请求（每号 3 次），卡车道 0.136 qps 下排队 %d 分钟。"
              % (aud["n_uids"], _req, round(_req / 0.136 / 60)))
            A(">")
        else:
            A("> 这张卡的快照里只有 **%d 个号**，补满也到不了门槛 —— 要么把帖数抓多一点"
              "（`--pages` 加一页），要么这一栏就空着。" % aud["n_uids"])
            A(">")
        A("> 要补，手动跑一次（不自动补，按 2026-12-09 的决定）：")
        A(">")
        A("> `bash mongo.sh fill --path \"<这张卡>\" --cap 30`")
        A(">")
        A("> 它会补卡上出现过的账号（发帖号、批次号、转发者/评论者只要在卡里印过 uid 都会带上）。")
        A("")
        return _tail(L, ben, who, rows, skip_ben=skip_ben)
    A("| 维度 | 这个词（%d 个号） | 平台基线 | 差 |" % aud["known"])
    A("|---|---|---|---|")
    if aud["gender"]["f"] or aud["gender"]["m"]:
        gt = aud["gender"]["f"] + aud["gender"]["m"]
        bk = base["gender"]["f"] + base["gender"]["m"]
        d = round(100.0 * aud["gender"]["f"] / gt - 100.0 * base["gender"]["f"] / max(1, bk))
        A("| 女性 | %s | %s | %+d 点 |"
          % (_pct(aud["gender"]["f"], gt), _pct(base["gender"]["f"], bk), d))
    for lo, hi, name in AGE_BUCKETS:
        k = aud["age"].get(name, 0)
        b = base["age"].get(name, 0)
        if not k and not b:
            continue
        at = sum(aud["age"].values()) or 1
        bt = sum(base["age"].values()) or 1
        A("| 年龄 %s | %s | %s | %+d 点 |"
          % (name, _pct(k, at), _pct(b, bt),
             round(100.0 * k / at - 100.0 * b / bt)))
    if not _fat:
        for lo, hi, name in FANS_TIERS:
            k = aud["fans"].get(name, 0)
            b = base["fans"].get(name, 0)
            if not k and not b:
                continue
            at = sum(aud["fans"].values()) or 1
            bt = sum(base["fans"].values()) or 1
            A("| 粉丝 %s | %s | %s | %+d 点 |"
              % (name, _pct(k, at), _pct(b, bt),
                 round(100.0 * k / at - 100.0 * b / bt)))
    A("")
    A("> 基线 = 库内 %d 个已核验账号的整体分布；差值为正表示这个词的受众里这类人更多。"
      "「未知」不进分母，缺失不当作 0。" % base["n"])
    A("")
    return _tail(L, ben, who, rows, skip_ben=skip_ben)


MIN_KNOWN = 20


def ben_lines(ben: list[dict]) -> list[str]:
    """「谁的内容被转得最多」的表（2026-12-10 起合进 buzz 的「谁在传、谁在买」一节）。

    单独抽出来是为了两处共用一个实现：impact 自己的卡用 `_tail`，
    buzz 卡把它放进需求侧那一节（传播 vs 转化并排看，读者才分得清）。
    """
    L: list[str] = []
    if not ben:
        L.append("> 没有可列的账号。")
        return L
    L.append("| 账号 | uid | 帖 | 转 | 赞 | 评 |")
    L.append("|---|---|---|---|---|---|")
    for it in ben:
        # uid 必须印出来（2026-12-09）：`bash mongo.sh fill` 靠卡面上的 uid
        # 去补画像，只印昵称时它一个号都找不到（这就是「补了没反应」的原因）。
        L.append("| %s | %s | %d | %d | %d | %d |"
                 % (it["name"] or "-", it["uid"], it["posts"], it["reposts"],
                    it["likes"], it["comments"]))
    return L


def _tail(L: list[str], ben: list[dict], who: str, rows: list[dict],
          skip_ben: bool = False) -> str:
    """§3/§4/§5：两个入口（补得够不够）共用，避免两处写法漂移。"""
    A = L.append
    if not skip_ben:
        A("## 3. 谁的内容被转得最多（代理指标，不是收益）")
        A("")
        for ln in ben_lines(ben):
            A(ln)
        A("")
        A("> 这是「转发与点赞的分布」，不是谁付了钱、谁赚了钱——两者之间需要证据，我们没有。")
        A("")

    A("## 4. 一个人（材料里能指认的当事人）")
    A("")
    if who:
        A("> %s" % who)
        A("")
        A("> 原文照抄，未改写；这一句只用来让「%d 帖」变成一个具体的人。" % len(rows))
    else:
        A("> 材料里没有可指认的当事人（这个词下的帖以转述、喊单、段子为主）。"
          "**没有**就不是没有故事，只说明我们没抓到第一人称的那批帖。")
    A("")

    A("## 5. 不能说的")
    A("")
    A("- **沉默的大多数不可见**：我们抓到的是发帖与转发的人，看到却没说话的人不在样本里。")
    A("- **转化不可测**：券码、商品词、评论里「买了」的自述只能当意向信号，不是转化率。")
    A("- **因果无证据**：位次高不等于被推，受众构成不等于被影响——这两步都需要平台侧数据。")
    return "\n".join(L)


def dbref(db):
    try:
        return db if hasattr(db, "find_one") is False else db
    except Exception:                                        # noqa: BLE001
        return db
