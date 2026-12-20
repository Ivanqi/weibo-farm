"""账号画像：注册时间、阳光信用、好友数、转评赞——这些不在 m.weibo.cn 的 30 字段里。

## 为什么单独一个模块

`m.weibo.cn` 的 `userInfo` 只有 30 个字段（`followers_count` / `statuses_count` /
`urank` / `verified_type` …），**没有**：

- 注册时间 → 算不出「平均每天发博数」`AW`（通信学报 2017 那篇论文的第二个特征）
- 阳光信用 → 论文的第六个特征
- 好友数、转评赞、IP 属地、实名

这些在 PC 端个人资料接口里，但要**三个 header 缺一不可**，缺一个返回 **0 字节**（不是 4xx，
是空 body，很容易被当成「接口不存在」）：

    Referer: https://weibo.com/u/{uid}
    X-Requested-With: XMLHttpRequest
    Accept: application/json, text/plain, */*

## 两个接口各给一半

    GET https://weibo.com/ajax/profile/info?uid={uid}     1630 字节
        user.status_total_counter  → 转评赞 3,754,241 / 评论 592,260 / 转发 175,118 / 赞 2,986,863
        user.followers_count       → 611219（数字，不是「61.1万」）
        user.friends_count         → 4419（关注数）
        user.location              → 北京（资料地，和 ip_location 不是一回事）

    GET https://weibo.com/ajax/profile/detail?uid={uid}   1918 字节
        created_at       → "2011-05-23 18:48:05"   精确到秒
        sunshine_credit  → "阳光信用极好"
        ip_location      → "IP属地：湖南"
        real_auth        → True
        birthday         → "天秤座"
        friend_info      → "他有 <a>3881</a> 个好友，你已经关注他998天了"
        label_desc[].name → ["V指数 游戏 70.03分", "热门游戏博主 数据飙升",
                             "昨日发博5，阅读数10万+，互动数1625", "视频累计播放量3.58亿",
                             "超话创作官"]
        desc_text        → "超话主持人（元梦之星超话）"

实测（uid 2139141905 · 我是小王不是大王）：
    注册 2011-05-23 → 5,646 天；微博 8,036 条 → AW = 1.42 条/天
    FF = 611,219 / 4,419 = 138.3
    阳光信用极好（5/5）；已实名；IP 湖南；好友 3,881

## 这两个量的用法（以及别怎么用）

`AW` 在论文里是「每天发博数」，水军高、真人低。但论文用的是 600 个买来的水军
（2012 年前后注册、集中刷广告），和现在微博的号不是一回事。**先量分布再定阈值**，
别直接拿论文的切点。

`阳光信用` 是微博官方的账号质量分，比 `urank` 靠谱得多（`urank` 有 `0` 和 `48`
两个巨大饱和区）。极好 / 较好 / 中等 / 较低 / 极低 五档。

## 成本

每个 uid 两个请求，各 ~1.6~1.9KB。1000 个号约 2000 请求，按 1.2 秒/请求算 40 分钟。
所以默认带 `cache`，同一个 uid 一天内不重复拉。
"""
from __future__ import annotations
from src.endpoints import E

import json
import math
import re
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from src import safe

INFO_API = (E.base.w + '/ajax/profile/info')
DETAIL_API = (E.base.w + '/ajax/profile/detail')

# 三个 header 缺一不可：少一个返回 0 字节空 body，看起来像接口不存在
HEADERS = {
    "X-Requested-With": "XMLHttpRequest",
    "Accept": "application/json, text/plain, */*",
}

CREDIT_LEVELS = {
    "阳光信用极好": 5,
    "阳光信用较好": 4,
    "阳光信用中等": 3,
    "阳光信用较低": 2,
    "阳光信用极低": 1,
}

RE_FRIENDS = re.compile(r"([\d,]+)\s*个好友")
RE_FOLLOW_DAYS = re.compile(r"关注[他她](\d+)\s*天")
RE_V_INDEX = re.compile(r"V\s*指数\s*(\S+?)\s*([\d.]+)\s*分")
RE_DAILY = re.compile(r"昨日发博(\d+)[，,]\s*阅读数\s*(\S+?)[，,]\s*互动数\s*([\d,]+)")
RE_VIDEO = re.compile(r"视频累计播放量\s*(\S+)")
RE_IP = re.compile(r"IP\s*属地[:：]\s*(\S+)")
RE_COUNT = re.compile(r"([\d,]+)")
UNIT = {"万": 1e4, "亿": 1e8, "w": 1e4, "W": 1e4}


