"""谁在团建：这批转发者之间，像不像一伙人。

为什么要有这一段（2026-12-01，用户的原话）：
「现在已经能出『4 个文化号 + 3 个娱乐号』，接着该给『这 7 个号是不是同一批注册、
同一套话术』，那才是能定性的部分。」

两个可复核的问题，各自独立回答，**都不单独下结论**：
1. **同一批注册**：这批号里有没有 ≥2 个号在同一天注册？给日期、号数，并给一个
   基线——同一份缓存里「随便两个号同日注册」的比例。没有基线，任何「3 个人同一天」
   都会被当成异常（这是本项目反复踩的坑：`低粉=可疑` 就是这么错的）。
2. **同一套话术**：把每个号**自己写的转发语**抹成产线骨架（`generator.skeleton`），
   看最大骨架簇罩住几个号。全是「转发微博」四个字说明这批人压根没说话，
   那就只能说「没有文案层证据」，不能反过来当清白。

定性口径（写进卡里，不写进这个模块）：
- 两条都命中 → 「同一批人、同一套话」是可复核的事实，再谈是不是投放；
- 只命中注册 → 可能是同一渠道引来的一批新号（粉丝团、活动报名），不是投放证据；
- 只命中话术 → 可能是同一段通稿被不同人转发（媒体分发），也不是投放证据；
- 都没命中 → 这批号之间没有可见的组织痕迹。
"""

from __future__ import annotations

from collections import defaultdict

from src import generator as GEN

DAY = 86400.0
MIN_DAY_UIDS = 2


def _day(ts: float | None) -> str:
    if not ts:
        return ""
    import datetime as _dt
    try:
        return _dt.datetime.fromtimestamp(float(ts)).strftime("%Y-%m-%d")
    except Exception:                                    # noqa: BLE001
        return ""


def same_batch(uids, cache: dict) -> dict:
    """同批注册：按注册日分组，给最大组与基线。"""
    days: dict[str, list[str]] = defaultdict(list)
    for u in uids:
        uid = str(u or "")
        if not uid:
            continue
        d = cache.get("d:" + uid) or {}
        day = (d.get("created_at") or "")[:10]
        if day:
            days[day].append(uid)
    known = sum(len(v) for v in days.values())
    if not known:
        return {"n_known": 0, "days": [], "max_day_n": 0, "base": None, "hit": False}

    # 基线：缓存里**所有**有注册日的号，同一天注册的比例是多少。
    all_days: dict[str, int] = defaultdict(int)
    for k, v in cache.items():
        if not str(k).startswith("d:") or not isinstance(v, dict):
            continue
        day = (v.get("created_at") or "")[:10]
        if day:
            all_days[day] += 1
    tot = sum(all_days.values()) or 1
    base = max(all_days.values()) / float(tot) if all_days else None

    groups = sorted(days.items(), key=lambda kv: -len(kv[1]))
    top = [{"day": k, "n": len(v), "uids": v[:6]} for k, v in groups if len(v) >= MIN_DAY_UIDS]
    max_n = len(groups[0][1]) if groups else 0
    return {
        "n_known": known,
        "days": top[:3],
        "max_day_n": max_n,
        "base": round(base, 3) if base is not None else None,
        "hit": bool(top),
    }


def same_words(rows) -> dict:
    """同一套话术：转发语里最大的骨架簇罩住几个号。"""
    items = []
    for r in rows or []:
        txt = (r.get("text") or "").strip()
        uid = str(r.get("uid") or "")
        if not uid or len(txt) < 8:
            continue
        if txt in ("转发微博", "Repost", "转发"):
            continue
        items.append({"uid": uid, "text": txt, "sk": GEN.skeleton(txt)})
    if len(items) < 2:
        return {"n": len(items), "n_uids": 0, "rep": "", "hit": False}

    groups: dict[str, list[dict]] = defaultdict(list)
    for it in items:
        groups[it["sk"]].append(it)
    best = max(groups.values(), key=lambda g: len({x["uid"] for x in g}))
    n_uids = len({x["uid"] for x in best})
    return {
        "n": len(items),
        "n_uids": n_uids,
        "n_posts": len(best),
        "rep": (best[0]["text"] or "")[:60],
        "hit": n_uids >= MIN_DAY_UIDS,
    }


def verdict(batch: dict, words: dict) -> str:
    b, w = bool(batch.get("hit")), bool(words.get("hit"))
    if b and w:
        return "两条都命中：同一批注册 + 同一套话术"
    if b:
        return "只有注册日聚集（可能是同一渠道引来的一批号）"
    if w:
        return "只有话术重合（可能是同一段通稿被不同人转）"
    return "这批号之间没有可见的组织痕迹"


def lines(batch: dict, words: dict) -> list[str]:
    """渲染行：`| 维度 | 分布 |` 的两行 + 一句结论。"""
    if not batch.get("n_known") and not words.get("n"):
        return []
    if batch.get("n_known"):
        d = batch["days"][0] if batch.get("days") else None
        reg = ("%s 有 %d 个号" % (d["day"], d["n"])) if d else "没有两个号同一天注册"
        base = batch.get("base")
        reg += "（基线：缓存里同一天注册最多的一档占 %.0f%%）" % (100 * base) if base else ""
    else:
        reg = "没核到注册日（0 个号有 created_at）"
    if words.get("n_uids"):
        wd = "%d 个号用同一段骨架（覆盖 %d / %d 条）" % (
            words["n_uids"], words["n_posts"], words["n"])
    else:
        wd = "转发语里没有可比的骨架（多是「转发微博」空壳）"
    return [
        "| 同一批注册 | %s |" % reg,
        "| 同一套话术 | %s |" % wd,
        "| 结论 | %s |" % verdict(batch, words),
    ]
