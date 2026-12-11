"""触达层画像：一次营销烧到了哪一层人。

**为什么按三层分**（2026-11-24 用户定：能回答「烧到哪一层」，不能回答「谁买了」）
--------------------------------------------------------------------------
同一条热搜下面有三批**完全不同**的人，把它们合成一个「受众画像」是最常见的错：

| 层 | 谁 | 动作成本 | 能说明什么 | 不能说明什么 |
|---|---|---|---|---|
| 发帖 | 营销方、媒体、粉丝团 | 高（要写字配图） | 谁在推、推给谁看 | 这些人不会被触达，他们是水源 |
| 转发 | 打卡号、抽奖号、搬运号 | 极低（一键） | 内容被搬了多远 | 转发者不一定是读者，很多是投递管道 |
| 评论 | 真正停下来讲话的人 | 中（要打字） | 内容落到谁眼里、聊什么 | 也不等于买了 |

所以这里**只做画像与重叠度**，不做「受众=买家」的任何推断。买家在
`src/evidence/demand.py` 那条线（评论区的交易词）里量，两处都写清边界。

**可测的三样**
1. 粉丝档分布（<500 / 500~5k / 5k~5万 / ≥5万 / 未知）与粉中位；
2. 动作时段分布（按动作时刻统计，不是账号的历史活跃时段——后者要逐号查主页）；
   发帖层用发布时刻，转发/评论层用抓到的动作时刻，三者口径一致才可比；
3. 三层之间的**账号重叠**（同一个人既发帖又转发，说明是自家人；三层全不重叠，
   说明触达链是分开的三拨人）。
"""

from __future__ import annotations

import time

FANS = (
    (0, 500, "<500"),
    (500, 5_000, "500~5k"),
    (5_000, 50_000, "5k~5万"),
    (50_000, 10 ** 12, "≥5万"),
)
TIERS = ("发帖", "转发", "评论")
CST_OFFSET = 8 * 3600


def _fans(v):
    """粉丝数归一：接口会给 '1.2万' 这种串，也可能是 None。"""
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


def bucket(fans: int | None) -> str:
    """粉丝档。`None` 与「没测到」一律进「未知」，绝不并进 <500。"""
    if fans is None or fans <= 0:
        return "未知"
    for lo, hi, name in FANS:
        if lo <= fans < hi:
            return name
    return "未知"


