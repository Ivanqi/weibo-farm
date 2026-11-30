"""账号指纹：把「这几个号是一批的」从猜测变成可数的四条线。

为什么单独一个模块 —— `batch.py` 只用注册时间一条线，`cohort.py` 只用 uid
号段一条线。它们各自都只测出了「同源」的一个侧面，而且都有各自的噪声源：

    uid 号段   老年段与近年段密度差一个数量级，gap 要估
    注册时间   要 2 个请求，且公司正常矩阵也会同日
    属地       66% 覆盖率（674/1019），且只到省
    客户端名   只有一小部分人改过

四条线**互相独立**：注册时间是「什么时候开的号」，uid 是「在哪一批号里」，
属地是「在哪注册的」，客户端名是「平时用什么发」。伪造一条容易，四条同时同不是。

判据：**≥3 维相同才算同批**。两维相同在这份数据里满地都是。

实测（26 个商单矩阵账号）：

    uid 号段    6 段覆盖 20/26
    注册时间    7 个日期，11 个在同一天 2012-12-14
    属地        —
    客户端名    —

四维全同的组合 = 铁证；三维 = 同批；两维 = 只是「看着像」。

不判什么：
    - 不判「这批号是水军」还是「这家公司养的号」
    - 不判动机。公司批量注册运营号、MCN 矩阵、粉丝后援会都会命中
"""
from __future__ import annotations

import collections
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Sequence
from src import safe

# uid 相邻间隔在这个范围内 → 同号段。
# 微博 uid 是递增分配的，2009~2012 年段密度低（一个号段跨几天），
# 2018 年后密度高（一个号段跨几小时）。10 万是折中值，实测商单矩阵 6 段覆盖 77%。
UID_GAP = 100_000

# 注册时间同一天 → 算同批。放宽到 1 天以内覆盖跨时区。
BATCH_DAYS = 1.0

# 至少几维相同才算同批 —— **这个想法是错的，改成加权**。
#
# 实测 26 个商单矩阵账号（325 对）与 10 个随机号（45 对）的维度组合分布：
#
#     组合            矩阵        对照
#     (无)           70.5%      97.8%
#     reg            10.8%       0%
#     reg+uid         9.5%       0%
#     region          7.7%     2.2%
#     reg+region      1.5%       0%
#
# 「≥3 维」一条都不命中 —— 因为这批号的**属地是散的**（安徽/北京/广西/广东/山东/
# 福建/湖北/黑龙江…），买号的人是各地注册的，只是同批买。「维度数量」不是正确的
# 聚合方式，「哪几维」才是：`reg` 和 `uid` 都指向「同一批注册」这一个事实，
# 它们同现是强证据；`region` 只说明「都在中国」。
#
# 所以改成加权计数：
DIM_WEIGHT = {"reg": 2, "uid": 2, "region": 1, "client": 1}

MIN_DIMS = 3          # 旧判据（保留给显式调用，默认不再用）

# 加权分 ≥2 就成团：矩阵 20.3%（reg 10.8% + reg+uid 9.5%），对照 0%。
MIN_SCORE = 2

# ≥4 分 = 铁证：矩阵 9.5%，对照 0%。
STRONG_SCORE = 4

# 自定义客户端名：微博允许改，改过的人极少。
# 「肖战顺顺利利」「守宠若鲸iPhone 14 Pro Max(暗紫色)」这类是粉丝标识。
# 系统默认名里出现这些词就说明被人改过。
DEFAULT_CLIENT_WORDS = (
    "iPhone", "Android", "微博网页版", "微博 weibo.com", "微博轻享版",
    "HarmonyOS", "iPad", "Android客户端", "微博视频号", "微博",
)

