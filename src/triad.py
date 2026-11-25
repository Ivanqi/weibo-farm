"""三人组：两个互不相干的号，同时 @ 同一个人，说法还一样。

这是用户在 m09256 提的形状 —— 拆开是三件事：

    A、B 几乎不互动        我们拿不到（关注关系单向、拉黑没接口）
    A、B 都同时 @ C         能测。`@昵称` 就在正文里
    用词高度一致            能测。`detail_sync` 已经在比 4-gram 重叠

前两条拿不到，但第三条和第 1.5 条能拼出一个**不依赖关系图**的形状：

    同一批帖里，两个不同作者 @ 了同一个人，正文 4-gram 重叠 >= 0.40

为什么这比 `detail_sync` 强：`detail_sync` 比的是「同一批帖互相像」，
不分「像」的原因；这里多了一维 —— **像的同时还指向同一个人**。
粉丝团集体 @ 明星也满足「都 @ 同一个人」，但粉丝文案各写各的（
`data/corpus` 实测 944 个号里同话题 4-gram 重叠中位 0.0000），不会同时满足第二条。

反过来说，这条判据的**假阳性来源**是「格式化转发」：`//@某人:` 的接力、
抽奖接龙（`@1 @2 @3`）、超话签到。三条都要挡：

    ① C 被 @ 的次数 >= C_MAX_MENTION（20）→ 大 V，人人都 @，不算
    ② 正文以 `//@` 开头且 `@` 在开头 40 字内 → 转发接力，不算
    ③ 剥完话题/链接/`@` 后长度 < MIN_LEN（8）→ 没内容，不算

用法：
    python -m scripts.probe_triad --source data/corpus/posts.jsonl
    python -m scripts.probe_triad --source data/zyj/posts.jsonl
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Iterable

RE_AT = re.compile(r"@([\u4e00-\u9fa5A-Za-z0-9_\-\.]{1,20})")
RE_NOTNAME = re.compile(r"^(网页链接|微博视频|话题|超话|所有人|全体成员|我没有|他|她)$")
RE_TAG = re.compile(r"#[^#\n]{2,40}#")
RE_URL = re.compile(r"https?://\S+")

# C 被 @ 超过这么多次就当大 V，人人都 @ 他，说明不了协同
C_MAX_MENTION = 20
# 两个号的 4-gram 重叠门槛，和 `early._heavy_overlap` 用同一个数
MIN_OVERLAP = 0.40
# 剥干净之后至少这么长才算「有正文」
MIN_LEN = 8
# 正文前 40 字里出现 `@` 且以 `//@` 开头 → 转发接力
RE_CHAIN_HEAD = re.compile(r"^\s*//\s*@")

# 和 `early.NG_STOP` 同一套功能词，去掉后剩下的才是内容
NG_STOP = frozenset({
    "微博", "网友", "这个", "已经", "真的", "我们", "他们", "自己", "转发",
    "表示", "认为", "觉得", "现在", "还是", "但是", "所以", "因为", "如果",
})


def clean(text: str) -> str:
    """剥 HTML、话题、链接、`@`、非汉字，只留内容。

    第一步必须是剥 HTML 标签：`client.search` 的 `text` 字段是原始 HTML，
    `@昵称` 在 `<a href="...extparam=...">@昵称</a>` 里，`#话题#` 在
    `<a href="...containerid=...">#话题#</a>` 里。不先剥标签，
    `RE_URL` 会把 `href` 的网址剥掉、留下 `">@昵称</a>` 这堆残渣，
    最后 `[^\u4e00-\u9fa5]` 全删光 —— `clean()` 返回空串，
    `grams()` 返回空集，`overlap()` 却因为「两边都空」之外的路径算出 100%。
    """
    s = re.sub(r"<[^>]+>", "", text or "")
    s = RE_URL.sub("", s)
    s = RE_TAG.sub("", s)
    s = RE_AT.sub("", s)
    return re.sub(r"[^\u4e00-\u9fa5]", "", s)


def grams(text: str, n: int = 4) -> frozenset[str]:
    s = clean(text)
    if len(s) < n:
        return frozenset()
    return frozenset(s[i:i + n] for i in range(len(s) - n + 1)) - NG_STOP


def overlap(a: str, b: str) -> float:
    """对称 4-gram 重叠：|A∩B| / min(|A|,|B|)。

    用 min 不用并集 —— 一长一短两句话里短句整个被长句包含，这才是
    「同一份稿子的长短版」，Jaccard 会把这种情形压到 0.2 以下。
    """
    ga, gb = grams(a), grams(b)
    if not ga or not gb:
        return 0.0
    return len(ga & gb) / min(len(ga), len(gb))


def ats_of(text: str) -> list[str]:
    out = []
    for nm in RE_AT.findall(text or ""):
        if RE_NOTNAME.match(nm):
            continue
        out.append(nm)
    return out


def is_chain(text: str) -> bool:
    """`//@某人:` 开头的转发接力。

    ⚠️ 必须先剥 HTML 和 URL 再判 `//`：`href="https://m.weibo.cn/..."` 里有 `//`，
    正文里的 `网页链接 https://t.cn/xxx` 也有。第一版没剥，导致**所有带链接的帖
    都被当成转发链丢掉**，`test_scan_hits` 直接断言失败。
    """
    s = re.sub(r"<[^>]+>", "", text or "")
    s = RE_URL.sub("", s)
    if RE_CHAIN_HEAD.match(s):
        return True
    return "//@" in s[:40]


@dataclass
class Triad:
    a: str
    b: str
    c: str
    overlap: float
    a_text: str
    b_text: str
    a_ts: float = 0.0
    b_ts: float = 0.0

    @property
    def a_body(self) -> str:
        """剥干净后的正文。报告里必须用这个 —— 原始 text 前 200 字可能全是
        `<a href="...containerid=...">` 的 URL 编码，截断后看不出内容。"""
        return clean(self.a_text)

    @property
    def b_body(self) -> str:
        return clean(self.b_text)

    @property
    def gap_h(self) -> float:
        # 用 `is None` 判空不是 `not ts` —— epoch 0 是合法时间戳，
        # `not 0` 为真会让「A 发在 1970-01-01」的间隔恒返回 0。
        if self.a_ts is None or self.b_ts is None:
            return 0.0
        if not self.a_ts or not self.b_ts:
            return 0.0
        return abs(self.a_ts - self.b_ts) / 3600.0

    def headline(self) -> str:
        return (f"{self.a} ↔ {self.b} 同时 @ {self.c}，正文重叠 "
                f"{self.overlap:.0%}，间隔 {self.gap_h:.1f}h")

    def pair_key(self) -> tuple[str, str]:
        return (self.a, self.b) if self.a < self.b else (self.b, self.a)


@dataclass
class ScanResult:
    triads: list[Triad] = field(default_factory=list)
    n_posts: int = 0
    n_authors: int = 0
    n_c: int = 0            # 被 ≥2 个号 @ 的 C 有多少个
    n_org: int = 0          # 被剔掉的机构号
    dropped_chain: int = 0
    dropped_popular: int = 0
    dropped_short: int = 0


def scan(posts: Iterable[tuple[str, str, float]],
         min_overlap: float = MIN_OVERLAP,
         c_max: int = C_MAX_MENTION,
         min_len: int = MIN_LEN,
         verified: dict[str, int] | None = None,
         drop_org: bool = True) -> ScanResult:
    """posts: [(uid, text, ts)]。

    verified: {uid: verified_type}。给了就按 `drop_org` 剔机构号（1 政府 / 2 企业 / 3 媒体）。

    为什么默认剔：实测最大的三人组连通块是 9 个**媒体号**（宁波晚报、四川观察的
    四个子号、四川电视台、今视频、三亚第一民生、龙头视野），共享 8 个 @ 目标
    且正文逐字相同 —— 那是新华社通稿被各地台转载，不是协同造谣。
    这条判据不剔机构号的话，100% 命中的全是通稿。

    返回的 triads 按 overlap 降序。
    """
    res = ScanResult()
    by_c: dict[str, list[tuple[str, str, float]]] = defaultdict(list)
    c_count: Counter = Counter()
    authors = set()

    org = set()
    if verified and drop_org:
        org = {u for u, vt in verified.items() if vt in (1, 2, 3)}

    for uid, text, ts in posts:
        res.n_posts += 1
        authors.add(str(uid))
        if str(uid) in org:
            continue
        if is_chain(text):
            res.dropped_chain += 1
            continue
        body = clean(text)
        if len(body) < min_len:
            res.dropped_short += 1
            continue
        for c in dict.fromkeys(ats_of(text)):        # 去重保序
            c_count[c] += 1
            by_c[c].append((str(uid), text, float(ts or 0)))

    res.n_authors = len(authors)
    popular = {c for c, n in c_count.items() if n >= c_max}
    res.n_c = sum(1 for c, n in c_count.items() if 2 <= n < c_max)
    res.n_org = len(org & authors)

    for c, items in by_c.items():
        if c in popular:
            res.dropped_popular += len(items)
            continue
        if len(items) < 2:
            continue
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                ua, ta, tsa = items[i]
                ub, tb, tsb = items[j]
                if ua == ub:                       # 同一个号自己重复，走 detail_sync
                    continue
                ov = overlap(ta, tb)
                if ov >= min_overlap:
                    res.triads.append(Triad(ua, ub, c, ov, ta, tb, tsa, tsb))

    res.triads.sort(key=lambda x: -x.overlap)
    return res


def report(res: ScanResult, limit: int = 12) -> str:
    lines = [
        f"帖 {res.n_posts:,} · 作者 {res.n_authors:,} · "
        f"被 ≥2 号 @ 的 C {res.n_c:,} · 剔机构号 {res.n_org:,}",
        f"丢：转发接力 {res.dropped_chain:,} · 太短 {res.dropped_short:,} · "
        f"大 V 命中 {res.dropped_popular:,}",
        f"三人组 {len(res.triads):,} 条",
    ]
    # 按 (A,B) 对聚合：一对号刷 10 个 C 不该占 10 行
    pair: dict[tuple[str, str], list[Triad]] = {}
    for t in res.triads:
        pair.setdefault(t.pair_key(), []).append(t)
    lines.append(f"唯一 (A,B) 对 {len(pair):,}")
    for k, ts in sorted(pair.items(), key=lambda x: -len(x[1]))[:limit]:
        cs = [t.c for t in ts]
        lines.append(f"  {k[0]} ↔ {k[1]}  共享 {len(ts)} 个 C：{cs[:5]}")
        lines.append(f"    A: {ts[0].a_body[:100]}")
        lines.append(f"    B: {ts[0].b_body[:100]}")
    return "\n".join(lines)
