"""扩散链分层与「受众」画像。

## 两个不同的群体

- **首发的人**（首屏那 20 条）：营销执行方和媒体 —— 卖方。
- **转发/评论的人**：真正被触达的人 —— 买方。

原卡片把前者当成了全部。这里补后者的两个可测维度：**时间分层**与**性别/粉丝结构**。
年龄拿不到（他人主页不显示），地域只能逐号查主页（贵且覆盖低），设备字段在搜索
接口里是混合的（`source` 常常是认证头衔），因此都不进结论。

## 时间分层为什么重要

营销投放的形态是「小号先铺、大V 后接」，自然扩散是「大V 先发、小号跟进」。
差别在**第一个小时里谁先出现**，所以按 0~10 分钟 / 10~60 分钟 / 1~6 小时 / 6 小时以上
分层，各层看小号占比与粉丝中位。

## 口径约束

`repostTimeline` 一页 9 条，给的是**最近**的转发（不是全量、也不是最早的那批）。
所以「0~10 分钟」这一层实际是「靠近抓取时刻最近的转发里，发布时间离原帖最近的」，
卡片上必须写明这一点，否则会被读成「首发 10 分钟内的全部转发」。
"""
from __future__ import annotations

REPOST_API = "https://m.weibo.cn/api/statuses/repostTimeline"
LAYERS = ((0, 600, "0~10 分钟"), (600, 3600, "10~60 分钟"),
          (3600, 6 * 3600, "1~6 小时"), (6 * 3600, 10 ** 9, "6 小时以上"))


def _ts(v) -> float:
    """转发时间：接口给的是 'Sun Nov 24 12:03:00 +0800 2026' 这种串。"""
    from src.mongo_store import parse_when
    try:
        dt = parse_when(str(v or ""))
        return dt.timestamp() if dt else 0.0
    except Exception:  # noqa: BLE001
        return 0.0


def _fans(u: dict) -> int | None:
    v = u.get("followers_count")
    if v is None:
        v = u.get("followers_count_str")
    try:
        s = str(v)
        if s.endswith("万"):
            return int(float(s[:-1]) * 10000)
        return int(v)
    except (TypeError, ValueError):
        return None


def reposts_of(get_json, mid: str, pages: int = 1) -> list[dict]:
    """抓一条帖的转发链（最近几页）。返回 [{uid,name,gender,fans,t}]。"""
    out: list[dict] = []
    for page in range(1, max(1, pages) + 1):
        try:
            r = get_json("%s?id=%s&page=%d" % (REPOST_API, mid, page)) or {}
        except Exception:  # noqa: BLE001
            break
        data = r.get("data") or []
        # m.weibo.cn 的 repostTimeline 是**两层**包装：{"ok":1,"data":{"data":[...],
        # "total_number":N,"max":...}}。直接对 r["data"] 迭代拿到的是键名字符串，
        # 于是报 `'str' object has no attribute 'get'`（2026-11-24 踩到）。
        if isinstance(data, dict):
            data = data.get("data") or []
        if not data:
            break
        for d in data:
            u = d.get("user") or {}
            out.append({
                "uid": str(u.get("id") or ""),
                "name": u.get("screen_name") or "",
                "gender": u.get("gender") or "",
                "fans": _fans(u),
                "t": _ts(d.get("created_at")),
            })
    return out