# **整串就该是默认名**的一批。这三个坑都在「默认词在中间」那条规则上翻车：
#   `专业版微博平台` —— 微博官方的专业版客户端（企业/媒体用），
#     11 个矩阵账号里 8 个是它，被算成「同客户端」，让 client 维从 0/55 涨到 28/55。
# 判「改过」看的是「默认词前面有没有人写的字」，但这类词本身就是默认词的扩展。
EXACT_DEFAULT = {
    "专业版微博平台", "微博专业版", "专业版iPhone", "专业版Android",
    "微博视频号", "微博网页版", "微博轻享版", "微博 weibo.com",
    "iPhone客户端", "Android客户端", "iPad客户端", "HarmonyOS客户端",
    "微博", "微博国际版", "微博极速版",
}

# 「不是终端」的来源，要排掉 —— 它们不含默认词，但也不是人改的名字。
# 实测踩过：`<source>足球超话</source>` 被判成自定义客户端，26 个体育号里
# 十几个命中，看着像「同客户端」，其实是「同一个超话」。
NOT_A_CLIENT = (
    "超话", "话题", "微博品牌活动", "微博会员", "微博 sport", "微博音乐",
    "绿洲", "秒拍", "头条文章", "微博直播", "粉丝头条", "微博抽奖平台",
)

RE_BRAND = re.compile(r"(华为|HUAWEI|小米|Xiaomi|OPPO|vivo|荣耀|HONOR|三星|Samsung|"
                      r"一加|OnePlus|realme|魅族|Redmi|NZONE|nova|Mate)", re.I)


@dataclass
class AccountSig:
    """一个账号的四维指纹。缺的维度留空，不猜。"""
    uid: str
    reg_ts: float = 0.0             # 注册时间戳
    region: str = ""                # 「发布于 江苏」剥成「江苏」
    client: str = ""                # 自定义客户端名（默认名不算）
    name: str = ""
    followers: int = 0

    @property
    def uid_int(self) -> int:
        try:
            return int(self.uid)
        except Exception:
            return 0

    @property
    def reg_day(self) -> str:
        if not self.reg_ts:
            return ""
        import datetime as dt
        return dt.datetime.fromtimestamp(self.reg_ts).strftime("%Y-%m-%d")


def norm_region(s: str) -> str:
    """「发布于 江苏」→「江苏」；「IP属地：湖南」→「湖南」。"""
    if not s:
        return ""
    s = re.sub(r"^(发布于|IP\s*属地\s*[:：]?)\s*", "", s.strip())
    return s.strip()


def is_custom_client(s: str) -> bool:
    """这串客户端名是人改过的吗。

    三条：
      1. 空 / 太短 / 是「超话·话题·品牌活动」这类非终端来源 → 不是
      2. **以系统默认词开头** → 是默认名（`iPhone客户端`、`Android`、`微博网页版`）
      3. **默认词前面还有字** → 人改过（`守宠若鲸iPhone 14 Pro Max(暗紫色)`）

    第 3 条是踩出来的：第一版只看「含不含默认词」，把
    `守宠若鲸iPhone 14 Pro Max` 判成默认名 —— 而那恰恰是最有价值的一类，
    用户把设备名前面加了自己的标识。
    """
    t = (s or "").strip()
    if not t or len(t) < 2:
        return False
    if t in EXACT_DEFAULT:
        return False
    if any(w in t for w in NOT_A_CLIENT):
        return False
    low = t.lower()
    for w in DEFAULT_CLIENT_WORDS:
        i = low.find(w.lower())
        if i == 0:
            return False            # 默认词开头 → 默认名
        if i > 1:
            return True             # 默认词前面有人写的字 → 改过
    return True                     # 完全不含默认词 → 改过


@dataclass
class Pair:
    a: AccountSig
    b: AccountSig
    dims: list[str] = field(default_factory=list)

    @property
    def n(self) -> int:
        return len(self.dims)

    @property
    def score(self) -> int:
        """加权分：reg/uid 各 2 分（都指向「同批注册」），region/client 各 1 分。"""
        return sum(DIM_WEIGHT.get(d, 1) for d in self.dims)

    @property
    def verdict(self) -> str:
        if self.score >= STRONG_SCORE:
            return "铁证"
        if self.score >= MIN_SCORE:
            return "同批"
        return "散"


