"""候选账号的主页核验：把「像水军」的号判成 搬运矩阵 / 疑似水军 / 官方媒体 / 正常。

## 为什么必须在判据之外再做一层

我们自己的语料只有几天、5467 个账号里 **88.7% 只出现过 1 次**，桶内「一次性号占比」
中位数 78%、p90 = 100%。也就是说：

- 「这个号是新号还是老号」——库里回答不了；
- 「它是不是一直在发同样的东西」——库里回答不了；
- 所以「同一批号在不同议题里轮换」这种形态，用我们自己的数据**结构上不可观测**。

能问的只有接口。一次 `user_timeline` 请求带回来：粉丝数、微博总数、
最近 10 帖的时间戳（→ 发帖节奏）、是否转发、简介。用它判号的性质。

## 实测（2026-11-23）

三个「连号 + 同稿」的号，在 posts 里 followers 记的是 0/缺失：

    6573835617  真实粉 10.9 万 · 微博 63444 · 间隔中位 11 秒
    6573835873  真实粉 18.9 万 · 微博 55376 · 间隔中位 11 秒
    6573837753  真实粉 15.1 万 · 微博 58299 · 间隔中位 11 秒
    三者间隔序列完全相同 [10, 12, 160, 11, 11, 11] —— 同一套调度脚本。

对照组（真人）：1415 / 1826 / 2627 / 6475 / 10873 秒。
两组相差两个数量级，所以阈值不敏感，取保守值即可。

## 档位

    media_bot  自动化搬运/聚合号：间隔中位 ≤60 秒，或 帖数≥2 万且 ≤300 秒，
               或 帖数≥10 万且 ≤1200 秒
    media      官方媒体/机构：verified_type 非 -1/0，或名字像媒体 —— 它们也用
               自动发布（德州新闻网 91664 帖、11 秒一帖），判成搬运矩阵会淹掉真信号
    suspect    疑似人工养号：粉丝 ≤100、帖数 ≤200、间隔 ≥300 秒
    normal     其余
"""
from __future__ import annotations
from src.endpoints import E

import json
import re
import statistics
import time
from pathlib import Path

from src.mongo_store import parse_when
from src import safe

BOT_GAP_S = 60.0
BOT_POSTS = 20000
BOT_GAP_LOOSE = 300.0
MEGA_POSTS = 100000
MEGA_GAP = 1200.0
SUSPECT_FANS = 100
SUSPECT_POSTS = 200

CACHE_PATH = Path("data/vet/users.json")
# 已知搬运号清单（从核验缓存导出）。判据侧只读这个文件，不连库 ——
# det_spam 是纯函数模块，一旦让它查库就没法单测了。
BOTS_PATH = Path("data/vet/bots.json")
ROSTER_VERSION = 1
THROTTLE_S = 1.2

MEDIA_NAME = re.compile(
    r"(新闻网|日报|晚报|晨报|电视台|广播|融媒|融媒体|发布厅|人民政府|共青团|妇联|公安|"
    r"研究院|大学|官方微博|资讯|快报)$")
VERIFIED_TYPES = (-1, 0)


_UNITS = {"万": 10_000, "w": 10_000, "W": 10_000, "亿": 100_000_000}


def _int(v):
    """接口把计数给成 `'63444'` 或 `'27.2万'`，统一转 int；转不了返回 None。

    中文单位必须先剥掉再转 —— 只写 `int(str(v))` 的话，「27.2万粉的搬运号」会变成
    None，然后被 classify 判成 normal，最后又被低粉判据当成新号。这是漏判的来源之一。
    """
    if v is None:
        return None
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return int(v)
    s = str(v).strip().replace(",", "")
    if not s:
        return None
    mult = 1
    if s[-1] in _UNITS:
        mult = _UNITS[s[-1]]
        s = s[:-1]
    try:
        return int(float(s) * mult)
    except ValueError:
        return None


def _fans(rows: list[dict]) -> int | None:
    """粉丝数：接口只在部分卡片带 followers_count，要把 10 条都扫一遍。

    实测同一账号两次请求，一次给 10.9 万、一次给 None —— 只读第一条会把
    「10 万粉的搬运号」当成「粉丝未知」，进而被低粉判据吃成新号。
    """
    for r in rows:
        u = r.get("user") or {}
        v = _int(u.get("followers_count"))
        if v is not None:
            return v
    return None


def is_media(user: dict, name: str = "") -> bool:
    vt = _int(user.get("verified_type"))
    if vt is not None and vt not in VERIFIED_TYPES:
        return True
    return bool(MEDIA_NAME.search(name or user.get("screen_name") or ""))


