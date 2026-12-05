"""说法传记：把一条说法的生命周期写成五段（claim 卡的主干）。

为什么要有它：claim 卡以前的形状是「一堆单点数字 + 三段固定模板」，
结论只有「低粉为主扩散 / 结构未见异常」两种，读到第二张就知道第三张长什么样。
用户要的不是更多指标，是**变化**与**对立面**：

    ① 谁最早说的      —— 时间戳 + 这个号是谁（粉丝/是否机构）
    ② 演化到第几版     —— drift.versions 的版本链（谁改了什么词）
    ③ 谁在放大        —— 簇内 top3 号（帖子数 / 粉丝）
    ④ 有没有人反驳     —— rebut.reports 的声量对比（政务/媒体/个人）
    ⑤ 现在是什么阶段   —— 近 3 小时 vs 前 3 小时 vs 更早的帖量比

全部读库，零额外请求。每一段都只印「数字 + 一句话判读」，
判读措辞刻意保守（「我们采到的样本里」），因为这只是快手筛，不是通稿。
"""

from __future__ import annotations

import datetime as dt
from collections import Counter

from src import drift as DR
from src import rebut as RB
from src import times as T


def _ts(r: dict) -> float:
    return float(T.pub_ts(r) or 0.0)


def _fans(r: dict) -> int | None:
    from src.nums import to_int
    v = to_int(r.get("followers"), None)
    return v if (v and v > 0) else None


def _kind(name: str) -> str:
    from src.account_kind import kind_of
    return kind_of(name or "")


def _phase(rows: list[dict], now: float | None = None) -> dict:
    """按发布时间把帖子分到 近3h / 3~6h / 6~24h / 更早 四档，判断阶段。

    只做四档而不是画曲线：档位少了不会被一两帖的抖动带跑，
    而且卡上要能一眼看完（R28：印出来的每个数都得能被人反驳）。
    """
    now = now or dt.datetime.now(dt.timezone.utc).timestamp()
    ts = [_ts(r) for r in rows]
    ts = [t for t in ts if t > 0]
    if not ts:
        return {"phase": "无时间", "b": [0, 0, 0, 0], "age_h": None}
    b = [0, 0, 0, 0]
    for t in ts:
        age = (now - t) / 3600.0
        if age <= 3:
            b[0] += 1
        elif age <= 6:
            b[1] += 1
        elif age <= 24:
            b[2] += 1
        else:
            b[3] += 1
    age_h = (now - min(ts)) / 3600.0
    if b[0] == 0 and b[1] == 0:
        phase = "已停" if b[2] + b[3] else "无数据"
    elif b[0] >= b[1] * 2 and b[0] >= 3:
        phase = "上升"
    elif b[0] >= b[1] and b[0] > 0:
        phase = "平台"
    else:
        phase = "衰减"
    return {"phase": phase, "b": b, "age_h": age_h}


def build(rows: list[dict], now: float | None = None) -> dict:
    """把一批帖子（同一说法簇）汇总成传记五段。"""
    if not rows:
        return {}
    rows = [r for r in rows if r.get("text")]

    # ① 最早
    first = min(rows, key=_ts) if rows else None
    first_at = T.fmt(_ts(first)) if first else ""
    first_kind = _kind(first.get("name")) if first else ""
    first_fans = _fans(first) if first else None

    # ② 版本链
    try:
        vers = DR.versions(rows) or []
    except Exception:                                  # noqa: BLE001
        from src.safe import skip as _skip
        _skip(__file__, None)
        vers = []

    # ③ 放大者
    cnt = Counter(str(r.get("uid") or "") for r in rows if r.get("uid"))
    amp = []
    for uid, n in cnt.most_common(3):
        name = next((r.get("name") for r in rows if str(r.get("uid")) == uid), "")
        fans = next((_fans(r) for r in rows if str(r.get("uid")) == uid), None)
        amp.append({"uid": uid, "name": name or "", "n": n, "fans": fans})

    # ④ 反驳声量
    try:
        rep = RB.reports(rows, limit=3) or {}
    except Exception:                                  # noqa: BLE001
        from src.safe import skip as _skip
        _skip(__file__, None)
        rep = {}

    # ⑤ 阶段
    ph = _phase(rows, now)

    # ⑥ 接棒：最近 3 小时里，机构/媒体/政务号占多大比例。
    #    实测（10 天 8,370 个决策点）：基线 46.3% 的「说法」未来 12h 还会涨；
    #    过去 3h 机构占比 80%+ 的那批是 61.0%（n=136）、50~80% 是 53.1%（n=561），
    #    而「帖量高」「加速」两类规则都**低于**基线（40 帖以上只有 30.9%）——
    #    也就是说：**能预测的不是热度，是「谁接了棒」**。
    now = now or dt.datetime.now(dt.timezone.utc).timestamp()
    rec = [r for r in rows if (_ts(r) or 0) > now - 3 * 3600]
    carry = {"n": len(rec), "org": None}
    if rec:
        org = sum(1 for r in rec if _kind(r.get("name")) in ("gov", "media", "org"))
        carry["org"] = org / len(rec)

    return {
        "n_posts": len(rows),
        "n_uids": len(cnt),
        "first": {"at": first_at, "name": (first or {}).get("name") or "",
                  "kind": first_kind, "fans": first_fans},
        "versions": vers,
        "amp": amp,
        "rebut": rep,
        "phase": ph,
        "carry": carry,
    }


