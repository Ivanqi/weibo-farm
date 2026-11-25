"""需求侧：谁真的被这条营销推到了「要花钱」那一步。

**为什么不是转发链**（2026-11-24 用户否掉上一版后重做）
------------------------------------------------------
上一版把「转发链」当受众，得出「19 次转发、粉中位 153、79% 是 <500 粉的小号」，
然后写成「谁被触达」。这是错的，两层原因：

1. 转发是**零成本动作**，`repostTimeline` 一页 9 条给的还是**最近**那批（尾部）。
   营销帖的转发尾部典型是打卡/抽奖/搬运号，它们不是买家，是投递管道本身。
2. 买家出现的**唯一可见位置是评论区**：票价、几号厅、抢不到、加价、退票——
   这些词只在「打算掏钱或已经掏钱」的人嘴里出现。

所以这里量三件不同的事，并**分开报**，绝不合并成一个「受众画像」：

- 商业帖 vs 纯内容帖的**评论量比**：生意帖有没有把人从「看预告」拉到「谈价格」；
- 评论里的**交易词**（抢/票价/黄牛/加价/退票…）与**意愿词**（想看/期待/必看）比例：
  交易词＝已经在掏钱的边缘，意愿词＝只是被种草；
- 说这些话的人的**性别/粉丝档**：这才是「谁在为它花钱」的可观测部分。

**硬边界**（写进卡片）：微博不提供票房、预售、购票转化；能测的只是
「公开表达的购买意愿」。要成交数据得接猫眼/淘票票的想看数与预售票房，
那是另一条数据源，本模块没有也不假装有。
"""

from __future__ import annotations

# 交易词：谈到钱、票、场次、加价——离成交最近的一层语言。
TRANSACT = (
    "抢不到", "抢票", "秒没", "加价", "溢价", "黄牛", "求票", "转票", "退票",
    "多少钱", "票价", "几号厅", "场次", "包场", "预售", "买票", "买到", "买了",
    "去看了", "看了imax", "imax", "首映礼", "点映", "票根",
)
# 意愿词：想看、期待、必看——种草阶段，离掏钱还有距离。
DESIRE = (
    "想看", "期待", "等不及", "必看", "冲了", "追", "蹲", "安排上", "约起来",
    "准备好了", "第一时间",
)

LOW_FAN = 500
BIGV = 50_000


def _fans(v):
    """粉丝数归一（接口会给 '1.2万' 这种串）。"""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return int(v)
    t = str(v).strip().replace(",", "")
    mult = 1
    for u, m in (("亿", 100_000_000), ("万", 10_000), ("w", 10_000), ("W", 10_000)):
        if t.endswith(u):
            t, mult = t[: -len(u)], m
            break
    try:
        return int(float(t) * mult)
    except ValueError:
        return None


def classify_comment(text: str) -> str:
    """一条评论属于哪一层：transact / desire / other。"""
    t = text or ""
    if any(w in t for w in TRANSACT):
        return "transact"
    if any(w in t for w in DESIRE):
        return "desire"
    return "other"


def _ts(v) -> float:
    """评论时间归一成时间戳。接口给的是 '11-24 21:05' 这类串，解析不出返回 0。"""
    from src.mongo_store import parse_when
    if isinstance(v, (int, float)):
        return float(v)
    if not v:
        return 0.0
    s = str(v).strip()
    w = parse_when(s)
    if w:
        return w.timestamp()
    # 评论时间常是 "11-24 21:05"（不带年份）：补当年再解析，否则整列时间戳为 0，
    # 高峰时段全空（2026-11-24 踩到：评论层高峰显示 9点/8点，其实是解析失败后的噪声）。
    import datetime as _dt
    import re as _re
    m = _re.match(r"^(\d{1,2})-(\d{1,2})\s+(\d{1,2}):(\d{2})", s)
    if m:
        mo, dd, hh, mi = (int(x) for x in m.groups())
        try:
            return _dt.datetime(_dt.date.today().year, mo, dd, hh, mi,
                                tzinfo=_dt.timezone(_dt.timedelta(hours=8))).timestamp()
        except ValueError:
            return 0.0
    return 0.0


def _tail(comments: list[dict]) -> list[dict]:
    out = []
    for c in comments:
        u = c.get("user") or {}
        out.append({
            "text": c.get("text") or "",
            "gender": u.get("gender") or "",
            "fans": _fans(u.get("followers_count")),
            "uid": str(u.get("id") or ""),
            "t": _ts(c.get("created_at")),
        })
    return out


