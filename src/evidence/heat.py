"""热度异常卡——把「这个议题在某一刻突然涨了」做成可复核的证据。

## 为什么需要它

到 2026-11-24，证据卡只有三种来源：水军判据报警、狗哨报警、谣言报警。
而每天真正会让人问「发生了什么」的，是 `monitor.opinion` 里那十几格报警
（`z` 偏离自身基线）。它们此前只出现在 22:00 日结 ④ 段的一行文字里，没有卡，
也就没有「点开原帖核对」的入口。这张卡补的就是这一段。

## 身份怎么定（R1）

对象是「某议题的某一格」，`bucket_at` 是这一格的时间边界——它是事件本身的一部分，
不是我们怎么观测的（对比：抓取时刻、窗口大小都不进 key）。

## 这张卡不能证明什么

`z` 说的是「帖子来得比平时多」。它同样可以由一条高赞帖被集中搬运造成，
所以卡片必须同时给出归因（是不是压在少数原帖上）与新鲜度（`n_fresh`：
发布时刻真的落在这一格里的帖子数），否则就是把「我们自己采多了」说成「舆情涨了」。
"""
from __future__ import annotations
from src.endpoints import E

import time
from datetime import datetime, timedelta, timezone

from src import attribution as AT
from src.mongo_store import as_db

from . import pipeline as PL
from src.evidence import md as MD

CST = timezone(timedelta(hours=8))

# 归因窗口比桶略宽：桶边界上的帖子会跨边界，30 分钟窗口会漏掉一半
ATTR_MIN = 45


def _cst(v) -> datetime | None:
    """`opinion.at` 读回来是 naive UTC。"""
    if isinstance(v, datetime):
        return (v.replace(tzinfo=timezone.utc) if v.tzinfo is None else v).astimezone(CST)
    if isinstance(v, (int, float)) and v > 0:
        return datetime.fromtimestamp(float(v), CST)
    return None


def _row(d: dict) -> dict:
    z = d.get("z") or {}
    base = d.get("base") or {}
    # 时序集合的 metaField 是 meta，议题名在 meta.topic（不在顶层）
    topic = d.get("topic") or (d.get("meta") or {}).get("topic") or ""
    return {
        "topic": topic,
        "at": _cst(d.get("at")),
        "n_posts": int(d.get("n_posts") or 0),
        "n_uids": int(d.get("n_uids") or 0),
        "n_new_uids": int(d.get("n_new_uids") or 0),
        "new_face_ratio": d.get("new_face_ratio"),
        "n_fresh": int(d.get("n_fresh") or 0),
        "stale_share": d.get("stale_share"),
        "followers_median": d.get("followers_median"),
        "likes_median": d.get("likes_median"),
        "dup_share": d.get("dup_share"),
        "abstract_share": d.get("abstract_share"),
        "z": z.get("n_posts"),
        "z_uids": z.get("n_uids"),
        "base": base.get("n_posts"),
        "gap": bool(d.get("gap")),
        "after_gap": bool(d.get("after_gap")),
        "backfill": bool(d.get("backfill")),
        "after_backfill": bool(d.get("after_backfill")),
    }


def alarms(db, hours: float = 24, min_z: float = 2.5, limit: int = 20) -> list[dict]:
    """近 N 小时内偏离自身同时段基线的格，按 z 从大到小。"""
    db = as_db(db)
    since = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=hours)
    out = []
    for d in db["opinion"].find({"at": {"$gte": since}}, {"_id": 0}).sort("at", -1):
        if not d.get("alarm"):
            continue
        r = _row(d)
        if r["z"] is None or float(r["z"]) < min_z or not r["at"]:
            continue
        out.append(r)
    out.sort(key=lambda r: -abs(float(r["z"]) or 0))
    return out[:limit]


def verdict_of(r: dict) -> str:
    """先看「是不是我们自己采多了」，再看「是不是一条帖被搬」。"""
    if r["gap"] or r["backfill"]:
        return "heat_gap"
    return "heat"


def build(db, r: dict, with_attr: bool = True) -> dict:
    """把一格报警变成卡片需要的事实（不渲染）。"""
    db = as_db(db)
    d = dict(r)
    d["attr"] = None
    if with_attr and r["at"]:
        try:
            d["attr"] = AT.explain(db, r["topic"], r["at"], minutes=ATTR_MIN)
        except Exception as e:                    # noqa: BLE001
            d["attr_error"] = f"{type(e).__name__}: {e}"
    return d


def _fresh_read(d: dict) -> str:
    """新鲜度怎么读——`n_fresh == 0` 与「补采 0%」并不矛盾，多数帖的时间拿不到。"""
    n, fr = d["n_posts"], d["n_fresh"]
    if n <= 0:
        return "无"
    if fr == 0:
        return "**没有一条是当格发布的**，全是转发链或旧帖被搬进来"
    if fr / n < 0.5:
        return "少数是当格新发的，其余是存量被搬"
    return "多数是当格新发的，这一格确实是实时在动"


def _pct(v) -> str:
    return "-" if v is None else f"{float(v) * 100:.0f}%"


def _num(v) -> str:
    return "-" if v is None else f"{float(v):.0f}"


def _z(v) -> str:
    return "-" if v is None else f"{float(v):+.1f}"


