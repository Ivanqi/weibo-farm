"""账号级图存储 + 时间线特征 —— 用来验证「买量/水军」和「谣言扩散」。

用户 m04180 提的方案：先靠「一段时间讨论量爆涨」触发，再抓该趋势里每个
账号的互动史，建成图、生成时间线，从图上算三个特征：历史互动关系、
发博间隔规律性、文案一致性。

这个模块只负责**存图 + 算量**，不做判定（理由见 `src/spread.py` 末尾：
没有微博水军正例，阈值只能猜）。

## 为什么账号级口径才对

上一轮用「一条转发链内部的相邻间隔」算 CV，失败了：微博三个案子的链内 CV
是 1.40/3.15/1.89，落在 Cresci 真人区间，而且和 Cresci 水军的 1.5~1.65 重叠。
失败的原因是口径错了 —— Cresci 量的是**同一个账号的完整推文历史**，不是
「一条链上不同人各发一次」。

抓 timeline 才拿得到账号级序列。这是本模块存在的理由。

## 微博能拿到的边只有三种

1. **repost**：账号 A 转发了帖子 P（`/api/statuses/repostTimeline`）
2. **co_repost**：A 和 B 都转了同一个 P —— 这是**共同转发**，不是社交关系
3. **mention**：正文里 `@了谁` —— 实测很稀疏（6 条转发正文里只有 2 个 @，
   其中一个是「回复@某人」的对话），所以只能当弱边

**拿不到关注关系**：微博的 `friends`/`followers` 列表接口要单独权限，
`m.weibo.cn` 上没有。所以这里建的图是「账号×帖子」二分图展开，不是社交图。
这一点必须写清楚，否则会误以为能算「A 关注 B」。

## 存储

`data/graph/` 下三个 jsonl，增量追加，同一 key 后写覆盖先写：

- `accounts.jsonl`：每行一个账号快照（含 timeline 时间戳与转发标记）
- `posts.jsonl`：每行一条被追踪的帖子
- `edges.jsonl`：每行一条边

读的时候 `load()` 全量进内存 —— 微博量级下几千个账号没问题。
"""
from __future__ import annotations

import json
import math
import re
import statistics
import time
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .client import WeiboClient
from .rumor import parse_count, parse_time
from .session import M_WEIBO
from src import safe

RE_AT = re.compile(r"@([\u4e00-\u9fa5A-Za-z0-9_\-]{2,20})")
RE_URL = re.compile(r"https?://\S+")
RE_TOPIC = re.compile(r"#[^#]{1,60}#")

# 平台自己的模板文案 —— 不算「文案相同」。
# 实测（2026-11-06，22 个微博账号）：文案重复度最高的三个号（73% / 67% / 64%）
# 重复的全是这些东西：
#   「哇，心想事成了！终于抽到了许愿锦鲤拼图，我的马上就要拥有许愿锦鲤啦微博渔场」
#   「好」「中」「追剧」「萌宠」
# 前一类是微博渔场抽卡的游戏播报（每个参与的用户都发一模一样的句子），
# 后一类是单字/双字的互动回复。**这两类把真人的重复度顶到 70%，而它们
# 恰恰是真人行为**。Cresci-2017 上量同一口径：真人中位 0.008、水军 0.112，
# 水军反而更高但绝对值也低（那批水军是发垃圾广告链接，每条文案不同）。
# 所以这个量在微博上必须先把平台模板剔掉才有意义。
PLATFORM_TEMPLATE = re.compile(
    r"(微博渔场|心想事成了|终于抽到了|超话|签到|打卡|积分|领福利|领取|"
    r"我的马上就要拥有|一起为.*加油|转发微博|"
    r"^[好中赞嗯哦哈对是不是]{1,4}$|"
    r"^(追剧|萌宠|美食|旅游|电影|音乐|游戏|体育|星座|读书)$)")


# ── 数据结构 ──────────────────────────────────────────────────────────

