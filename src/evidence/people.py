"""批次号的账号画像：逐个核验，不抽样。

为什么单独一个模块：案卷原来只读 `data/vet/demog.json` 缓存，命中率看运气
（实测 7/27、8/12），读者看到的性别/属地分布其实是「缓存里恰好有的那几个号」，
不是这批号的分布。核验成本 = 每号 1 个请求 + 1.2 秒节流，十几二十个号完全可以全核。

口径（与 docs/evidence.md 一致）：
- 性别来自 `container/getIndex` 的 `userInfo.gender`（m/f），取不到记 unknown，不进分母；
- 生日/属地/注册日来自 `weibo.com/ajax/profile/detail`，**属地是当前自报 IP，不是注册地**；
- 年龄只对填了生日的号可算（`_age_bucket` 六档），没填的单列「未知」，不并进任何档。
"""

from __future__ import annotations

import time

from src import domain_profile as DP
from src.evidence import demog as DG


def _bucket(d: dict, key: str, val: str) -> None:
    d[key][val] = (d.get(key, {}).get(val) or 0) + 1


def baseline(cache: dict | None = None) -> dict:
    """基线：缓存里所有核过的号里「生日未填 / 无属地 / 无头像」的比例。

    为什么必须给基线：单看「这批 11 个号生日全没填」没有意义 —— 微博本来就有一批人不填。
    实测基线（1506 个号）：生日未填 **34%**、无属地 4%。所以「11/11 未填」才叫异常
    （二项 p≈3.6e-5），而「8/18 未填」等于基线，什么都不能说明。
    """
    cache = cache if cache is not None else DG.load_cache()
    n = bd = ip = 0
    for k, v in (cache or {}).items():
        if not str(k).startswith("d:") or not isinstance(v, dict) or not v.get("ok"):
            continue
        n += 1
        if (v.get("birthday") or "").strip():
            bd += 1
        if (v.get("ip") or "").strip():
            ip += 1
    if not n:
        return {}
    return {"n": n, "bd_filled": bd, "bd_missing_share": round(1 - bd / n, 3),
            "ip_missing_share": round(1 - ip / n, 3)}


def verify(get_json, uids, cache=None, cap: int = 60, throttle: float = 1.2,
           domains: bool = True) -> dict:
    """把一批 uid 逐个核完，返回可直接渲染的聚合 + 逐号明细。

    `get_json` 必须是能带 `Referer: https://weibo.com/` 的那个（见 `src/vetting.py`）。
    `domains=True` 时额外查每号最近 10 条博文，算「平时在聊什么」（多花 1 请求/号）。
    """
    uids = [str(u) for u in dict.fromkeys([u for u in (uids or []) if u])]
    out = {"n": 0, "n_total": len(uids), "gender": {}, "age": {}, "ip": {},
           "reg_day": {}, "no_avatar": 0, "unknown": 0, "rows": [], "capped": False,
           "bd_missing": 0}
    if not uids:
        return out
    cache = cache if cache is not None else DG.load_cache()
    for uid in uids:
        if out["n"] >= cap:
            out["capped"] = True
            break
        pr = DG.profile(get_json, uid, cache) or {}
        dt = DG.detail(get_json, uid, cache) or {}
        out["n"] += 1
        ok = bool(pr.get("ok") or dt.get("ok"))
        if not ok:
            out["unknown"] += 1
        g = str(pr.get("gender") or "")
        _bucket(out, "gender", g if g in ("m", "f") else "unknown")
        _bucket(out, "age", DG._age_bucket(dt.get("age")))
        _bucket(out, "ip", str(dt.get("ip") or "未知")[:12])
        _bucket(out, "reg_day", str(dt.get("reg_day") or "未知"))
        if pr.get("default_avatar") or not pr.get("avatar"):
            out["no_avatar"] += 1
        if not (dt.get("birthday") or "").strip():
            out["bd_missing"] += 1
        out["rows"].append({
            "uid": uid, "name": pr.get("name") or "", "gender": g or "?",
            "age": dt.get("age"), "age_bucket": DG._age_bucket(dt.get("age")),
            "ip": dt.get("ip") or "", "reg_day": dt.get("reg_day") or "",
            "fans": pr.get("fans"), "ok": ok,
        })
        time.sleep(throttle)
    out["baseline"] = baseline(cache)
    DG.save_cache(cache)
    if domains:
        try:
            out["domains"] = DP.verify(get_json, [r["uid"] for r in out["rows"]],
                                       cache=cache, throttle=throttle)
        except Exception as e:                            # noqa: BLE001
            out["domains"] = {"n": 0, "n_total": 0, "note": str(e)[:80]}
    return out


def lines(p: dict, label: str = "这批号") -> list[str]:
    """渲染用的几行（卡片自己决定表格长什么样，这里只给读数）。"""
    if not p or not p.get("n"):
        return ["没核到（0 / %d 个号）" % (p.get("n_total") or 0)]
    n = p["n"]
    g = p.get("gender") or {}
    f = g.get("f") or 0
    m = g.get("m") or 0
    out = ["已核验 **%d / %d** 个号（逐个核，不是抽样）。" % (n, p.get("n_total") or n),
           "",
           "| 维度 | 分布 |",
           "|---|---|",
           "| 性别 | 女 %d（%.0f%%） · 男 %d（%.0f%%） · 未填 %d |"
           % (f, 100.0 * f / n, m, 100.0 * m / n, g.get("unknown") or 0)]
    ag = p.get("age") or {}
    if ag:
        out.append("| 年龄 | %s |" % " · ".join(
            "%s %d" % (k, v) for k, v in sorted(ag.items(), key=lambda kv: -kv[1])))
    ip = p.get("ip") or {}
    if ip:
        out.append("| 属地（当前自报 IP） | %s |" % " · ".join(
            "%s %d" % (k, v) for k, v in list(sorted(ip.items(), key=lambda kv: -kv[1]))[:8]))
    rd = p.get("reg_day") or {}
    if rd:
        out.append("| 注册日（有值的） | %s |" % " · ".join(
            "%s %d" % (k, v) for k, v in list(sorted(rd.items(), key=lambda kv: -kv[1]))[:6]))
    out.append("| 无头像/默认头像 | %d 个 |" % (p.get("no_avatar") or 0))
    _bd = p.get("bd_missing") or 0
    _bl = p.get("baseline") or {}
    if _bl:
        out.append("| 生日未填 | %d / %d（%.0f%%） · 基线 %.0f%% |"
                   % (_bd, n, 100.0 * _bd / n, 100 * (_bl.get("bd_missing_share") or 0)))
    else:
        out.append("| 生日未填 | %d / %d |" % (_bd, n))
    _dm = p.get("domains") or {}
    if _dm.get("n"):
        out.extend(DP.lines(_dm, label))
    if p.get("capped"):
        out.append("")
        out.append("> 只核了前 %d 个（`--prof` 限制），其余没核。" % n)
    return out