def layers(items: list[dict], origin_ts: float) -> list[dict]:
    """按「转发距原帖发布多久」分层，各层算小号占比与粉丝中位。"""
    out = []
    for lo, hi, label in LAYERS:
        sel = [x for x in items
               if x.get("t") and 0 <= (x["t"] - origin_ts) < hi]
        if lo:
            sel = [x for x in sel if (x["t"] - origin_ts) >= lo]
        if not sel:
            continue
        fans = [x["fans"] for x in sel if x.get("fans") is not None]
        fans.sort()
        out.append({
            "label": label, "n": len(sel),
            "small": round(sum(1 for f in fans if f < 500) / max(1, len(fans)), 3),
            "bigv": round(sum(1 for f in fans if f >= 50000) / max(1, len(fans)), 3),
            "fans_median": fans[len(fans) // 2] if fans else None,
            "n_fans_unknown": len(sel) - len(fans),
        })
    return out


def audience(items: list[dict]) -> dict:
    """转发者画像：性别、粉丝档。年龄/地域/设备不可得（见模块 docstring）。"""
    if not items:
        return {}
    g = {"m": 0, "f": 0, "?": 0}
    fans = []
    for x in items:
        g[x.get("gender") or "?"] = g.get(x.get("gender") or "?", 0) + 1
        if x.get("fans") is not None:
            fans.append(x["fans"])
    fans.sort()
    known = g.get("m", 0) + g.get("f", 0)   # 「已知」= 有 m/f 标注的，不含 ?
    # （原来写成 sum(1 for v in g.values() if v) - g["?"] 会算成「有几个性别取值」=2）
    return {
        "n": len(items),
        "gender": g,
        "n_gender_known": known,
        "fans_median": fans[len(fans) // 2] if fans else None,
        "small": round(sum(1 for f in fans if f < 500) / max(1, len(fans)), 3),
        "bigv": round(sum(1 for f in fans if f >= 50000) / max(1, len(fans)), 3),
        "n_uids": len({x["uid"] for x in items if x.get("uid")}),
    }


def collect(client, posts: list[dict], pages: int = 1, top: int = 3) -> dict:
    """对转发最多的 top 条帖各抓一页转发链，合起来算分层与画像。"""
    cand = sorted(posts, key=lambda p: -(int(p.get("reposts") or 0)))[:max(1, top)]
    items: list[dict] = []
    used = []
    for p in cand:
        mid = str(p.get("mid") or "")
        if not mid:
            continue
        got = reposts_of(client.s.get_json, mid, pages)
        used.append({"mid": mid, "name": p.get("name"), "reposts": p.get("reposts"),
                     "picked": len(got), "origin": p.get("when")})
        # 原帖发布时刻：probe 给的 when 是 "Sat Nov 21 14:35:45 +0800 2026" 这种
        # 日期串，必须走 parse_when；`_ts()` 只吃 epoch 或 ISO，对它是返回 0，
        # 于是分层窗口全部落空（2026-11-24 踩到：§2.5 整段不出现）。
        w = p.get("when")
        origin = (parse_when(w).timestamp() if parse_when(w) else 0.0)             if isinstance(w, str) else float(w or 0)
        for x in got:
            x["origin"] = origin
        items.extend(got)
    if not items:
        return {}
    # 分层的参照点用「被采样的那几条帖里最早的转发」——各帖原帖时间不同，
    # 混在一起按绝对时间分桶会把不同事件叠在一起。
    merged: dict[str, list[dict]] = {}
    for x in items:
        merged.setdefault(str(x.get("origin") or 0), []).append(x)
    lay: list[dict] = []
    for origin, group in merged.items():
        for l in layers(group, float(origin or 0)):
            lay.append(l)
    # 合并同名层（各帖加总）
    agg: dict[str, dict] = {}
    for l in lay:
        a = agg.setdefault(l["label"], {"label": l["label"], "n": 0, "small": 0.0,
                                        "bigv": 0.0, "fans_median": None})
        a["n"] += l["n"]
        a.setdefault("_parts", []).append(l)
    for a in agg.values():
        parts = a.pop("_parts")
        a["small"] = round(sum(p["small"] * p["n"] for p in parts) / max(1, a["n"]), 3)
        a["bigv"] = round(sum(p["bigv"] * p["n"] for p in parts) / max(1, a["n"]), 3)
        ms = [p["fans_median"] for p in parts if p.get("fans_median") is not None]
        a["fans_median"] = sorted(ms)[len(ms) // 2] if ms else None
    order = {lbl: i for i, (_, _, lbl) in enumerate(LAYERS)}
    return {
        "used": used,
        "layers": sorted(agg.values(), key=lambda a: order.get(a["label"], 9)),
        "audience": audience(items),
        # 原始转发者行（uid/fans/t）：触达层画像要按 uid 做三层重叠，
        # 聚合后的 layers 已经丢了个体。2026-11-24 加。
        "items": [{"uid": str(x.get("uid") or ""), "fans": x.get("fans"),
                   "t": x.get("t"), "gender": x.get("gender")} for x in items],
    }