def classify(fans, posts, gap_median_s, media: bool = False) -> str:
    """纯函数：给定号的三项属性 → 档位。测试直接钉这里。"""
    bot = False
    if gap_median_s is not None and gap_median_s <= BOT_GAP_S:
        bot = True
    elif posts and posts >= BOT_POSTS and gap_median_s is not None and gap_median_s <= BOT_GAP_LOOSE:
        bot = True
    elif posts and posts >= MEGA_POSTS and gap_median_s is not None and gap_median_s <= MEGA_GAP:
        bot = True
    if bot:
        return "media" if media else "media_bot"
    if (fans is not None and fans <= SUSPECT_FANS) and (posts is not None and posts <= SUSPECT_POSTS) \
            and (gap_median_s is None or gap_median_s >= 300):
        return "suspect"
    return "normal"


REG_DETAIL = (E.base.w + '/ajax/profile/detail?uid=%s')


# weibo.com 的 ajax **拒收跨站 Referer**：带 `Referer: https://m.weibo.cn/` 或干脆不带，
# 一律回 `403 {"error":"Forbidden"}`；带 `Referer: https://weibo.com/` 才回 200。
# 2026-11-25 12:0x 用两个号分别试过，**与账号无关**——换采集号没用，改 header 才有用。
REG_HEADERS = {"Referer": (E.base.w + '/'), "X-Requested-With": "XMLHttpRequest",
               "Accept": "application/json, text/plain, */*"}


def profile_detail(get_json, uid: str) -> dict:
    """读 `weibo.com/ajax/profile/detail` 的几项档案（加入时间/生日/属地/公司）。

    2026-11-25 实测：**不需要 PC 扫码**。把 accounts.json 里那套移动端 cookie
    按 domain=.weibo.com 设进去，这个接口就回 ok=1 的 JSON；`profile/info`
    没有这三项，`profile/detail` 才有。

    唯一的前提是 Referer 必须是 `https://weibo.com/`（见 REG_HEADERS 上方注释）。
    """
    try:
        # 注意 kwargs 名：`Session.request()` 收的是 `extra_headers`，不是 `headers`
        # （传 headers 会 TypeError）。**这里的 TypeError 是兼容性试探，不是异常**：
        # 调用方常传 `_gj(url)` 这种只吃一个位置的闭包，第一次必然 TypeError。
        # 2026-12-12 复盘：原来每次试探都 `safe.skip`，攒了 3,218 条
        # `_gj() got an unexpected keyword argument 'extra_headers'`，把真失败淹掉。
        d = {}
        errs = []
        for kw in ({"extra_headers": REG_HEADERS}, {"headers": REG_HEADERS}, {}):
            try:
                d = get_json(REG_DETAIL % uid, **kw) or {}
                break
            except TypeError as e:
                errs.append(e)
                continue
            except Exception:                   # noqa: BLE001
                return {}
        if not d and errs:
            safe.skip(__file__, errs[-1], note="profile_detail")
    except Exception:                                  # noqa: BLE001
        return {}
    # 这个接口的回包有两种形状：`{"ok":1,"data":{…}}` 与 `{"data":{…}}`（没有 ok 字段）。
    # 只认 ok 会把第二种当成失败 —— 直接看 data 是不是字典更稳。
    if not (d.get("ok") or isinstance(d.get("data"), dict)):
        return {}
    u = d.get("data") or {}
    edu = u.get("education") if isinstance(u.get("education"), dict) else {}
    cr = str(u.get("created_at") or "")[:19]
    age_m = None
    if cr:
        try:
            age_m = round((time.time() - time.mktime(
                time.strptime(cr, "%Y-%m-%d %H:%M:%S"))) / 86400 / 30.44, 1)
        except ValueError:
            age_m = None
    return {"created_at": cr, "reg_day": cr[:10], "age_months": age_m,
            "birthday": (u.get("birthday") or "")[:20],
            "ip": (u.get("ip_location") or "").replace("IP属地：", "").strip() or None,
            "company": (u.get("company") or None),
            "school": (edu.get("school") or None)}


def vet(fetch, uid: str, detail=None) -> dict:
    """`fetch(uid) -> list[mblog]`（注入，便于测试和复用 monitor 的 client）。

    `detail` 可传 `profile_detail(...)` 的结果；带上它才有加入时间/属地/公司，
    这几个是「同一天批量注册」这类批次证据的唯一来源。
    """
    rows = fetch(uid) or []
    if not rows:
        return {"uid": uid, "ok": False, "why": "主页为空（注销/清空/受限）"}
    u = next((r.get("user") or {} for r in rows if (r.get("user") or {}).get("screen_name")), {}) \
        or (rows[0].get("user") or {})
    ts = [parse_when(r.get("created_at") or "") for r in rows]
    ts = [t.timestamp() for t in ts if t]
    gaps = [round(ts[i] - ts[i + 1]) for i in range(len(ts) - 1)] if len(ts) > 1 else []
    med = statistics.median(gaps) if gaps else None
    fans = _fans(rows)
    posts = _int(u.get("statuses_count"))
    name = u.get("screen_name") or ""
    kind = classify(fans, posts, med, is_media(u, name))
    det = detail or {}
    out = {"uid": uid, "ok": True, "kind": kind, "fans": fans, "posts": posts,
           "gap_median_s": med, "gaps": gaps[:5], "name": name,
           "repost": sum(1 for r in rows if r.get("retweeted_status")),
           "desc": (u.get("description") or "")[:40],
           "at": time.time()}
    for k in ("created_at", "reg_day", "age_months", "birthday", "ip", "company", "school"):
        if det.get(k):
            out[k] = det[k]
    return out