def hour_of(ts: float | None) -> int | None:
    """动作时刻 → 北京时间的小时（0~23）。拿不到时间返回 None。"""
    try:
        t = float(ts or 0)
    except (TypeError, ValueError):
        return None
    if t <= 0:
        return None
    return int(((t + CST_OFFSET) // 3600) % 24)


def tier(rows: list[dict]) -> dict:
    """一层人的画像。

    `rows` 每项：`{"uid","fans","t"}`（`fans` 可为 None，`t` 是动作时间戳，可缺）。
    """
    uids, buckets = [], {"<500": 0, "500~5k": 0, "5k~5万": 0, "≥5万": 0, "未知": 0}
    fans_seen, hours = [], [0] * 24
    # 2026-12-11：粉丝档与中位数都按**号**算，不按行算。一张卡上评论层 151 个号却印
    # 「<500 粉 158」——因为同一号的多条评论各计了一次，分母（号数）与分子（行数）打架。
    # 同一号取第一条有粉丝数的值（后到的多为 None）。
    _fan_of: dict[str, int | None] = {}
    for r in rows:
        uid = str(r.get("uid") or "")
        if not uid:
            continue
        uids.append(uid)
        f = _fans(r.get("fans"))
        if uid not in _fan_of or (_fan_of[uid] in (None, 0) and f):
            _fan_of[uid] = f
        h = hour_of(r.get("t"))
        if h is not None:
            hours[h] += 1
    for uid in set(uids):
        f = _fan_of.get(uid)
        buckets[bucket(f)] += 1
        if f and f > 0:
            fans_seen.append(f)
    n = len(uids)
    uniq = len(set(uids))
    fans_seen.sort()
    top = sorted(range(24), key=lambda i: -hours[i])[:3]
    return {
        "n": n,
        "n_uids": uniq,
        "buckets": buckets,
        "measured": len(fans_seen),
        "fans_median": fans_seen[len(fans_seen) // 2] if fans_seen else None,
        "hours": hours,
        "top_hours": [i for i in top if hours[i] > 0],
        "uids": set(uids),
    }


def _share(t: dict, name: str) -> float | None:
    m = t.get("measured") or 0
    if m <= 0:
        return None
    return round(t["buckets"].get(name, 0) / m, 3)


def small_share(t: dict) -> float | None:
    return _share(t, "<500")


def bigv_share(t: dict) -> float | None:
    return _share(t, "≥5万")


def reach(posters: list[dict], reposters: list[dict], commenters: list[dict]) -> dict:
    """三层画像 + 重叠度。输入都是 `{uid,fans,t}` 形式的行。"""
    ts = {
        "发帖": tier(posters),
        "转发": tier(reposters),
        "评论": tier(commenters),
    }
    u = {k: v["uids"] for k, v in ts.items()}
    inter = {
        "发帖∩转发": len(u["发帖"] & u["转发"]),
        "发帖∩评论": len(u["发帖"] & u["评论"]),
        "转发∩评论": len(u["转发"] & u["评论"]),
        "三层都有": len(u["发帖"] & u["转发"] & u["评论"]),
    }

    def jac(a: set, b: set) -> float | None:
        if not a or not b:
            return None
        return round(len(a & b) / len(a | b), 3)

    out = {
        "tiers": ts,
        "inter": inter,
        "jaccard": {
            "发帖/转发": jac(u["发帖"], u["转发"]),
            "发帖/评论": jac(u["发帖"], u["评论"]),
            "转发/评论": jac(u["转发"], u["评论"]),
        },
        "verdict": "",
    }
    out["verdict"] = _verdict(out)
    # 渲染用：去掉 set（不能序列化，也不该出现在卡里）
    for v in ts.values():
        v.pop("uids", None)
    return out


def _verdict(r: dict) -> str:
    """一句话读法：三层是不是同一拨人。

    判定用**比例**不用绝对数：252 个评论者里有 1 个也发过帖，那是活跃用户，
    不是「自家人」。只有当重合账号占到最小那层的 5%（且 ≥3 个）才叫自家人。
    """
    t = r["tiers"]
    a, b, c = small_share(t["发帖"]), small_share(t["转发"]), small_share(t["评论"])
    n_all = min([t[k]["n_uids"] for k in TIERS if t[k]["n_uids"]] or [0])
    ov = r["inter"]["三层都有"]
    rc = r["inter"]["转发∩评论"]
    insider = ov >= max(3, int(0.05 * n_all)) and n_all > 0
    if not t["转发"]["n_uids"] and not t["评论"]["n_uids"]:
        return "只有发帖层有样本（没抓转发链与评论），看不出触达"
    # 2026-12-11：只缺一层时别说成「三层是三拨人」——转发层 0 是「没抓」不是「没人」，
    # 读法必须把这层摘出去，否则读者会把 0 当成真实读数（R7：缺失≠0）。
    if not t["转发"]["n_uids"]:
        head = "转发层没有样本（快速模式没抓转发链，不是「没人转」）；只说发帖与评论两层"
        if a is not None and c is not None and abs(a - c) >= 0.30:
            head += f"：发帖层小号 {a:.0%}、评论层 {c:.0%}"
        return head
    if not t["评论"]["n_uids"]:
        head = "评论层没有样本（没抓评论区，不是「没人评」）；只说发帖与转发两层"
        if a is not None and b is not None and abs(a - b) >= 0.30:
            head += f"：发帖层小号 {a:.0%}、转发层 {b:.0%}"
        return head

    if insider:
        head = f"三层有 {ov} 个账号同时发帖+转发+评论（占最小层 {ov / max(1, n_all):.0%}），是自家人"
    else:
        head = (f"三层基本是三拨人：三层同时出现的只有 {ov} 个号"
                f"（最小层 {n_all} 个号，{ov / max(1, n_all):.1%}），够不上「自家人」")
        if rc:
            head += f"；另有 {rc} 个号既转发又评论 —— 那是活跃读者，不是推手"
    if a is not None and b is not None and (a - b) >= 0.30:
        head += f"；发帖层小号 {a:.0%} 明显多于转发层 {b:.0%}"
    elif b is not None and c is not None and (b - c) >= 0.30:
        head += f"；转发层小号 {b:.0%} 明显多于评论层 {c:.0%}"
    elif a is not None and c is not None and (a - c) >= 0.30:
        head += f"；发帖层小号 {a:.0%} 明显多于评论层 {c:.0%}"
    return head


def _fmt_share(v: float | None) -> str:
    return "—" if v is None else f"{v:.0%}"


def render_lines(d: dict) -> list[str]:
    """把 `reach()` 的结果渲染成卡片里的几行。"""
    if not d:
        return []
    t = d["tiers"]
    out = [
        "## 2.8 触达层画像（三拨人，不是一个受众）",
        "",
        "| 层 | 号数 | <500粉 | 500~5k | 5k~5万 | ≥5万 | 未知 | 粉中位 | 高峰时段 |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for k in TIERS:
        v = t[k]
        bk = v["buckets"]
        hrs = "、".join(f"{h}点" for h in v["top_hours"][:2]) or "—"
        med = v["fans_median"] if v["fans_median"] is not None else "—"
        out.append(
            "| %s | %d | %d | %d | %d | %d | %d | %s | %s |"
            % (k, v["n_uids"], bk["<500"], bk["500~5k"], bk["5k~5万"],
               bk["≥5万"], bk["未知"], med, hrs)
        )
    j = d["jaccard"]
    out += [
        "",
        "**重叠度**（同一批号出现在两层＝自家人；全不重叠＝三拨人）："
        f"发帖∩转发 {d['inter']['发帖∩转发']} · 发帖∩评论 {d['inter']['发帖∩评论']} · "
        f"转发∩评论 {d['inter']['转发∩评论']} · 三层都有 {d['inter']['三层都有']}"
        f"（Jaccard 发帖/转发 {_fmt_share(j['发帖/转发'])}、"
        f"发帖/评论 {_fmt_share(j['发帖/评论'])}、转发/评论 {_fmt_share(j['转发/评论'])}）",
        "",
        f"**读法**：{d['verdict']}",
        "",
        "**口径**：粉丝档的分母是**测到粉丝数的号**，`未知` 单列、不算低粉；"
        "高峰时段是「在本词条上的动作时刻」，不是账号的历史活跃时段（后者要逐号查主页）；"
        "这张表回答「营销烧到了哪一层人」，不回答「谁买了」。"
        f"（生成时间 {time.strftime('%H:%M')}）",
        "",
    ]
    return out