def priority(b) -> tuple[str, str]:
    """把「阶段 + 接棒」折成一个是否值得追的判断（不报概率）。

    为什么只敢给档位不给数字：两种标签都测过 ——
    续传（未来 12h ≥ 过去 3h）测试集 AUC 0.550；二次爆发 AUC 0.518；
    都跑输「全判涨」的基线。所以卡上只能写「先看哪条」，不能写「几成会涨」。
    """
    ph = (b or {}).get("phase") or {}
    carry = (b or {}).get("carry") or {}
    st = ph.get("phase") or ""
    org = carry.get("org") or 0.0
    if st == "上升":
        return "值得追", "近 3 小时还在涨，现在看还来得及（这条只说明趋势，不预测幅度）"
    if st == "平台" and org >= 0.5:
        return "值得追", "增速平了但机构/媒体仍在接棒，通常还会有一轮转载"
    if st in ("衰减", "已停"):
        return "可以略过", "已经过峰（近 3 小时新增明显低于前段），再跟只能看到长尾"
    if org >= 0.8:
        return "值得追", "虽然不在增长，但机构密集接棒，通常还会有一轮转载"
    return "中立", "没有明显增长也没有停，先放着"


def lines(b: dict) -> list[str]:
    """渲染成卡上的几行；没有数据时给「没有」而不是省略（读者要能区分）。"""
    if not b:
        return ["", "## 1.85 说法传记", "", "- 没有可用样本，这一节跳过", ""]

    out = ["", "## 1.85 说法传记（一条说法从哪来、被改成几版、谁在推、现在什么阶段）", ""]

    f = b.get("first") or {}
    if f.get("at"):
        who = f.get("name") or "(未知号)"
        k = f.get("kind") or ""
        fans = f.get("fans")
        out.append("- **最早**：%s —— %s（%s%s）" % (
            f["at"], who, k or "类型未知",
            "· 粉丝 %s" % fans if fans else ""))
    else:
        out.append("- **最早**：样本里没有可解析的发布时间")

    vers = b.get("versions") or []
    if vers:
        out.append("- **演化**：这条说法在样本里有 **%d 个版本**（判定标准：抹掉骨架后 4-gram 重合 <0.25 才算新版）"
                   % len(vers))
        for v in vers[:3]:
            add = "、".join((v.get("added") or [])[:3])
            rm = "、".join((v.get("removed") or [])[:2])
            out.append("  - %s · %s 条%s%s" % (
                T.fmt(v.get("t") or 0), v.get("n") or 0,
                " · 新增「%s」" % add if add else "",
                " · 去掉「%s」" % rm if rm else ""))
    else:
        out.append("- **演化**：样本里没有可辨识的版本差（要么各写各的，要么都是同一段）")

    amp = b.get("amp") or []
    if amp:
        out.append("- **放大**：发得最多的 3 个号 —— " + "；".join(
            "%s（%d 帖%s）" % (a["name"] or a["uid"], a["n"],
                             "· 粉丝 %s" % a["fans"] if a.get("fans") else "")
            for a in amp))
    else:
        out.append("- **放大**：样本里没有重复发帖的号")

    rep = b.get("rebut") or {}
    if rep.get("n"):
        out.append("- **反驳**：样本里含辟谣/不实字样的帖 **%d 条**（政务 %d / 媒体 %d / 个人 %d）"
                   % (rep.get("n", 0), rep.get("gov", 0), rep.get("media", 0), rep.get("person", 0)))
    else:
        out.append("- **反驳**：样本里没有含「辟谣/不实/造谣」字样的帖"
                   "（只说明我们采到的样本里没有，不代表这件事没有被辟谣）")

    carry = b.get("carry") or {}
    if carry.get("n"):
        org = carry.get("org")
        tag = "机构/媒体接棒" if (org or 0) >= 0.5 else "自媒体与个人在传"
        out.append("- **接棒**：最近 3 小时 %d 帖，其中机构/媒体/政务 **%.0f%%** —— %s"
                   "（同一批数据里：机构占比 80%%+ 的说法 61%% 在 12 小时后还在涨，"
                   "10%% 以下的只有 46%%；这就是「能预测的不是热度，是谁接了棒」的唯一依据）"
                   % (carry["n"], 100 * (org or 0), tag))

    ph = b.get("phase") or {}
    # 2026-12-05：这里原来把 priority() 写在 if 里面，没有阶段数据时
    # _lv/_why 未绑定 → UnboundLocalError，整段传记被 except 吞掉。
    _lv, _why = priority(b)
    if ph.get("b"):
        b0, b1, b2, b3 = ph["b"]
    else:
        b0 = b1 = b2 = b3 = 0
    out.append("- **要不要追**：**%s** —— %s" % (_lv, _why))

    out.append("- **阶段**：**%s** —— 近 3 小时 %d 帖 / 3~6 小时 %d / 6~24 小时 %d / 更早 %d（最早一条在 %.1f 小时前）"
                   % (ph.get("phase"), b0, b1, b2, b3, ph.get("age_h") or 0))
    out.append("")
    return out