@dataclass
class AccountNode:
    """一个账号。`posts` 与 `reposts` 都是**抓到的最近 N 条**，不是全历史。"""
    uid: str
    name: str = ""
    urank: int = 0
    mbrank: int = 0
    followers: int = 0
    follow: int = 0
    statuses: int = 0
    verified_type: int = -1
    posts: list[float] = field(default_factory=list)        # 全部发博时间戳（升序）
    repost_ts: list[float] = field(default_factory=list)    # 其中属于转发的
    texts: list[str] = field(default_factory=list)          # 正文（截断到 120 字）
    fetched_at: float = 0.0
    pages: int = 0

    @property
    def n(self) -> int:
        return len(self.posts)

    @property
    def repost_ratio(self) -> float:
        return len(self.repost_ts) / self.n if self.n else 0.0


@dataclass
class PostNode:
    """一条被追踪的帖子。"""
    mid: str
    author_uid: str = ""
    author: str = ""
    text: str = ""
    ts: float = 0.0
    reposts: int = 0
    comments: int = 0
    likes: int = 0
    reposters: list[str] = field(default_factory=list)   # 转发者 uid（去重）
    fetched_at: float = 0.0

    @property
    def spread(self) -> int:
        return self.reposts + self.comments + self.likes


@dataclass
class Edge:
    kind: str          # repost | co_repost | mention
    src: str           # uid
    dst: str           # uid（co_repost 时是被共同转发的帖子作者）
    mid: str = ""
    ts: float = 0.0


# ── 存储 ──────────────────────────────────────────────────────────────