def compare(a: AccountSig, b: AccountSig, gap: int = UID_GAP) -> Pair:
    dims: list[str] = []
    ua, ub = a.uid_int, b.uid_int
    if ua and ub and abs(ua - ub) <= gap:
        dims.append("uid")
    if a.reg_ts and b.reg_ts and abs(a.reg_ts - b.reg_ts) <= BATCH_DAYS * 86400:
        dims.append("reg")
    if a.region and b.region and a.region == b.region:
        dims.append("region")
    if a.client and b.client and a.client == b.client:
        dims.append("client")
    return Pair(a, b, dims)


def groups(sigs: Sequence[AccountSig], gap: int = UID_GAP,
           min_score: int = MIN_SCORE) -> list[list[AccountSig]]:
    """两两比，用并查集并团。n 个号 = n(n-1)/2 次比，1000 个号 50 万次可接受。"""
    parent = {s.uid: s.uid for s in sigs}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i, a in enumerate(sigs):
        for b in sigs[i + 1:]:
            p = compare(a, b, gap)
            if p.score >= min_score:
                ra, rb = find(a.uid), find(b.uid)
                if ra != rb:
                    parent[ra] = rb

    buckets: dict[str, list[AccountSig]] = collections.defaultdict(list)
    for s in sigs:
        buckets[find(s.uid)].append(s)
    out = [v for v in buckets.values() if len(v) > 1]
    out.sort(key=lambda g: -len(g))
    return out


def describe(g: Sequence[AccountSig], gap: int = UID_GAP) -> str:
    """一句话讲清这个团凭什么被并在一起。"""
    if len(g) < 2:
        return ""
    # 统计团内每条维度命中了多少对
    hit = collections.Counter()
    total = 0
    best = 0
    for i, a in enumerate(g):
        for b in g[i + 1:]:
            total += 1
            p = compare(a, b, gap)
            best = max(best, p.score)
            for d in p.dims:
                hit[d] += 1
    if not total:
        return ""
    parts = [f"{k} {v}/{total}" for k, v in hit.most_common()]
    regs = collections.Counter(s.reg_day for s in g if s.reg_day)
    top_reg = regs.most_common(1)[0] if regs else ("", 0)
    head = f"{len(g)} 个号"
    if top_reg[1] > 1:
        head += f"（{top_reg[1]} 个注册于 {top_reg[0]}）"
    return f"{head} · {' · '.join(parts)} · 最高 {best} 分"


def from_rows(rows: Iterable[dict]) -> list[AccountSig]:
    """从字典列表建指纹。字段名兼容 accounts_all.csv 与 profile.Profile。"""
    out = []
    for r in rows:
        uid = str(r.get("uid") or r.get("\ufeffuid") or "").strip()
        if not uid:
            continue
        reg = r.get("reg_ts") or r.get("created_ts") or 0
        try:
            reg = float(reg)
        except Exception:
            reg = 0.0
        out.append(AccountSig(
            uid=uid,
            reg_ts=reg,
            region=norm_region(str(r.get("region") or r.get("region_name") or "")),
            client=str(r.get("client") or "").strip(),
            name=str(r.get("name") or r.get("screen_name") or ""),
            followers=int(float(r.get("followers") or r.get("followers_count") or 0)),
        ))
    return out


def report(gs: Sequence[Sequence[AccountSig]], gap: int = UID_GAP) -> str:
    if not gs:
        return "没有 ≥3 维相同的账号组"
    lines = [f"同批组：{len(gs)} 个"]
    for g in gs[:20]:
        lines.append(f"  {describe(g, gap)}")
        lines.append("    " + "、".join(s.name or s.uid for s in g[:10])
                     + (" …" if len(g) > 10 else ""))
    return "\n".join(lines)


# ══════════════════════════════════════════════════════════════════
# 网络：一个号 2 个请求（detail + 一页时间线）
# ══════════════════════════════════════════════════════════════════
H_JSON = {"X-Requested-With": "XMLHttpRequest",
          "Accept": "application/json, text/plain, */*"}