def load_cache(path: Path | str = CACHE_PATH) -> dict[str, dict]:
    p = Path(path)
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def save_cache(cache: dict[str, dict], path: Path | str = CACHE_PATH) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")


def vet_uuids(uids, fetch, max_n: int = 3, cache: dict | None = None,
              throttle: float = THROTTLE_S, save: bool = False) -> dict[str, dict]:
    """核验一批号：命中缓存的直接返回，剩下的按 max_n 上限现查。

    上限是给 monitor 用的 —— 一轮多打 30 个请求会和采集抢限速额度，
    而命中桶本来就稀少（653 个桶里 1~5 个）。
    """
    cache = cache if cache is not None else load_cache()
    out: dict[str, dict] = {}
    fresh = 0
    for uid in uids:
        uid = str(uid)
        if not uid.isdigit():
            continue
        if uid in cache:
            out[uid] = cache[uid]
            continue
        if fresh >= max_n:
            continue
        try:
            r = vet(fetch, uid)
        except Exception as e:  # noqa: BLE001
            r = {"uid": uid, "ok": False, "why": f"{type(e).__name__}: {e}"}
        cache[uid] = r
        out[uid] = r
        fresh += 1
        if throttle:
            time.sleep(throttle)
    if fresh and save:
        save_cache(cache)
    return out


def summarize(vets: dict[str, dict]) -> dict:
    """给 `detail.batch` 用的小结：几个号、分别是什么、名字。"""
    kinds: dict[str, int] = {}
    bots, medias, normals = [], [], []
    for uid, r in vets.items():
        k = r.get("kind") if r.get("ok") else "unknown"
        kinds[k] = kinds.get(k, 0) + 1
        if k == "media_bot":
            bots.append({"uid": uid, "name": r.get("name"), "fans": r.get("fans"),
                         "posts": r.get("posts"), "gap_s": r.get("gap_median_s")})
        elif k == "media":
            medias.append({"uid": uid, "name": r.get("name")})
        elif k == "normal":
            normals.append(uid)
    return {"n": len(vets), "kinds": kinds, "bots": bots[:5],
            "n_bots": len(bots), "n_media": len(medias), "normal": normals[:5],
            "hit": bool(bots)}


def apply_vet(detail: dict, vets: dict[str, dict]) -> dict:
    """把核验结论写进 `detail["batch"]`，返回被改的那块（就地修改）。

    语义：**同稿只是线索，核验出来是自动化搬运号才算证据**。
    所以这里不新增判据，只把已有的 batch 结论「确证」或「降级」：
    - 有 media_bot → vet_hit=True，供 det_spam 升级成「自动化搬运矩阵」；
    - 全是 normal → vet_hit=False（同文转载/引用，不是投放）。
    """
    s = summarize(vets)
    b = detail.setdefault("batch", {})
    b["vet"] = s
    b["vet_hit"] = bool(s["hit"])
    return b


# ---------------------------------------------------------------- 搬运号清单
def export_bots(cache: dict[str, dict] | None = None,
                path: Path | str = BOTS_PATH) -> dict[str, dict]:
    """把核验缓存里 `media_bot` 的号导出成清单，给判据侧当先验知识用。

    为什么单独落一个文件而不是让 det_spam 查库：水军判据是纯函数（对给定窗口
    计算），查库会让它变成「有副作用的函数」，没法在测试里复现。清单是**只读先验**，
    文件足够，还能一眼看出这份知识是什么时候的。
    """
    cache = cache if cache is not None else load_cache(CACHE_PATH)
    bots = {uid: {"name": v.get("name"), "fans": v.get("fans"),
                  "posts": v.get("posts"), "gap_s": v.get("gap_median_s")}
            for uid, v in cache.items() if v.get("ok") and v.get("kind") == "media_bot"}
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"version": ROSTER_VERSION, "at": time.time(),
                             "n": len(bots), "bots": bots},
                            ensure_ascii=False, indent=1), encoding="utf-8")
    return bots


_BOTS: dict = {"mtime": 0.0, "bots": {}}


def known_bots(path: Path | str = BOTS_PATH) -> dict[str, dict]:
    """读搬运号清单（按 mtime 缓存，改了就重读）。文件不在就返回空。"""
    p = Path(path)
    try:
        m = p.stat().st_mtime
    except OSError:
        return {}
    if m != _BOTS["mtime"]:
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            _BOTS["bots"] = data.get("bots") or {}
            _BOTS["mtime"] = m
        except (ValueError, OSError):
            return {}
    return _BOTS["bots"]