def render(d: dict) -> str:
    at = d["at"].strftime("%m-%d %H:%M") if d["at"] else "?"
    z = d["z"]
    base = d["base"] or "none"
    stale = d.get("stale_share") or 0
    mark = "断档后 " if d["after_gap"] else ""
    mark += "补采后 " if d["after_backfill"] else ""
    mark = mark or "无"

    L = [
        f"### 这一格：{d['topic']} · {at} 来了 **{d['n_posts']} 帖 / {d['n_uids']} 个号**",
        "",
        f"比它自己平时同时段多 **{z:+.1f} 个稳健标准差**（基线来源 `{base}`）。"
        f"统计的是 30 分钟窗口里的**新增量**，不是累计量。",
        "",
        "### 1. 这个「涨」是真的吗",
        "",
        "| 看什么 | 值 | 怎么读 |",
        "|---|---|---|",
        f"| 帖量 | {d['n_posts']} 帖 | z = **{_z(z)}** |",
        f"| 参与账号 | {d['n_uids']} 个（新面孔 {d['n_new_uids']}） | z号 {_z(d['z_uids'])} |",
        f"| 发布时刻真落在这一格 | {d['n_fresh']} / {d['n_posts']} 帖 | {_fresh_read(d)} |",
        f"| 「陈货」占比 | {_pct(d['stale_share'])} | 发布超 24 小时才被抓到的比例；>50% 说明这一格是补采 |",
        f"| 采集标记 | {mark} | 带「断档后/补采后」的报警多半是采集节奏问题 |",
        "",
        "> 标了「断档后 / 补采后」时，**先怀疑我们自己的采集**：上一轮没跑完、"
        "或搜索返回了旧帖，都会让一格突然变多。",
        "",
    ]

    a = d.get("attr")
    if a:
        conc = a.get("concentration") or {}
        seeds = a.get("seeds") or []
        L += [
            "### 2. 帖子从哪来（归因）",
            "",
            f"- 结论：**{a.get('verdict') or '?'}**（窗口 {a.get('minutes')} 分钟 · "
            f"{a.get('n_posts')} 帖 / {a.get('n_uids')} 号 / {a.get('n_seeds')} 条原帖）",
            f"- 集中度：top1 占 **{_pct(conc.get('top1'))}**、top3 占 **{_pct(conc.get('top3'))}**",
            "",
        ]
        if seeds:
            L += ["| 原帖 | 转发 | 占比 | 作者 | 粉丝 | 赞 | 原文（点开核对） |",
                  "|---|---|---|---|---|---|---|"]
            for s in seeds[:5]:
                t = MD.cell(s.get("text") or "", 34)
                L.append(('| `{}` | {} | {} | {} | {} | {} | [{}](' + E.base.m + '/detail/{}) |').format(
                    s.get("mid"), s.get("n"), _pct(s.get("share")),
                    s.get("author_name") or "-", s.get("author_followers"),
                    s.get("likes"), t or "-", s.get("mid")))
            L.append("")
        amps = a.get("amplifiers") or []
        if amps:
            names = "、".join("{}（{} 条）".format(x.get("name") or x.get("uid"), x.get("n"))
                             for x in amps[:4])
            L += [f"- 放大器：{names}", ""]
        L += [
            "读法：**top1/top3 高 = 一条帖被集中搬运**（高赞帖被转进各种群和超话）；"
            "top3 低而帖量高，才是「很多人在各说各的」。",
            "",
        ]
    elif d.get("attr_error"):
        L += [f"> 归因没跑成：`{d['attr_error']}`（这张卡只有热度，没有来源）", ""]

    L += [
        "### 3. 这批号长什么样",
        "",
        f"- 粉丝中位 {_num(d['followers_median'])} · 赞中位 {_num(d['likes_median'])} · "
        f"同文占比 {_pct(d['dup_share'])} · 抽象/整活占比 {_pct(d['abstract_share'])}",
        f"- 新面孔 {d['n_new_uids']}/{d['n_uids']}（{_pct(d['new_face_ratio'])}）"
        "——新面孔多说明是这波才出现的号，但也可能是我们以前没采到过它们",
        "",
        "### 4. 你可以自己复核",
        "",
        "1. 点开上面任意一条原帖，看它现在的转发/赞，和卡里记的对不对得上；",
        f"2. `bash mongo.sh trend {d['topic']} --days 2` 看这一格前后的曲线，判断是尖峰还是台阶；",
        f'3. `bash mongo.sh why {d["topic"]} --at "{at}"` 复算归因；',
        "4. 若卡上标了「补采后」，把 `n_fresh` 与 `n_posts` 一比，就知道有多少是我们晚采的。",
        "",
        "### 5. 这张卡证明不了什么",
        "",
        "- z 高只说明**帖子来得比平时多**，不说明有人组织；",
        "- 同一条高赞帖被大量转发，也会造出同样的尖峰（看 §2 的 top1 占比）；",
        "- 我们只覆盖 16 个议题、每轮只跑 6 个，**没报警 ≠ 没发生**；",
        "- 采集靠关键词搜索，平台排序决定了我们看见什么，这是所有结论的上限。",
    ]
    return "\n".join(L)


def one(db, r: dict, with_attr: bool = True) -> Card:
    d = build(db, r, with_attr)
    at = d["at"].strftime("%m%d-%H%M") if d["at"] else "?"
    key = "{}|{}|{}".format(d["topic"], at, (d.get("attr") or {}).get("verdict"))
    # 唯一出口（R23）：正文与卡头照旧在本地拼，但「造卡」这件事归 pipeline。
    c = PL.raw(
        "heat",
        "{}·{}".format(d["topic"], at),
        render(d),
        verdict_of(d),
        "{} 帖 · z={:+.1f}".format(d["n_posts"], d["z"]),
        at=datetime.now(CST),        # 卡头写抓取时刻；被观察的那一格在 subject 与正文里
    )
    c.evidence_key = key
    return c