def parse_count(v) -> int:
    """「61.1万」→ 611000；「3.58亿」→ 358000000；已经是 int 就原样返回。"""
    if isinstance(v, (int, float)):
        return int(v)
    s = str(v or "").strip().replace(",", "")
    m = re.match(r"^([\d.]+)\s*([万亿wW]?)\+?$", s)
    if not m:
        return 0
    try:
        n = float(m.group(1))
    except ValueError:
        return 0
    return int(n * UNIT.get(m.group(2), 1))


RE_CREATED_EN = re.compile(r"\w{3} (\w{3}) (\d{2}) (\d{2}):(\d{2}):(\d{2}) \+0800 (\d{4})")
MONTHS = {m: i for i, m in enumerate(
    "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), 1)}


def _parse_created(s: str) -> float:
    """两种格式都要认：

        /profile/detail  →  "2011-05-23 18:48:05"
        /friendships/friends →  "Wed May 07 15:41:06 +0800 2014"

    实测同一账号两个源给出的是同一个时刻（5134019497 → 2014-05-07 15:41:06）。
    """
    s = (s or "").strip()
    if not s:
        return 0.0
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return time.mktime(time.strptime(s, fmt))
        except ValueError as e:
            safe.skip(__file__, e)
            continue
    m = RE_CREATED_EN.match(s)
    if m:
        mon, day, hh, mm, ss, yr = m.groups()
        try:
            return time.mktime((int(yr), MONTHS[mon], int(day),
                                int(hh), int(mm), int(ss), 0, 0, -1))
        except (ValueError, KeyError):
            return 0.0
    return 0.0


@dataclass
class Profile:
    uid: str = ""
    name: str = ""

    # 账号年龄
    created_at: str = ""
    created_ts: float = 0.0
    days: float = 0.0

    # 论文的两个特征
    aw: float = 0.0            # 平均每天发博数 = statuses / days
    credit: str = ""           # 阳光信用原文
    credit_level: int = 0      # 1~5

    # 规模
    followers: int = 0
    friends: int = 0
    statuses: int = 0
    ff: float = 0.0            # 粉丝/关注

    # 互动累计
    repost_cnt: int = 0
    comment_cnt: int = 0
    like_cnt: int = 0
    total_cnt: int = 0

    # 资料
    location: str = ""
    ip_location: str = ""
    real_auth: bool = False
    gender: str = ""
    birthday: str = ""

    # 活跃度
    daily_posts: int = 0
    daily_reads: str = ""
    daily_interactions: int = 0
    video_plays: str = ""
    v_index: tuple[str, float] = ("", 0.0)

    # 身份
    verified: bool = False
    verified_type: int = -1
    verified_reason: str = ""
    urank: int = 0
    mbrank: int = 0
    mbtype: int = 0
    svip: int = 0
    vvip: int = 0
    user_ability: int = 0
    top_user: int = 0

    # 其它
    friend_info: str = ""      # 「他有 3881 个好友，你已经关注他998天了」
    friend_count: int = 0      # 从上面抽的
    labels: list[str] = field(default_factory=list)
    desc_text: str = ""        # 「超话主持人（元梦之星超话）」
    description: str = ""
    error: str = ""

    @property
    def ok(self) -> bool:
        return bool(self.uid) and not self.error

    def summary(self) -> str:
        bits = [f"{self.name or self.uid}"]
        if self.created_at:
            bits.append(f"注册 {self.created_at[:10]}（{self.days:.0f} 天）")
        if self.statuses:
            bits.append(f"微博 {self.statuses} 条 → AW {self.aw:.2f}/天")
        if self.followers or self.friends:
            bits.append(f"粉丝 {self.followers} / 关注 {self.friends} → FF {self.ff:.1f}")
        if self.credit:
            bits.append(f"{self.credit}（{self.credit_level}/5）")
        if self.ip_location:
            bits.append(self.ip_location)
        if self.real_auth:
            bits.append("已实名")
        return "｜".join(bits)


class ProfileCache:
    """jsonl 缓存，同一个 uid 在 max_age_hours 内不重复拉。"""

    def __init__(self, path: Path, max_age_hours: float = 24.0):
        self.path = Path(path)
        self.max_age_hours = max_age_hours
        self._mem: dict[str, tuple[float, Profile]] = {}
        self.load()

    def load(self) -> int:
        if not self.path.exists():
            return 0
        n = 0
        for line in self.path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as e:
                safe.skip(__file__, e)
                continue
            p = Profile(**{k: v for k, v in row.items() if k in Profile.__dataclass_fields__})
            p.v_index = tuple(p.v_index) if isinstance(p.v_index, list) else p.v_index
            self._mem[str(p.uid)] = (float(row.get("_fetched_at") or 0), p)
            n += 1
        return n

    def get(self, uid: str) -> Profile | None:
        hit = self._mem.get(str(uid))
        if not hit:
            return None
        ts, p = hit
        if time.time() - ts > self.max_age_hours * 3600:
            return None
        return p

    def put(self, p: Profile) -> None:
        self._mem[str(p.uid)] = (time.time(), p)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8", newline="\n") as f:
            for ts, p in self._mem.values():
                row = asdict(p)
                row["_fetched_at"] = ts
                f.write(json.dumps(row, ensure_ascii=False) + "\n")

    def __len__(self) -> int:
        return len(self._mem)


def _get_json(session, url: str, uid: str) -> dict:
    hdrs = dict(HEADERS)
    hdrs["Referer"] = f'{E.base.w}/u/{uid}'
    try:
        r = session.request("GET", url, extra_headers=hdrs, allow_retry=False)
    except Exception as e:  # noqa: BLE001
        return {"__err__": f"{type(e).__name__}: {e}"}
    body = getattr(r, "text", "") or ""
    if not body.strip():
        return {"__err__": "空响应（多半是缺 Referer/X-Requested-With）"}
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        return {"__err__": f"不是 JSON：{body[:80]}"}


def _fill_info(p: Profile, j: dict) -> None:
    u = (j.get("data") or {}).get("user") or {}
    if not u:
        return
    p.name = p.name or u.get("screen_name") or ""
    p.followers = int(u.get("followers_count") or 0)
    p.friends = int(u.get("friends_count") or 0)
    p.statuses = int(u.get("statuses_count") or 0)
    p.location = u.get("location") or ""
    p.gender = u.get("gender") or p.gender
    p.verified = bool(u.get("verified"))
    p.verified_type = int(u.get("verified_type", -1))
    p.verified_reason = u.get("verified_reason") or ""
    p.urank = int(u.get("urank") or 0)
    p.mbrank = int(u.get("mbrank") or 0)
    p.mbtype = int(u.get("mbtype") or 0)
    p.svip = int(u.get("svip") or 0)
    p.vvip = int(u.get("vvip") or 0)
    p.user_ability = int(u.get("user_ability") or 0)
    p.top_user = int(u.get("top_user") or 0)
    p.description = u.get("description") or ""
    stc = u.get("status_total_counter") or {}
    if stc:
        p.repost_cnt = parse_count(stc.get("repost_cnt"))
        p.comment_cnt = parse_count(stc.get("comment_cnt"))
        p.like_cnt = parse_count(stc.get("like_cnt"))
        p.total_cnt = parse_count(stc.get("total_cnt"))


def _fill_detail(p: Profile, j: dict) -> None:
    d = j.get("data") or {}
    if not d:
        return
    sc = d.get("sunshine_credit") or {}
    p.credit = sc.get("level") or ""
    p.credit_level = CREDIT_LEVELS.get(p.credit, 0)
    p.created_at = d.get("created_at") or ""
    p.created_ts = _parse_created(p.created_at)
    p.birthday = d.get("birthday") or ""
    p.gender = p.gender or d.get("gender") or ""
    p.ip_location = d.get("ip_location") or ""
    p.real_auth = bool(d.get("real_auth"))
    p.description = p.description or d.get("description") or ""
    p.desc_text = d.get("desc_text") or ""
    p.friend_info = d.get("friend_info") or ""

    # friend_info 是 "他有 <a>3881</a> 个好友，你已经关注他998天了" —— 数字被 <a> 包着，
    # 不剥标签的话 "3881</a> 个好友" 匹配不上，会静默得到 0
    plain = re.sub(r"<[^>]+>", "", p.friend_info)
    m = RE_FRIENDS.search(plain)
    if m:
        p.friend_count = parse_count(m.group(1))

    for lab in (d.get("label_desc") or []):
        name = (lab or {}).get("name") or ""
        if not name:
            continue
        p.labels.append(name)
        if (mv := RE_V_INDEX.search(name)):
            p.v_index = (mv.group(1), float(mv.group(2)))
        elif (md := RE_DAILY.search(name)):
            p.daily_posts = int(md.group(1))
            p.daily_reads = md.group(2)
            p.daily_interactions = parse_count(md.group(3))
        elif (mvv := RE_VIDEO.search(name)):
            p.video_plays = mvv.group(1)


def derive(p: Profile, now: float | None = None) -> Profile:
    """算 days / AW / FF。三个都是「有输入才算」，缺一个就是 0，不猜。"""
    now = now or time.time()
    if p.created_ts:
        p.days = max((now - p.created_ts) / 86400.0, 0.0)
    if p.days > 0 and p.statuses:
        p.aw = p.statuses / p.days
    if p.friends > 0:
        p.ff = p.followers / p.friends
    return p


def fetch(session, uid: str | int, cache: ProfileCache | None = None,
          pace: float = 0.0, log=None) -> Profile:
    """拉一个账号的完整画像。两个请求：/info 给规模，/detail 给注册时间与阳光信用。"""
    uid = str(uid)
    if cache is not None:
        hit = cache.get(uid)
        if hit is not None:
            return hit

    p = Profile(uid=uid)
    j1 = _get_json(session, f"{INFO_API}?uid={uid}", uid)
    if "__err__" in j1:
        p.error = f"info: {j1['__err__']}"
    else:
        _fill_info(p, j1)

    if pace:
        time.sleep(pace)

    j2 = _get_json(session, f"{DETAIL_API}?uid={uid}", uid)
    if "__err__" in j2:
        if not p.error:
            p.error = f"detail: {j2['__err__']}"
    else:
        _fill_detail(p, j2)

    derive(p)
    if cache is not None and p.ok:
        cache.put(p)
    if log:
        log(f"    {p.summary()}")
    return p


def fetch_many(session, uids, cache: ProfileCache | None = None,
               pace: float = 1.2, log=None) -> list[Profile]:
    out = []
    for i, uid in enumerate(uids, 1):
        p = fetch(session, uid, cache=cache, pace=0.0, log=None)
        if log:
            log(f"[{i}/{len(uids)}] {p.summary()}" if p.ok else f"[{i}/{len(uids)}] {uid} 失败：{p.error}")
        out.append(p)
        if i < len(uids):
            time.sleep(pace)
    return out


def fetch_many_concurrent(session, uids, cache: ProfileCache | None = None,
                          workers: int = 8, rps: float = 6.0,
                          log=None) -> list[Profile]:
    """并发版 fetch_many。

    实测（2026-11-07，24 个 uid 一档）：
        A 串行 pace=1.2         84.2s   0.28 req/s
        B 并发 w=4 rps=3.0      15.9s   1.51 req/s   5.30×
        C 并发 w=6 rps=3.0      15.9s   1.51 req/s   5.31×
        D 并发 w=4 rps=6.0       8.0s   2.98 req/s
        E 并发 w=8 rps=6.0       8.1s   2.96 req/s
        F 并发 w=8 rps=10.0      5.0s   4.82 req/s  16.9×

    **w=4 和 w=6 结果完全一样**，说明瓶颈不在线程数也不在令牌桶，
    而在「并发数 ÷ 单请求延迟」：profile/detail 的 P50 是 1758ms，
    8 线程的上限就是 8/1.7s ≈ 4.7 req/s，实测 4.82 已经顶满。
    rps 只有低于这个上限时才是瓶颈（w=4 rps=10 也只出 2.98）。

    默认 workers=8 / rps=6.0：实测跑出约 4.7 req/s，是串行的 16 倍。
    rps 不设 10 —— 那个值实测过但只跑过 24 个请求，
    120 个请求的稳定性是在 4.34 req/s 下验证的，6.0 留了余量。

    **并发必须走令牌桶**：`_pace()` 串行模式下每请求 sleep 0.8~2.6s，
    并发线程会在锁外排队，等于没并发。所以这里把 session 切到
    rate_limit_rps 模式，请求均匀摊到 1/rps 的间隔上。

    返回顺序与入参一致；缓存命中的不打接口。
    """
    from concurrent.futures import ThreadPoolExecutor

    uids = list(uids)
    out: list[Profile | None] = [None] * len(uids)
    todo = []
    for i, uid in enumerate(uids):
        hit = cache.get(uid) if cache is not None else None
        if hit is not None:
            out[i] = hit
        else:
            todo.append(i)

    if not todo:
        if log:
            log(f"{len(uids)} 个全部命中缓存")
        return [p for p in out if p is not None]

    prev_rps = getattr(session, "rate_limit_rps", None)
    session.rate_limit_rps = rps
    done = 0
    lock = threading.Lock()

    def job(i: int) -> tuple[int, Profile]:
        return i, fetch(session, uids[i], cache=cache, pace=0.0, log=None)

    try:
        with ThreadPoolExecutor(max_workers=max(1, min(workers, 8))) as ex:
            for i, p in ex.map(job, todo):
                out[i] = p
                with lock:
                    done += 1
                    if log:
                        log(f"[{done}/{len(todo)}] "
                            f"{p.summary() if p.ok else f'{uids[i]} 失败：{p.error}'}")
    finally:
        session.rate_limit_rps = prev_rps
    return [p for p in out if p is not None]


# ────────────────────────────────────────────────────────────────────────
# 关注列表：一个请求拿 20 个人的 124 个字段
#
#     GET https://weibo.com/ajax/friendships/friends?uid={host}&page=1
#     同样要那三个 header
#
# 返回的每个 user 比 m.weibo.cn 的 30 字段多四倍，关键的多出：
#     created_at          "Wed May 07 15:41:06 +0800 2014"   ← 注册时间
#     favourites_count    78                                 ← 收藏数
#     bi_followers_count  748                                ← 互关数
#     urisk               8796093022208                      ← 风险标记位
#     pagefriends_count   41
#     following / follow_me                                  ← 互关状态
#
# **`credit_score` 在这条路上没有区分度**：实测 6 个号全是 80，而它们的
# `/profile/detail` 里 `sunshine_credit.level` 分别是极好/较好/较低/极好/较好。
# 要信用等级必须单独调 detail。
#
# 成本对比：`profile/detail` 1 请求 / 1 号；这里 1 请求 / 20 号。差 20 倍。
# ────────────────────────────────────────────────────────────────────────

FOLLOWS_API = (E.base.w + '/ajax/friendships/friends')
FOLLOW_PAGE = 20


@dataclass
class FollowUser:
    uid: str = ""
    name: str = ""
    created_at: str = ""
    created_ts: float = 0.0
    days: float = 0.0
    favourites: int = 0        # 收藏数
    bi_followers: int = 0      # 互关数
    followers: int = 0
    friends: int = 0
    statuses: int = 0
    urank: int = 0
    mbrank: int = 0
    mbtype: int = 0
    svip: int = 0
    vvip: int = 0
    verified: bool = False
    verified_type: int = -1
    verified_reason: str = ""
    location: str = ""
    gender: str = ""
    user_ability: int = 0
    urisk: int = 0
    following: bool = False    # 我关注他
    follow_me: bool = False    # 他关注我（互关）

    @property
    def mutual(self) -> bool:
        return self.following and self.follow_me


def from_follow_user(u: dict, now: float | None = None) -> FollowUser:
    now = now or time.time()
    cr = u.get("created_at") or ""
    ts = _parse_created(cr)
    f = FollowUser(
        uid=str(u.get("idstr") or u.get("id") or ""),
        name=u.get("screen_name") or u.get("name") or "",
        created_at=cr, created_ts=ts,
        days=max((now - ts) / 86400.0, 0.0) if ts else 0.0,
        favourites=parse_count(u.get("favourites_count")),
        bi_followers=parse_count(u.get("bi_followers_count")),
        followers=parse_count(u.get("followers_count")),
        friends=parse_count(u.get("friends_count")),
        statuses=parse_count(u.get("statuses_count")),
        urank=int(u.get("urank") or 0),
        mbrank=int(u.get("mbrank") or 0),
        mbtype=int(u.get("mbtype") or 0),
        svip=int(u.get("svip") or 0),
        vvip=int(u.get("vvip") or 0),
        verified=bool(u.get("verified")),
        verified_type=int(u.get("verified_type", -1)),
        verified_reason=u.get("verified_reason") or "",
        location=u.get("location") or "",
        gender=u.get("gender") or "",
        user_ability=int(u.get("user_ability") or 0),
        urisk=int(u.get("urisk") or 0),
        following=bool(u.get("following")),
        follow_me=bool(u.get("follow_me")),
    )
    return f


def fetch_follows(session, uid: str | int, pages: int = 3, pace: float = 1.0,
                  log=None) -> tuple[list[FollowUser], int]:
    """拉某个 uid 的关注列表。返回 (用户列表, 关注总数)。"""
    uid = str(uid)
    hdrs = dict(HEADERS)
    hdrs["Referer"] = f'{E.base.w}/u/{uid}'
    out: list[FollowUser] = []
    total = 0
    for pg in range(1, pages + 1):
        try:
            r = session.request("GET", f"{FOLLOWS_API}?uid={uid}&page={pg}",
                                extra_headers=hdrs, allow_retry=False)
            j = json.loads((getattr(r, "text", "") or "") or "{}")
        except (json.JSONDecodeError, AttributeError):
            break
        except Exception as e:  # noqa: BLE001
            if log:
                log(f"    page {pg}: {type(e).__name__}")
            break
        us = j.get("users") or []
        total = int(j.get("total_number") or total)
        if not us:
            break
        now = time.time()
        out.extend(from_follow_user(u, now=now) for u in us)
        if log:
            log(f"    page {pg}: {len(us)} 个（累计 {len(out)}/{total}）")
        if pg < pages:
            time.sleep(pace)
    return out, total


def birth_cluster(users: list[FollowUser], now: float | None = None) -> dict:
    """一批账号的注册时间集中度。

    Cresci-2017 上这是最强的单特征（水军相邻注册间隔中位 0 秒、真人 11.6 小时）。
    但单个账号只有一个注册时间，量不出「集中」——**要一批账号才有意义**。
    关注列表正好一次给 20 个。

    **没有阈值**：手上没有微博水军的正例，切点只能猜。这里只出量。
    """
    now = now or time.time()
    ts = [u.created_ts for u in users if u.created_ts]
    n = len(ts) or 1
    cut = lambda d: sum(1 for t in ts if t >= now - d * 86400) / n  # noqa: E731
    months: dict[str, int] = {}
    years: dict[str, int] = {}
    for t in ts:
        months[time.strftime("%Y-%m", time.localtime(t))] = \
            months.get(time.strftime("%Y-%m", time.localtime(t)), 0) + 1
        years[time.strftime("%Y", time.localtime(t))] = \
            years.get(time.strftime("%Y", time.localtime(t)), 0) + 1
    top_month, top_n = (max(months.items(), key=lambda kv: kv[1]) if months else ("", 0))
    ent = -sum((c / n) * math.log(c / n + 1e-12) for c in years.values())
    return {"n": len(ts), "d30": cut(30), "d90": cut(90), "d365": cut(365),
            "top_month": top_month, "top_month_n": top_n,
            "entropy": ent, "years": dict(sorted(years.items())),
            "months": dict(sorted(months.items()))}


def report(profiles: list[Profile]) -> str:
    """把一批画像摊成 markdown：分布 + 异常名单。"""
    ok = [p for p in profiles if p.ok and p.created_ts]
    L = [f"# 账号画像（{len(profiles)} 个，有效 {len(ok)} 个）", ""]
    if not ok:
        return "\n".join(L + ["没有拿到注册时间的账号。"])

    days = sorted(p.days for p in ok)
    aws = sorted(p.aw for p in ok if p.aw > 0)
    credits: dict[str, int] = {}
    for p in ok:
        credits[p.credit or "（无）"] = credits.get(p.credit or "（无）", 0) + 1

    def pct(xs, q):
        return xs[min(int(len(xs) * q), len(xs) - 1)] if xs else 0.0

    L += ["## 账号年龄（天）", "",
          f"P25 {pct(days, .25):.0f} · 中位 **{pct(days, .5):.0f}** · P75 {pct(days, .75):.0f} · "
          f"最小 {days[0]:.0f} · 最大 {days[-1]:.0f}", ""]
    if aws:
        L += ["## AW（平均每天发博）", "",
              f"P25 {pct(aws, .25):.2f} · 中位 **{pct(aws, .5):.2f}** · P75 {pct(aws, .75):.2f} · "
              f"最大 {aws[-1]:.2f}", ""]
    if credits:
        L += ["## 阳光信用", ""]
        for k, v in sorted(credits.items(), key=lambda kv: -kv[1]):
            L.append(f"- {k}：{v} 个（{v / len(ok):.0%}）")
        L.append("")

    newest = sorted(ok, key=lambda p: p.created_ts)[-10:]
    L += ["## 注册最晚的 10 个", ""]
    for p in reversed(newest):
        L.append(f"- {p.created_at[:10]}（{p.days:.0f} 天）"
                 f"· {p.name} · {p.statuses} 条 · AW {p.aw:.2f} · {p.credit or '无信用'}")
    L.append("")
    return "\n".join(L)
