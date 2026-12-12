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

def rank_curve(db, word: str, hours: float = 48) -> dict:
    """位次序列：每小时取最好（数字最小）的那次。数字越小越靠前。"""
    cut = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=hours)).timestamp()
    rows = list(dbref(db)["hot_items"].find({"word": word, "ts": {"$gte": cut}},
                                            {"ts": 1, "rank": 1, "board": 1}))
    if not rows:
        return {"n": 0, "word": word}
    by_hour: dict = {}
    for r in rows:
        ts = float(r.get("ts") or 0)
        rk = int(r.get("rank") or 0)
        if not ts or not rk:
            continue
        h = int(ts // 3600)
        cur = by_hour.get(h)
        if cur is None or rk < cur[0]:
            by_hour[h] = (rk, ts)
    hours_sorted = sorted(by_hour)
    ranks = [by_hour[h][0] for h in hours_sorted]
    boards = {str(r.get("board") or "realtimehot") for r in rows}
    _ts = [float(r.get("ts") or 0) for r in rows if float(r.get("ts") or 0)]
    return {
        "n": len(rows), "word": word,
        "n_hours": len(hours_sorted),
        "best": min(ranks) if ranks else 0,
        "worst": max(ranks) if ranks else 0,
        "span_h": (hours_sorted[-1] - hours_sorted[0] + 1) if len(hours_sorted) > 1 else 0,
        "hours": hours_sorted, "ranks": ranks,
        "boards": sorted(boards),
        # 2026-12-12 用户要「真实中位数和真实的在榜时间」：
        # `span_h` 是首末相接的小时数（中间断档也算满），`n_hours` 才是真有身影的小时数。
        # `rank_med` 是每小时最好位次的中位数 —— 比「最好位次」稳（不被一次偶然的第 1 名带跑）。
        "t0": min(_ts) if _ts else 0.0,
        "t1": max(_ts) if _ts else 0.0,
        "rank_med": _st.median(ranks) if ranks else 0,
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
                continue
            t0, t1 = r.get("t0"), r.get("t1")
            if t0 and t1:
                spans.append(max(0.0, (float(t1) - float(t0)) / 3600.0))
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
    return out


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
    A("## 1. 曝光强度（它被放在第几排、放了多久）")
    A("")
    if cur.get("n"):
        _rf = refs(db, cur, hours)
        A("| 项 | 值 |")
        A("|---|---|")
        A("| 快照数 | %d（每 5 分钟一张）|" % cur["n"])
        A("| 最好位次 | 第 %d 名 |" % cur["best"])
        A("| 最差位次 | 第 %d 名 |" % cur["worst"])
        A("| **位次中位数** | 每小时取最好那次，中位数 **第 %.0f 名** |"
          % float(cur.get("rank_med") or 0))
        A("| **在榜时间** | 首末相接 **%d 小时**；其中真有快照的 **%d 个小时**%s |"
          % (cur["span_h"], cur["n_hours"],
             "（中间断过）" if cur["n_hours"] < cur["span_h"] else ""))
        A("| 榜单 | %s |" % "、".join(cur["boards"]))
        if _rf:
            A("| **同时段参照** | 在它上线的这 **%.1f 小时**里，同期还有 **%d 个词条**在榜"
              "（另 %d 个只被拍到一次、不算时长）；它们的位次中位数是 **第 %.0f 名**"
              "（四分位 %.0f~%.0f），在榜时长中位数 **%.1f 小时**（按 %d 个两次以上的词条算）|"
              % (_rf["win_h"], _rf["n_words"], int(_rf.get("n_single") or 0),
                 _rf["rank_med"], _rf["rank_p25"], _rf["rank_p75"],
                 _rf["span_med"], int(_rf.get("span_n") or 0)))
            if _rf.get("fallback"):
                A("| ⚠ 参照口径 | 这个词只被拍到 **1 张快照**，没有「它自己在榜的时段」，"
                  "参照退回最近 %d 小时的全局分布 |" % int(_rf.get("window_h") or 48))
            if _rf.get("rank_pct") is not None:
                A("| **本词条在这批里的位置** | 最好位次比 **%.0f%%** 的同期词条更靠前"
                  "（按中位位次算是 %.0f%%）；在榜时长比 **%.0f%%** 更长 |"
                  % (_rf["rank_pct"], float(_rf.get("rank_med_pct") or 0),
                     float(_rf.get("span_pct") or 0)))
            if _rf.get("self_delta") is not None:
                _d = _rf["self_delta"]
                _judge = ("往后掉了 %.0f 位" % _d) if _d >= 2 else (
                    ("往前升了 %.0f 位" % -_d) if _d <= -2 else "基本没动")
                A("| **自身首末两小时** | 头两小时平均第 %.1f 名 → 末两小时平均第 %.1f 名"
                  "（%s）|" % (_rf["self_head"], _rf["self_tail"], _judge))
        A("")
        A("```")
        A("每小时最好位次  %s  （左早右晚，越高越靠前）" % spark(cur))
        A("```")
        A("")
        if _rf:
            A("> 怎么读这几行：单个位次没有意义 —— 本词条的**位次中位数**是第 %.0f 名，"
              "同时段 %d 个词条的中位数是第 %.0f 名，所以它%s。「同时段」取的是**这个词"
              "自己在榜的那 %.1f 小时**，不是「从此刻往前 48 小时」，所以每张卡的参照不同。"
              % (float(cur.get("rank_med") or 0), _rf["n_words"], _rf["rank_med"],
                 "比同期词条更靠前" if float(cur.get("rank_med") or 0) < _rf["rank_med"]
                 else "并不比同期词条靠前", _rf["win_h"]))
        A("> 位次是小数字=靠前。这张图只用 `hot_items` 的位次序列，"
          "不含转发量——转发曲线取决于我们什么时候去跟它，不能当趋势用。")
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