def _stat(rows: list[dict]) -> dict:
    n = len(rows)
    if not n:
        return {"n": 0}
    kinds = {"transact": 0, "desire": 0, "other": 0}
    for r in rows:
        kinds[classify_comment(r["text"])] += 1
    want = [r for r in rows if classify_comment(r["text"]) in ("transact", "desire")]
    fans = sorted([r["fans"] for r in want if r["fans"]])
    g = {"m": 0, "f": 0, "?": 0}
    for r in want:
        g[r["gender"] if r["gender"] in ("m", "f") else "?"] += 1
    samples = [r["text"][:60] for r in want
               if classify_comment(r["text"]) == "transact"][:5]
    return {
        "n": n,
        "transact": kinds["transact"],
        "desire": kinds["desire"],
        "transact_share": round(kinds["transact"] / n, 3),
        "desire_share": round(kinds["desire"] / n, 3),
        "fans_median": fans[len(fans) // 2] if fans else None,
        "low_fan": round(sum(1 for f in fans if f < LOW_FAN) / len(fans), 3) if fans else None,
        "bigv": round(sum(1 for f in fans if f >= BIGV) / len(fans), 3) if fans else None,
        "gender": g,
        "n_gender_known": g["m"] + g["f"],
        "samples": samples,
    }


def demand(client, posts: list[dict], pages: int = 2, top: int = 5,
           is_commerce=None) -> dict:
    """抓高评论帖的评论区，按「商业动作帖 / 纯内容帖」两组分别统计。

    `is_commerce(p)` 由调用方注入（`actors.COMMERCE` 判定），这里不重复定义词汇表。
    """
    if is_commerce is None:
        return {}
    cand = [p for p in posts if p.get("mid")]
    cand.sort(key=lambda p: -(int(p.get("comments") or 0)))
    picked = cand[: max(1, top)]
    if not picked:
        return {}
    groups: dict[str, list[dict]] = {"commerce": [], "content": []}
    used = []
    for p in picked:
        try:
            got = []
            mx = None
            for _ in range(max(1, pages)):
                r = client.comments_web(p["mid"], max_id=mx) or {}
                data = r.get("data") or []
                if not data:
                    break
                got += data
                mx = r.get("max_id")
                if not mx:
                    break
        except Exception:                                   # noqa: BLE001
            got = []
        key = "commerce" if is_commerce(p) else "content"
        groups[key].extend(_tail(got))
        used.append({"mid": p["mid"], "name": p.get("name"),
                     "comments": p.get("comments"), "group": key, "picked": len(got)})
    cm_ids: dict[str, dict] = {}
    for key in ("commerce", "content"):
        for r in groups[key]:
            uid = str(r.get("uid") or "")
            if uid and uid not in cm_ids:
                cm_ids[uid] = {"uid": uid, "fans": r.get("fans"), "t": r.get("t")}
    out = {
        "used": used,
        "commenters": list(cm_ids.values()),
        "commerce": _stat(groups["commerce"]),
        "content": _stat(groups["content"]),
    }
    a, b = out["commerce"], out["content"]
    # 「生意帖把人拉到谈价格了吗」：交易词占比的差值（百分点）。
    if a.get("n") and b.get("n"):
        out["transact_gap"] = round((a["transact_share"] - b["transact_share"]) * 100, 1)
    return out

# ── 意愿指数（0~100）：把「交易词/意愿词的比例」压成一个跨品类可比的数 ──
# 为什么要有它：每张卡的评论区样本量、议题类型都不同（体育/硬件/民生/影视），
# 单看「交易词 1%」读者无从判断高低。指数用固定分母归一，让不同卡能横向排。
# 分母取的是**经验上限**，不是理论值：单议题评论里交易词到 10%、意愿词到 30%
# 就算「满格」。这两个数是先验（复联5 实测 0%/9%），后续用更多词条复校。
IDX_TRANSACT_FULL = 0.10
IDX_DESIRE_FULL = 0.30
IDX_BANDS = ((10, "几乎没有"), (30, "弱"), (55, "中"), (80, "强"), (101, "极强"))


def index(stat: dict) -> dict:
    """把一个 `_stat()` 结果压成 0~100 的意愿指数（交易词 6 成 + 意愿词 4 成）。"""
    t = float(stat.get("transact_share") or 0.0)
    d = float(stat.get("desire_share") or 0.0)
    if not stat.get("n"):
        return {"score": None, "band": "无样本", "transact": t, "desire": d}
    s = 60 * min(1.0, t / IDX_TRANSACT_FULL) + 40 * min(1.0, d / IDX_DESIRE_FULL)
    band = next(name for edge, name in IDX_BANDS if s < edge)
    return {"score": round(s), "band": band, "transact": t, "desire": d}