DETAIL_API = "https://weibo.com/ajax/profile/detail?uid={uid}"
TIMELINE_API = ("https://m.weibo.cn/api/container/getIndex"
                "?type=uid&value={uid}&containerid=107603{uid}")


def fetch_detail(session, uid: str) -> dict:
    """注册时间 + 属地。

    **必须走 `extra_headers` 而不是 `headers`** —— `Session.request` 只认前者，
    传错名字不报错，三个 header 没加上，接口返回 0 字节空 body，
    于是每条都是 `reg=-` `region=-`（踩过一次）。

    ⚠️ 这个接口里的 `followers` **恒为 `{"total_number": 0}`**，实测
    `1351330007` 真实 20,276 粉、`6466290670` 真实 616,253 粉，两个都返回 0。
    要粉丝数得走 `fetch_info`（`ajax/profile/info` 的 `followers_count`）。
    """
    import json as _json
    hdrs = {**H_JSON, "Referer": f"https://weibo.com/u/{uid}"}
    try:
        r = session.request("GET", DETAIL_API.format(uid=uid),
                            extra_headers=hdrs, allow_retry=False)
    except Exception:
        return {}
    body = getattr(r, "text", "") or ""
    if not body.strip():
        return {}
    try:
        return _json.loads(body).get("data") or {}
    except Exception:
        return {}


INFO_API = "https://weibo.com/ajax/profile/info?uid={uid}"


def fetch_info(session, uid: str) -> dict:
    """粉丝 / 关注 / 微博数 / 认证（`ajax/profile/info`）。

    返回 ~1.6 KB，比 detail 还小。`followers_count` 是**数字**不是「61.1万」，
    直接能用。
    """
    import json as _json
    hdrs = {**H_JSON, "Referer": f"https://weibo.com/u/{uid}"}
    try:
        r = session.request("GET", INFO_API.format(uid=uid),
                            extra_headers=hdrs, allow_retry=False)
    except Exception:
        return {}
    body = getattr(r, "text", "") or ""
    if not body.strip():
        return {}
    try:
        return (_json.loads(body).get("data") or {}).get("user") or {}
    except Exception:
        return {}


def fetch_client(session, uid: str) -> str:
    """拉一页时间线，取自定义客户端名的众数。

    众数而不是首个：一个号偶尔从网页版发一次，不代表它的终端。
    """
    try:
        r = session.request("GET", TIMELINE_API.format(uid=uid),
                            referer="https://m.weibo.cn/", allow_retry=False)
        if r is None or r.status_code != 200:
            return ""
        j = r.json()
    except Exception:
        return ""
    c = collections.Counter()
    for card in (j.get("data", {}).get("cards") or []):
        mb = card.get("mblog")
        if isinstance(mb, dict):
            src = (mb.get("source") or "").strip()
            if is_custom_client(src):
                c.update([src])
    return c.most_common(1)[0][0] if c else ""


