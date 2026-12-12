"""账号属性：性别 / 粉丝 / 认证 / 简介——以及「年龄、地区拿不到」的实证。

## 能拿到的

`m.weibo.cn/api/container/getIndex?type=uid&value=<uid>`（一次请求）返回 29 个字段，其中
对我们有用的是：`gender`（m / f）、`followers_count`（可能是 `"10.9万"` 这种串）、
`statuses_count`、`verified` / `verified_type` / `verified_reason`、`description`。

`user_timeline` 返回的 `user` 对象同样带 `gender`，但它少了 `statuses_count`——
判「按秒发帖」要靠总帖数，所以属性采集走 container 接口，时间线接口只用来算节奏。

## 年龄与属地（2026-11-25 更正：能拿到）

`https://weibo.com/ajax/profile/detail?uid=<uid>` 返回 `birthday` 与 `ip_location`
（还有 `created_at` 注册时间）。两个坑：
1. 这个接口**拒收跨站 Referer**——必须带 `Referer: https://weibo.com/`，
   带 `m.weibo.cn` 或不带都是 403（实测两个号同结论，与账号无关）；
2. 它不需要 PC 登录态：把 `accounts.json` 里移动端 cookie 以 `domain=.weibo.com`
   设进去就能用（`Session.request(..., referer=...)` 已经支持）。

所以现在的分工：`container/getIndex` 给性别/粉丝/认证/简介，`profile/detail` 给
生日/属地/注册日。两者都拿不到的只有「用户没填」的情况，卡片里按覆盖率如实标。
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from src import safe

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "data" / "vet" / "demog.json"   # 迁移前的文件，保留只读
from src.evidence import demog_store as _DS      # noqa: E402
API = "https://m.weibo.cn/api/container/getIndex?type=uid&value=%s"
# 生日/属地/注册日只在这个接口里；它**只认 weibo.com 的 Referer**
DETAIL_API = "https://weibo.com/ajax/profile/detail?uid=%s"
CAP = int(os.environ.get("DEMOG_CAP", "60"))

_KIND = {"m": "男", "f": "女", "": "未知"}

# 账号已注销/被封时 m.weibo.cn 的原话（`ok:0`）。命中这些词就是**终态**：
# 再问一百次也还是这句，不该进 1/3/7/30 天重试队列（2026-12-12 修队列永远非空时加的）。
_GONE_MSG = ("这里还没有内容", "不存在", "已被删除", "已注销", "没有找到")


def _int(v):
    try:
        from src.vetting import _int as _i
        return _i(v)
    except Exception:                              # noqa: BLE001
        try:
            return int(float(v))
        except Exception:                          # noqa: BLE001
            return None


def load_cache(keys: list[str] | None = None) -> dict:
    """读缓存（MongoDB `monitor.demog_cache`，2026-12-11 从 `data/vet/demog.json` 迁来）。

    键：`p:<uid>` 领域画像 / `d:<uid>` 属性明细。`keys=None` 读全部（出卡时用），
    补画像时传具体键即可只读那几个号 —— 原来那版必须整份 9.4 MB 读进内存。
    """
    return _DS.load(keys)


def save_cache(c: dict) -> None:
    """写缓存：只写与上次读到的快照不同的键（不是整份覆盖）。

    原来那份 JSON 有三个进程同时写（`cards_watch` 轮转、出卡时定向补料、`card_fill`
    手动补），整份写会让后写者抹掉别人刚补的号（2026-12-02 踩过、用「先读再并」打的补丁）。
    换成库之后：键是主键、写只写变了的键、并发 upsert 天然合并。
    """
    _DS.save(c)


# 缓存只增不减会一直膨胀：每个号约 300~400 字节，5 万个号就是 15~20 MB，
# 而 `load_cache()` 每次出卡都要把它整个读进内存（`cards_watch` 每 15 分钟一次）。
# 所以给一个「就地裁剪」：超过 `KEEP_DAYS` 又没被任何卡引用的老条目直接丢。
# 判据用的是条目自己的 `at`（写入/核验时间），不是文件 mtime —— R6 的同一道理。
KEEP_DAYS = float(os.environ.get("DEMOG_KEEP_DAYS", "120"))
MAX_ITEMS = int(os.environ.get("DEMOG_MAX_ITEMS", "60000"))


def prune(c: dict, keep_days: float = KEEP_DAYS, max_items: int = MAX_ITEMS) -> int:
    """裁掉过老的缓存条目，返回丢掉几条。

    优先级：①按 `at` 超过 keep_days 的先丢；②还超 max_items，就按 `at` 从旧到新丢到线内。
    领域画像条目（键前缀 `p:`）同样处理 —— 它也是随时间失效的东西（人会换兴趣）。
    """
    now = time.time()
    cut = now - keep_days * 86400
    drop = []
    for k, v in c.items():
        at = 0.0
        if isinstance(v, dict):
            at = float(v.get("at") or 0)
        if at and at < cut:
            drop.append(k)
    for k in drop:
        c.pop(k, None)
    if len(c) > max_items:
        keep = sorted(c.items(), key=lambda kv: float((kv[1] or {}).get("at") or 0)
                      if isinstance(kv[1], dict) else 0.0, reverse=True)[:max_items]
        c.clear()
        c.update(dict(keep))
        drop += ["<overflow>"]
    return len(drop)


def key_prof(uid: str) -> str:
    """资料卡（性别/粉丝/认证）在缓存里的键。

    **必须带前缀**：缓存里同时住着三种东西 ——
    `u:<uid>` 资料卡（本文）、`d:<uid>` 属性明细（生日/属地/注册日）、
    `p:<uid>` 领域画像（`src/domain_profile.py` 写）。
    2026-12-11 迁库时把资料卡也写成了 `p:`，与领域画像**撞键**：出卡统计拿到的是
    `{n, domains, top, share}`，于是卡上印「性别 男 0 / 女 0 / 未知 24、粉丝中位 None」，
    看着像「这批号都没填性别」，实际是读错了对象（R4：一个概念一处实现）。
    """
    return "u:" + str(uid)


def profile(get_json, uid: str, cache: dict | None = None) -> dict:
    """一个号的属性。带缓存（同一号一次会话只问一次）。"""
    uid = str(uid)
    if cache is not None:
        hit = cache.get(key_prof(uid)) or cache.get(uid)   # 裸 uid 是 2026-12-11 之前的写法
        if hit:
            return hit
    out = {"uid": uid, "ok": False, "gender": "", "fans": None, "posts": None,
           "verified": False, "desc": "", "name": "", "avatar": "",
           "default_avatar": None, "at": time.time()}
    try:
        r = get_json(API % uid) or {}
        u = ((r.get("data") or {}).get("userInfo")) or {}
        if u:
            out.update({
                "ok": True,
                "gender": (u.get("gender") or "").lower(),
                "fans": _int(u.get("followers_count")),
                "posts": _int(u.get("statuses_count")),
                "verified": bool(u.get("verified")),
                "desc": (u.get("description") or "")[:60],
                "name": u.get("screen_name") or "",
                # 无头像/默认头像是「批量注册号」最便宜的一个联合特征（不用额外请求，
                # userInfo 里就有）；判定交给调用方，这里只原样给出与一个保守标记。
                "avatar": (u.get("profile_image_url") or ""),
                "default_avatar": ("default" in (u.get("profile_image_url") or "").lower()
                                   or not (u.get("profile_image_url") or "")),
            })
        else:
            # 没 userInfo 有两种：账号没了（`ok:0 这里还没有内容`）与接口抽风（拿到了
            # 别的 JSON）。原来两种情况都不留证据，调用方只能写死一句「资料卡/detail
            # 没返回」—— 2026-12-12 查失败队列时，18 个「失败」号里有 17 个当场是正常的，
            # 就是被这句假原因误导的。这里把接口原话记下来，`gone` 交给调用方决定不再重试。
            _msg = str(r.get("msg") or "").strip()
            out["why"] = _msg or ("ok=%s 但没有 userInfo" % (r.get("ok"),))
            out["gone"] = any(k in _msg for k in _GONE_MSG)
    except Exception as e:                         # noqa: BLE001
        out["why"] = "%s: %s" % (type(e).__name__, e)
    # 只缓存「问到了」的结果：把失败也写进缓存，会让后面每次调用都拿同一条失败，
    # 看起来像「这批号没有主页」——2026-11-26 评论者画像连续几轮 n_prof=0 就是这个坑。
    # 例外是 `gone`（接口明确说这个号没了）：它是终态，不是抽风，缓存它才能让
    # `cardid.missing()` / 对账脚本从此不再把它算进「待补」。
    if cache is not None and (out.get("ok") or out.get("gone")):
        cache[key_prof(uid)] = out
    return out


def harvest(get_json, uids: list[str], cap: int = CAP, cache: dict | None = None,
            throttle: float = 1.2) -> list[dict]:
    """最多问 cap 个号，每个之间停 throttle 秒（配额车道统一限速，这里只防打太快）。"""
    out, seen = [], set()
    for uid in uids:
        uid = str(uid)
        if not uid or uid in seen:
            continue
        seen.add(uid)
        if len(out) >= cap:
            break
        out.append(profile(get_json, uid, cache))
        if len(out) < cap:
            time.sleep(throttle)
    return out


def summarize(profiles: list[dict], details: list[dict] | None = None) -> dict:
    """性别分布 + 粉丝档 +（有 detail 时）年龄档与属地。分母只用「问到了」的号。"""
    ok = [p for p in profiles if p.get("ok")]
    g = {"m": 0, "f": 0, "": 0}
    for p in ok:
        g[p.get("gender") if p.get("gender") in g else ""] += 1
    fans = sorted([p["fans"] for p in ok if p.get("fans") is not None])
    out = {
        "n": len(ok),
        "n_tried": len(profiles),
        "gender": g,
        "female_share": round(g["f"] / len(ok), 3) if ok else None,
        "fans_median": fans[len(fans) // 2] if fans else None,
        "verified": sum(1 for p in ok if p.get("verified")),
    }
    ds = [d for d in (details or []) if d.get("ok")]
    if ds:
        age, ip, bd_n = {}, {}, 0
        for d in ds:
            k = _age_bucket(d.get("age"))
            age[k] = age.get(k, 0) + 1
            if d.get("birthday"):
                bd_n += 1
            loc = (d.get("ip") or "").strip()
            if loc:
                ip[loc] = ip.get(loc, 0) + 1
        out.update({
            "n_detail": len(ds),
            "age": dict(sorted(age.items(), key=lambda kv: -kv[1])),
            "birthday_share": round(bd_n / len(ds), 3),
            "ip": dict(sorted(ip.items(), key=lambda kv: -kv[1])[:8]),
        })
    return out


def lines(s: dict, label: str = "评论者") -> list[str]:
    """渲染成卡片里的一行 + 一句局限。"""
    if not s or not s.get("n"):
        return []
    g = s["gender"]
    share = "%.0f%%" % (100 * s["female_share"]) if s.get("female_share") is not None else "-"
    out = ["- %s画像（问到 %d 个号，尝试 %d）：性别 男 %d / 女 %d / 未知 %d（女 %s）· "
           "粉丝中位 %s · 认证 %d 个" % (
               label, s["n"], s["n_tried"], g["m"], g["f"], g[""],
               share, s.get("fans_median"), s.get("verified", 0))]
    if s.get("n_detail"):
        age = s.get("age") or {}
        tot = sum(age.values()) or 1
        top = " / ".join("%s %d（%.0f%%）" % (k, v, 100 * v / tot)
                         for k, v in list(age.items())[:4])
        out.append("- 年龄（有生日的 %d/%d = %.0f%%）：%s" % (
            round(s.get("birthday_share", 0) * s["n_detail"]), s["n_detail"],
            100 * s.get("birthday_share", 0), top or "-"))
        ip = s.get("ip") or {}
        if ip:
            tot2 = sum(ip.values()) or 1
            out.append("- 属地（当前自报 IP，前 %d）：%s" % (
                len(ip), " / ".join("%s %.0f%%" % (k, 100 * v / tot2) for k, v in ip.items())))
    out.append("- 口径：性别/粉丝来自 `container/getIndex`；生日与属地来自 "
               "`weibo.com/ajax/profile/detail`（必须带 `Referer: https://weibo.com/`）。"
               "**属地是当前自报 IP，不是注册地**；年龄只对填了生日的号可算，"
               "没填的按「未知」单列，不并进任何一档。")
    return out

WEIBO_REFERER = "https://weibo.com/"


def detail(get_json, uid: str, cache: dict | None = None) -> dict:
    """生日 / 属地 / 注册日。`get_json` 必须能带 `Referer: https://weibo.com/`。"""
    uid = str(uid)
    key = "d:" + uid
    if cache is not None and key in cache:
        return cache[key]
    out = {"uid": uid, "ok": False, "birthday": "", "ip": "", "reg_day": "",
           "age": None, "created_at": "", "age_days": None, "at": time.time()}
    try:
        from src.vetting import profile_detail
        d = profile_detail(get_json, uid) or {}
        if d:
            bd = (d.get("birthday") or "").strip()
            # 生日只用来算年龄：`"1990-05-20"` 取年份，`"5-20"`（微博允许只填月日）算不出年龄，
            # 空/「2020年」这类脏值也直接当没有。
            # 2026-12-12 复盘：原来 `int(bd.split("-")[0])` 对空串与「2020年」抛
            # `ValueError: invalid literal for int()`，`.safe_skips.jsonl` 里 2,855 条。
            age = None
            _m = re.match(r"\s*(\d{4})\s*[-/.年]", bd)
            if _m:
                _y = int(_m.group(1))
                if 1900 <= _y <= _now_year():
                    age = _now_year() - _y
            cr = (d.get("created_at") or "")[:19]
            days = None
            if cr:
                try:
                    days = int((time.time() - time.mktime(
                        time.strptime(cr, "%Y-%m-%d %H:%M:%S"))) / 86400)
                except ValueError:
                    days = None
            out.update({"ok": True, "birthday": bd, "ip": (d.get("ip") or "").strip(),
                        "reg_day": (d.get("reg_day") or ""), "age": age,
                        "created_at": cr, "age_days": days})
        else:
            # 空 dict = 接口没给（不是「这个号没有生日」）。留一句原话，别让调用方
            # 只能编一个「detail 没返回」的假原因。
            out["why"] = "detail 返回空"
    except Exception as e:                         # noqa: BLE001
        out["why"] = "%s: %s" % (type(e).__name__, e)
    if cache is not None:
        cache[key] = out
    return out


def _now_year() -> int:
    import datetime as _dt
    return _dt.datetime.now(_dt.timezone(_dt.timedelta(hours=8))).year


AGE_BUCKETS = ((0, 18, "≤18"), (19, 24, "19-24"), (25, 29, "25-29"),
               (30, 34, "30-34"), (35, 39, "35-39"), (40, 200, "40+"))


def _age_bucket(age) -> str:
    if not isinstance(age, int):
        return "未知"
    for lo, hi, name in AGE_BUCKETS:
        if lo <= age <= hi:
            return name
    return "未知"

def harvest_details(get_json, uids: list[str], cap: int = CAP,
                    cache: dict | None = None, throttle: float = 1.2) -> list[dict]:
    """生日/属地/注册日。get_json 必须是能带 weibo.com Referer 的那个。"""
    out, seen = [], set()
    for uid in uids:
        uid = str(uid)
        if not uid or uid in seen:
            continue
        seen.add(uid)
        if len(out) >= cap:
            break
        out.append(detail(get_json, uid, cache))
        if len(out) < cap:
            time.sleep(throttle)
    return out