class GraphStore:
    """三个 jsonl 的增量存储。后写覆盖先写，按 key 去重。"""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.accounts: dict[str, AccountNode] = {}
        self.posts: dict[str, PostNode] = {}
        self.edges: list[Edge] = []
        self._edge_keys: set[tuple] = set()
        self.load()

    # -- 读
    def _read(self, name: str) -> list[dict]:
        p = self.root / name
        if not p.exists():
            return []
        out = []
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError as e:
                safe.skip(__file__, e)
                continue
        return out

    def load(self) -> None:
        for d in self._read("accounts.jsonl"):
            try:
                self.accounts[d["uid"]] = AccountNode(**d)
            except TypeError as e:
                safe.skip(__file__, e)
                continue
        for d in self._read("posts.jsonl"):
            try:
                self.posts[d["mid"]] = PostNode(**d)
            except TypeError as e:
                safe.skip(__file__, e)
                continue
        for d in self._read("edges.jsonl"):
            try:
                e = Edge(**d)
            except TypeError as e:
                safe.skip(__file__, e)
                continue
            k = (e.kind, e.src, e.dst, e.mid)
            if k in self._edge_keys:
                continue
            self._edge_keys.add(k)
            self.edges.append(e)

    # -- 写（追加，同 key 由读时后者覆盖前者保证）
    def put_account(self, a: AccountNode) -> None:
        self.accounts[a.uid] = a
        with (self.root / "accounts.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(asdict(a), ensure_ascii=False) + "\n")

    def put_post(self, p: PostNode) -> None:
        self.posts[p.mid] = p
        with (self.root / "posts.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(asdict(p), ensure_ascii=False) + "\n")

    def add_edge(self, e: Edge) -> None:
        k = (e.kind, e.src, e.dst, e.mid)
        if k in self._edge_keys:
            return
        self._edge_keys.add(k)
        self.edges.append(e)
        with (self.root / "edges.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(asdict(e), ensure_ascii=False) + "\n")

    # -- 查
    def has_account(self, uid: str, max_age_hours: float = 12.0) -> bool:
        a = self.accounts.get(uid)
        if not a or not a.fetched_at:
            return False
        return (time.time() - a.fetched_at) / 3600 <= max_age_hours

    def co_repost_pairs(self, mid: str) -> list[tuple[str, str]]:
        """同时转过这条帖子的账号两两配对。"""
        rs = [e.src for e in self.edges if e.kind == "repost" and e.mid == mid]
        rs = list(dict.fromkeys(rs))
        out = []
        for i in range(len(rs)):
            for j in range(i + 1, len(rs)):
                out.append((rs[i], rs[j]))
        return out

    def accounts_sharing(self, min_shared: int = 3) -> list[tuple[str, str, int]]:
        """两个账号共同转发过多少条同一帖子 —— 「历史互动关系」的可测版本。"""
        by_mid: dict[str, set[str]] = defaultdict(set)
        for e in self.edges:
            if e.kind == "repost" and e.mid:
                by_mid[e.mid].add(e.src)
        pair: Counter[tuple[str, str]] = Counter()
        for who in by_mid.values():
            ws = sorted(who)
            for i in range(len(ws)):
                for j in range(i + 1, len(ws)):
                    pair[(ws[i], ws[j])] += 1
        return [(a, b, c) for (a, b), c in pair.most_common() if c >= min_shared]


# ── 抓取 ──────────────────────────────────────────────────────────────

def fetch_post(client: WeiboClient, mid: str, pages: int = 3,
               pace: float = 1.2, log=print) -> tuple[PostNode | None, list[dict]]:
    """拉一条帖子详情 + 转发链。返回 (PostNode, 原始转发行)。"""
    try:
        j = client.status_show(mid)
    except Exception as e:  # noqa: BLE001
        log(f"  取帖子 {mid} 失败 {type(e).__name__}")
        return None, []
    mb = j if isinstance(j, dict) and j.get("id") else (j.get("data") or j)
    if not mb:
        return None, []
    u = mb.get("user") or {}
    raw: list[dict] = []
    for page in range(1, max(1, pages) + 1):
        try:
            r = client.s.get_json(
                f"{M_WEIBO}/api/statuses/repostTimeline",
                params={"id": mid, "page": page},
                referer=f"{M_WEIBO}/detail/{mid}",
            )
        except Exception as e:  # noqa: BLE001
            log(f"  转发链 p{page} 失败 {type(e).__name__}")
            break
        rows = (r.get("data") or {}).get("data") or []
        if not rows:
            break
        raw.extend(rows)
        time.sleep(pace)
    node = PostNode(
        mid=str(mid),
        author_uid=str(u.get("id") or ""),
        author=u.get("screen_name") or "",
        text=WeiboClient.strip_html(mb.get("text") or "")[:200],
        ts=parse_time(mb.get("created_at") or "").timestamp()
        if parse_time(mb.get("created_at") or "") else 0.0,
        reposts=parse_count(mb.get("reposts_count")),
        comments=parse_count(mb.get("comments_count")),
        likes=parse_count(mb.get("attitudes_count")),
        fetched_at=time.time(),
    )
    seen = set()
    for r in raw:
        uid = str((r.get("user") or {}).get("id") or "")
        if uid and uid not in seen:
            seen.add(uid)
            node.reposters.append(uid)
    return node, raw


def fetch_account(client: WeiboClient, uid: str, pages: int = 3,
                  pace: float = 1.2, log=None) -> AccountNode | None:
    """抓一个账号最近 N 页博文，得到账号级时间序列（Cresci 口径）。"""
    posts: list[float] = []
    repost_ts: list[float] = []
    texts: list[str] = []
    info: dict[str, Any] = {}
    got = 0
    for page in range(1, max(1, pages) + 1):
        try:
            res = client.user_timeline(uid, page)
        except Exception as e:  # noqa: BLE001
            if log:
                log(f"    {uid} p{page} 失败 {type(e).__name__}")
            break
        items = res if isinstance(res, list) else (res.get("data") or {}).get("cards") or []
        if not items:
            break
        for it in items:
            mb = it.get("mblog") or it
            if not isinstance(mb, dict):
                continue
            t = parse_time(mb.get("created_at") or "")
            if not t:
                continue
            ts = t.timestamp()
            posts.append(ts)
            if mb.get("retweeted_status"):
                repost_ts.append(ts)
            txt = WeiboClient.strip_html(mb.get("text") or "")
            texts.append(RE_TOPIC.sub("", txt)[:120])
            if not info:
                u = mb.get("user") or {}
                info = {
                    "name": u.get("screen_name") or "",
                    "urank": u.get("urank") or 0,
                    "mbrank": u.get("mbrank") or 0,
                    "followers": parse_count(u.get("followers_count")),
                    "follow": parse_count(u.get("follow_count")),
                    "statuses": parse_count(u.get("statuses_count")),
                    "verified_type": u.get("verified_type", -1),
                }
            got += 1
        time.sleep(pace)
    if not posts:
        return None
    return AccountNode(
        uid=uid, posts=sorted(set(posts)), repost_ts=sorted(set(repost_ts)),
        texts=texts, fetched_at=time.time(), pages=pages, **info,
    )


# ── 时间线特征 ────────────────────────────────────────────────────────

def cadence_cv(ts: list[float]) -> float | None:
    """发博间隔的变异系数 —— Cresci 那个口径。

    先排序再算差。这一步不能省：`user_timeline` 返回的是**时间倒序**（最新在前），
    按原顺序做 `b - a` 会得到一堆负数，`if b > a` 全过滤掉，gaps 为空，函数返回
    None —— 45 个账号只有 2 个算出 CV，就是栽在这里。转发链恰好是升序，所以
    之前 22 个账号的测试没暴露。
    """
    if len(ts) < 4:
        return None
    ts = sorted(ts)
    gaps = [b - a for a, b in zip(ts, ts[1:]) if b > a]
    if len(gaps) < 3:
        return None
    m = statistics.mean(gaps)
    return statistics.pstdev(gaps) / m if m > 0 else None


def text_uniformity(texts: list[str], min_len: int = 8) -> float | None:
    """文案的自重复度：完全相同的正文占多少。

    **必须剔掉平台模板**（`PLATFORM_TEMPLATE`）与过短正文（`min_len`），
    否则量到的是微博渔场抽卡播报和「好」「中」这类互动回复 —— 那是真人
    行为，不是水军特征。这个教训来自 22 个账号的实测：不剔的时候重复度
    最高的三个号是 73%/67%/64%，剔完都是 0%。

    返回 None 表示样本不足（有效正文 < 4 条）。
    """
    keep = []
    for t in texts:
        s = t.strip()
        if not s or s == "转发微博" or len(s) < min_len:
            continue
        if PLATFORM_TEMPLATE.search(s):
            continue
        keep.append(s)
    if len(keep) < 4:
        return None
    c = Counter(keep)
    dup = sum(v for v in c.values() if v > 1)
    return dup / len(keep)


def burst_curve(events: Iterable[float], bucket: float = 300.0) -> list[tuple[float, int]]:
    """把时间戳按 bucket 秒聚合，返回 [(桶起点, 条数)...]。用来画热度曲线。"""
    ev = sorted(events)
    if not ev:
        return []
    t0 = ev[0]
    c: Counter[int] = Counter(int((t - t0) // bucket) for t in ev)
    return [(t0 + k * bucket, c[k]) for k in sorted(c)]


def burst_ratio(events: Iterable[float], window: float = 300.0) -> float | None:
    """最密集的 window 秒里占了多少。高 = 短时间集中爆发。"""
    ev = sorted(events)
    if len(ev) < 5:
        return None
    best, j = 1, 0
    for i in range(len(ev)):
        while j < len(ev) and ev[j] - ev[i] <= window:
            j += 1
        best = max(best, j - i)
    return best / len(ev)


def profile(store: GraphStore, mid: str) -> dict[str, Any]:
    """给一条帖子出一份完整画像：参与账号的特征分布 + 时间线曲线。"""
    post = store.posts.get(mid)
    if not post:
        return {}
    repost_events = [e.ts for e in store.edges if e.kind == "repost" and e.mid == mid]
    accts = [store.accounts[u] for u in post.reposters if u in store.accounts]
    cvs = [c for c in (cadence_cv(a.posts) for a in accts) if c is not None]
    uni = [u for u in (text_uniformity(a.texts) for a in accts) if u is not None]
    rr = [a.repost_ratio for a in accts if a.n]
    ur = [a.urank for a in accts if a.urank]

    def q(arr: list[float], p: float) -> float | None:
        if not arr:
            return None
        s = sorted(arr)
        return round(s[min(len(s) - 1, int(p * len(s)))], 3)

    return {
        "mid": mid,
        "author": post.author,
        "spread": post.spread,
        "reposters": len(post.reposters),
        "accounts_fetched": len(accts),
        "cadence_cv": {"n": len(cvs), "p25": q(cvs, .25), "median": q(cvs, .5),
                       "p75": q(cvs, .75),
                       "lt_1.7": round(sum(1 for c in cvs if c < 1.7) / len(cvs), 3) if cvs else None,
                       "lt_1.3": round(sum(1 for c in cvs if c < 1.3) / len(cvs), 3) if cvs else None},
        "text_uniformity": {"n": len(uni), "median": q(uni, .5),
                            "ge_0.5": round(sum(1 for u in uni if u >= 0.5) / len(uni), 3) if uni else None},
        "repost_ratio": {"n": len(rr), "median": q(rr, .5),
                         "eq_1.0": round(sum(1 for r in rr if r >= 0.99) / len(rr), 3) if rr else None},
        "urank": {"n": len(ur), "median": q(ur, .5),
                  "distinct": len(set(ur))},
        "burst": {"ratio_300s": round(burst_ratio(repost_events) or 0, 3),
                  "curve": burst_curve(repost_events, 300.0)},
        "shared_history": store.accounts_sharing(3)[:10],
    }


def report(p: dict[str, Any]) -> str:
    """一行一段的可读摘要。措辞全是描述，没有「疑似水军」。"""
    if not p:
        return "无数据"
    L = [f"帖子 {p['mid']} @{p['author']}  传播量 {p['spread']}  转发者 {p['reposters']} "
         f"（抓到 {p['accounts_fetched']} 个账号的时间线）"]
    c = p["cadence_cv"]
    if c["n"]:
        L.append(f"  账号级节奏 CV：中位 {c['median']}（p25 {c['p25']} / p75 {c['p75']}）"
                 f"｜<1.7 占 {c['lt_1.7']:.0%}   <1.3 占 {c['lt_1.3']:.0%}")
    t = p["text_uniformity"]
    if t["n"]:
        L.append(f"  文案自重复度：中位 {t['median']}｜≥50% 的账号占 {t['ge_0.5']:.0%}")
    r = p["repost_ratio"]
    if r["n"]:
        L.append(f"  纯转发占比：中位 {r['median']}｜timeline 全是转发的账号占 {r['eq_1.0']:.0%}")
    u = p["urank"]
    if u["n"]:
        L.append(f"  urank：中位 {u['median']}｜{u['distinct']} 个不同取值")
    b = p["burst"]
    L.append(f"  5 分钟窗口最密处占 {b['ratio_300s']:.0%}｜曲线 {len(b['curve'])} 个桶")
    if p["shared_history"]:
        L.append(f"  共同转发 ≥3 次的账号对：{len(p['shared_history'])} 对"
                 f"（最多 {p['shared_history'][0][2]} 次）")
    return "\n".join(L)


def timeline_text(post: PostNode, store: GraphStore, limit: int = 30) -> str:
    """转发明细表（时间 + 账号 + urank），给人看传播走势。"""
    ev = sorted((e for e in store.edges if e.kind == "repost" and e.mid == post.mid),
                key=lambda e: e.ts)
    if not ev:
        return "（无转发记录）"
    t0 = ev[0].ts
    lines = [f"{'相对时间':>10}  {'账号':<18}{'urank':>6}{'粉丝':>9}"]
    for e in ev[:limit]:
        a = store.accounts.get(e.src)
        name = (a.name if a else "")[:16]
        lines.append(f"+{(e.ts - t0)/60:>8.1f}分  {name:<18}"
                     f"{(a.urank if a else 0):>6}{(a.followers if a else 0):>9}")
    if len(ev) > limit:
        lines.append(f"... 还有 {len(ev) - limit} 条")
    return "\n".join(lines)