def _parse_reg(s: str) -> float:
    """两种格式：`Wed May 07 15:41:06 +0800 2014` 与 `2011-05-23 18:48:05`。"""
    import datetime as dt
    for fmt in ("%a %b %d %H:%M:%S %z %Y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(s, fmt).timestamp()
        except Exception as e:
            safe.skip(__file__, e)
            continue
    return 0.0


class SigCache:
    """`data/profile/fp_cache.jsonl`，按 uid 存整条指纹。"""

    def __init__(self, path, max_age_hours: float = 72.0) -> None:
        import json as _json
        from pathlib import Path as _P
        self.path = _P(path)
        self.max_age = max_age_hours * 3600
        self.items: dict[str, dict] = {}
        try:
            with self.path.open(encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        r = _json.loads(line)
                    except Exception as e:
                        safe.skip(__file__, e)
                        continue
                    if r.get("uid"):
                        self.items[str(r["uid"])] = r
        except FileNotFoundError as e:
            safe.skip(__file__, e)
            pass

    def get(self, uid: str) -> dict | None:
        import time as _t
        r = self.items.get(str(uid))
        if r and _t.time() - float(r.get("at") or 0) < self.max_age:
            return r
        return None

    def put(self, uid: str, **kw) -> None:
        import time as _t
        self.items[str(uid)] = {"uid": str(uid), "at": _t.time(), **kw}

    def save(self) -> None:
        import json as _json
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("w", encoding="utf-8", newline="\n") as f:
            for r in self.items.values():
                f.write(_json.dumps(r, ensure_ascii=False) + "\n")

    def __len__(self) -> int:
        return len(self.items)


def build_sigs(session, uids: Iterable[str], names: dict | None = None,
               cache: "SigCache | None" = None, workers: int = 8,
               rps: float = 6.0, log=None) -> list[AccountSig]:
    """批量拉指纹。缓存命中的号一个请求都不发。

    并发走 `session.rate_limit_rps` 令牌桶（串行 pace 在多线程下会让线程排队，
    等于并发白做 —— 这个坑在 `session._pace()` 里修过）。
    """
    from concurrent.futures import ThreadPoolExecutor

    names = names or {}
    todo = list(dict.fromkeys(str(u) for u in uids if str(u).isdigit()))
    out: list[AccountSig] = []
    need: list[str] = []

    for uid in todo:
        hit = cache.get(uid) if cache is not None else None
        if hit is not None:
            out.append(AccountSig(
                uid=uid, reg_ts=float(hit.get("reg_ts") or 0),
                region=str(hit.get("region") or ""),
                client=str(hit.get("client") or ""),
                name=str(hit.get("name") or names.get(uid, "")),
                followers=int(hit.get("followers") or 0)))
        else:
            need.append(uid)

    if need:
        old_rps = getattr(session, "rate_limit_rps", None)
        try:
            session.rate_limit_rps = rps

            def one(uid: str) -> dict:
                d = fetch_detail(session, uid)
                reg = _parse_reg(str(d.get("created_at") or ""))
                # 粉丝数只能从 `ajax/profile/info` 拿 —— detail 里的
                # `followers.total_number` 恒为 0（见 fetch_detail 的注释）。
                inf = fetch_info(session, uid)
                fol = 0
                try:
                    fol = int(inf.get("followers_count") or 0)
                except (TypeError, ValueError):
                    fol = 0
                return {"uid": uid, "reg_ts": reg,
                        "region": norm_region(str(d.get("ip_location") or "")),
                        "client": fetch_client(session, uid),
                        "name": names.get(uid, "") or str(inf.get("screen_name") or ""),
                        "followers": fol}

            with ThreadPoolExecutor(max_workers=workers) as ex:
                for r in ex.map(one, need):
                    out.append(AccountSig(
                        uid=r["uid"], reg_ts=r["reg_ts"], region=r["region"],
                        client=r["client"], name=r["name"],
                        followers=int(r.get("followers") or 0)))
                    if cache is not None:
                        cache.put(r["uid"], **{k: v for k, v in r.items() if k != "uid"})
                    if log:
                        log(f"    [fp] {r['uid']} reg={AccountSig(uid=r['uid'], reg_ts=r['reg_ts']).reg_day or '-'}"
                            f" region={r['region'] or '-'} client={(r['client'] or '-')[:18]}")
        finally:
            if old_rps is not None or hasattr(session, "rate_limit_rps"):
                session.rate_limit_rps = old_rps

    order = {u: i for i, u in enumerate(todo)}
    out.sort(key=lambda s: order.get(s.uid, 999))
    return out


def evidence(gs: Sequence[Sequence[AccountSig]], gap: int = UID_GAP) -> str:
    """成团 → 一句给证据层用的话。没有团返回 ""。"""
    if not gs:
        return ""
    g = max(gs, key=len)
    if len(g) < 2:
        return ""
    return "同批账号：" + describe(g, gap)
