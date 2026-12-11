"""批次注册：同一批号是不是同一天建的。

为什么单独一条判据，而且要先核「注册日」而不是「粉丝数」：

2026-11-24 那三个「连号同稿」的号（6573835617 / …5873 / …7753）实际是
10.9 万 / 18.9 万 / 15.1 万粉、5.5~6.3 万帖的老号 —— 说它们是「新号」「低粉号」
全都不成立。但它们**注册在同一分钟级的时间窗内**（2018-06-14 14:20、14:21、14:27），
属地都是河南，个人主页的公司栏都填着机构名。这才是矩阵的痕迹：
内容可以换、粉丝可以刷、昵称可以改，**注册时间改不了**。

所以这条判据只问一件事：同一小时里说话的号，有多少是「同一天建的」。
"""
from __future__ import annotations

import time

from src import vetting as V

MIN_UIDS = 3          # 同一天注册 ≥3 个号才算一组（2 个可能是巧合）


def _row(cache: dict, uid: str) -> dict:
    """取这个号的那条缓存。

    键是 `d:<uid>`（属性明细，`demog.detail()` 的写法）。2026-12-11 之前这里用**裸 uid**，
    与资料卡（现在是 `u:<uid>`）同处一个 dict —— 两套写入互相覆盖，`reg_day` 与
    `gender` 会随机丢一个。读的时候保留裸 uid 兜底，只为了不丢历史数据。
    """
    uid = str(uid)
    return cache.get("d:" + uid) or cache.get(uid) or {}


def groups(accounts: list[dict], cache: dict, min_uids: int = MIN_UIDS) -> list[dict]:
    """把带注册日的号按 `reg_day` 分组。`accounts` 是 [{uid,name,fans}]。"""
    by_day: dict[str, list[dict]] = {}
    seen: set[str] = set()
    for a in accounts:
        uid = str(a.get("uid") or "")
        if not uid or uid in seen:
            # 同一个号可能有多条帖：不去重就会把「1 个号」写成「3 个号」，
            # 而 min_uids 门槛也会被它骗过（2026-11-25 卡片上出现过「Y水生Y ×3」）
            continue
        seen.add(uid)
        c = _row(cache, uid)
        day = c.get("reg_day")
        if not day:
            continue
        by_day.setdefault(day, []).append({
            "uid": uid, "name": a.get("name") or c.get("name") or "",
            "fans": a.get("fans"), "ip": c.get("ip") or "", "age_months": c.get("age_months"),
        })
    out = [{"day": d, "uids": rows} for d, rows in by_day.items() if len(rows) >= min_uids]
    out.sort(key=lambda g: -len(g["uids"]))
    return out


def missing(accounts: list[dict], cache: dict) -> list[str]:
    """哪些号还没有注册日（要给它们花预算）。"""
    out = []
    for a in accounts:
        uid = str(a.get("uid") or "")
        if uid and not _row(cache, uid).get("reg_day") and uid not in out:
            out.append(uid)
    return out


def harvest(uids: list[str], get_json, cache: dict, budget: int = 40,
            throttle: float = 1.2, max_fail: int = 3) -> list[dict]:
    """把还没核过的号补上注册日，最多花 `budget` 个请求。

    **连续失败 `max_fail` 次就收手**：2026-11-25 凌晨核完 877 个号之后，
    `weibo.com/ajax/profile/detail` 开始整片回 403，而 `Session` 自带三次退避重试
    （每次 20~30 秒），一个号能耗掉 80 秒。没有这个闸门，一张卡能卡十分钟。
    """
    got = []
    fail = 0
    for uid in uids[:max(0, budget)]:
        try:
            d = V.profile_detail(get_json, uid)
        except Exception:                                    # noqa: BLE001
            d = {}
        # `profile_detail()` 返回的是**归一化后的字典**（created_at/reg_day/ip/company…），
        # 里面没有 `ok` 字段 —— 早先照抄 vet() 的 `d.get("ok")` 判断，导致每个号都被算成失败、
        # 连续 3 次就收手，卡片永远显示「核了 0/x」（2026-11-25 踩到）。
        if not d.get("reg_day"):
            fail += 1
            if fail >= max_fail:
                break
            continue
        fail = 0
        cache["d:" + uid] = dict(_row(cache, uid), **d)
        got.append(d)
        time.sleep(throttle)
    return got


def lines(gs: list[dict], checked: int, total: int) -> list[str]:
    """渲染成交给读者看的一段。没有同批也要说清「看过了、没有」。"""
    if not total:
        return []
    w = ["## 2.9 批次注册（这些号是不是同一批建的）", ""]
    if not gs:
        w += ["> 看了 %d 个号（其中 %d 个拿到了注册日），**没有同一天注册的成批账号**。" % (total, checked), ""]
        return w
    for g in gs:
        ips = sorted({u["ip"] for u in g["uids"] if u.get("ip")})
        w.append("**同注册日 %s · %d 个号%s**" % (
            g["day"], len(g["uids"]), (" · 属地 " + "、".join(ips)) if ips else ""))
        w.append("")
        w.append("| 账号 | uid | 粉丝 | 注册日 | 属地 |")
        w.append("|---|---|---|---|---|")
        for u in g["uids"][:12]:
            w.append("| %s | %s | %s | %s | %s |" % (
                u["name"] or "-", u["uid"], u.get("fans"),
                g["day"], u.get("ip") or "-"))
        w.append("")
    w += ["> 口径：注册日取自 `weibo.com/ajax/profile/detail` 的 `created_at`；"
          "粉丝数是主页值。**同一天注册也可能是同一次活动真实拉来的新人** —— "
          "所以这一节只说明「这批号的来源相同」，是不是投放要看它们说了什么（§3 同稿、§2 首发时序）。", ""]
    return w
