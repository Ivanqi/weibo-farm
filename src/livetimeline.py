"""评论时间序列：L3 里唯一还需要「现场拉数据」的那一块。

## 为什么单独成模块

`src/rumor.py` 的 L3 是 `hourly()` / `burst()` —— 它们按**帖子**的时间聚合，
数据来自搜索结果的 `created_at`，不需要额外请求。

而 kidyovr（2021）那个判据要的是**评论**的分钟级密度：

    正常新闻的评论量随时间**指数递减**；
    被水军冲击的会**维持高位**（不衰减）或**线性下降**（分批投放）。

这个和 `src/replies.py` 不是一回事 —— 那个看的是「评论在说什么」（立场），
这个看的是「评论什么时候来的」（节奏）。

## 数据从哪来

`WeiboClient.comments_web()`，见那个方法的 docstring。**之前一直用的移动端
`comments/flow` 已经翻不动了**，8 页拿 4 条；网页端带 `flow=1` 8 页拿 635 条。

## 判据怎么算

1. 拉 N 页评论 → 每条有 `created_at`（精确到秒）
2. 按分钟分桶 → 每分钟条数
3. 对 `(分钟序号, 条数)` 做**对数线性回归**，取斜率
   - 真的指数衰减：`count = a·e^(-kt)` → `ln(count) = ln(a) - kt`，斜率 = `-k < 0`
   - 维持高位或线性下降：`ln(count)` 对 `t` 的斜率接近 0 甚至为正
4. 加一个「后半段占比」当第二证据：如果一半以上的评论落在时间窗后 50%，
   那说明不是「一上来就炸然后冷下去」，而是「一直有人在来」

## 阈值从哪来

`DECAY_MIN = -0.02` 是**每分钟对数斜率**。折算成「每 10 分钟衰减多少」：

    -0.02/min → 每 10 分钟 ×e^(-0.2) = ×0.82 → 每小时 ×0.30

也就是说低于 -0.02 的帖子，一小时后评论速度掉到 30%。真人围观就是这个形状。

**没有正样本可校准**（`normal/` 里没有评论数据），所以这两个阈值是
「文献给的形状 + 实测到的量级」定的，不是拟合出来的。docstring 里写清楚，
免得以后被当成有监督结果引用。

用法：
    python -m scripts.probe_comment_series --mid MID --pages 12
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from src import safe

CST = timezone(timedelta(hours=8))

# 至少多少条评论才算得出一条序列
MIN_N = 30
# 至少多少个**非空**桶 —— 44 条摊在 22 小时里，1 分钟桶只有 1 个非空，斜率无意义
MIN_BUCKETS = 8
# 每分钟对数斜率高于这个值 = 没在衰减
DECAY_MIN = -0.02
# 后半段占比高于这个值 = 评论一直有人来
LATE_HIGH = 0.55
# 只回归前 N 个桶（太靠后的长尾会把斜率拉平）
FIT_WINDOW = 40
# 判据只看发帖后多少分钟。kidyovr 那篇的「指数衰减」说的是新闻发布后的头几小时，
# 不是「10 万条评论的大帖也该衰减」—— 那个窗口里热帖本来就一直有人来。
WINDOW_MIN = 360

RE_TZ = re.compile(r"\+(\d{4})")


def bucket_width(span_min: float) -> int:
    """按跨度自动选桶宽（分钟）。目标是切出 20~60 个桶。

    第一版固定 1 分钟桶，踩的坑：

        mid 5361248041435663 · 44 条 / 1356 分钟
        前 12 分钟 [13,0,0,0,0,0,0,0,0,0,0,0]

    13 条全在第 0 分钟，后面 227 分钟全是 0。`ln(0+1) = 0`，整段是平的，
    斜率算出来 -0.001，判据报「未衰减」——**这是错的**。44 条摊在 22 小时里，
    根本没有「每分钟密度」这个量，不是「维持高位」。

    换成自适应桶宽之后，同一条帖切成 30 分钟桶，非空桶有 14 个，斜率才有意义。
    """
    if span_min <= 120:
        return 1
    if span_min <= 720:
        return 5
    if span_min <= 2880:
        return 30
    return 60


def parse_time(s: str) -> float:
    """`"Thu Nov 13 10:00:00 +0800 2025"` → epoch 秒。失败返回 0。

    这个格式和 `created_at` 那三个 header 里的完全一样（`%a %b %d %H:%M:%S %z %Y`），
    但**时区在中间**，`strptime("%a %b %d %H:%M:%S %z %Y")` 能吃。
    """
    s = (s or "").strip()
    if not s:
        return 0.0
    for fmt in ("%a %b %d %H:%M:%S %z %Y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(s, fmt).timestamp()
        except ValueError as e:
            safe.skip(__file__, e)
            continue
    return 0.0


@dataclass
class Comment:
    cid: str
    uid: str
    ts: float
    text: str = ""
    likes: int = 0


@dataclass
class Series:
    mid: str
    total_claim: int = 0        # 帖子上写的评论数
    n: int = 0                  # 实际拉到几条
    span_min: float = 0.0       # 首条到最后一条的分钟数
    bucket_min: int = 1         # 每个桶多少分钟
    per_min: list[int] = field(default_factory=list)
    slope: float = 0.0          # 对数线性斜率（每桶）
    late_share: float = 0.0     # 后半段占比
    peak_min: int = 0           # 峰值在第几个桶
    first_ts: float = 0.0
    origin_ts: float = 0.0      # 序列起点（发帖时间，或最早一条评论）
    windowed: bool = False      # 是否按发帖时间截了窗口
    error: str = ""

    @property
    def coverage(self) -> float:
        return (self.n / self.total_claim) if self.total_claim else 0.0

    @property
    def nonempty(self) -> int:
        return sum(1 for x in self.per_min if x > 0)

    @property
    def enough(self) -> bool:
        """够不够算。

        **两个条件都要**：总条数 >= MIN_N，且非空桶 >= MIN_BUCKETS。

        只看总数会放过「44 条全挤在第 1 分钟」这种形状 —— 那条帖的斜率是 0，
        但这不是「维持高位」，是「没数据」。
        """
        return self.n >= MIN_N and self.nonempty >= MIN_BUCKETS

    @property
    def flat(self) -> bool:
        """没在衰减 —— 这才是可疑的形状。"""
        return self.enough and self.slope > DECAY_MIN

    @property
    def late(self) -> bool:
        return self.enough and self.late_share >= LATE_HIGH

    @property
    def suspicious(self) -> bool:
        return self.enough and (self.flat or self.late)

    def headline(self) -> str:
        if self.error:
            return f"评论序列取不到：{self.error}"
        if not self.enough:
            why = (f"{self.n} 条" if self.n < MIN_N
                   else f"只有 {self.nonempty} 个非空时段")
            return (f"评论序列太短：{why}（跨度 {self.span_min:.0f} 分钟），"
                    f"算不出节奏，不下结论")
        shape = "未衰减" if self.flat else "指数衰减"
        tail = "，后段仍在来" if self.late else ""
        return (f"评论节奏：{self.n} 条 / {self.span_min:.0f} 分钟 / "
                f"{len(self.per_min)} 个 {self.bucket_min} 分钟段，"
                f"{shape}（斜率 {self.slope:+.3f}/{self.bucket_min}分）{tail}"
                f"（帖上写 {self.total_claim:,} 条，采到 {self.coverage:.1%}）")

    def detail(self) -> str:
        if not self.per_min:
            return self.headline()
        peak = max(self.per_min)
        head = self.per_min[:12]
        return (self.headline() + f"；峰值 {peak} 条在第 {self.peak_min} 段"
                f"；前 12 段 {' '.join(str(x) for x in head)}")


def series(mid: str, comments: list[Comment], total_claim: int = 0,
           width: int = 0, posted_at: float = 0.0) -> Series:
    """把评论列表算成时间序列。

    ## `posted_at` 为什么重要

    不给 `posted_at` 时，起点是「抓到的最早一条评论」。对 44 条评论的帖无所谓，
    但对大帖会**直接判错**。实测：

        mid 5362370458419208（total=104,807）
        461 条 / 396 分钟 → 未衰减（斜率 -0.004/5分），峰值在第 49 段

    这条帖有 10 万条评论，**它本来就不会衰减** —— 热度持续几天是正常的。
    判据是「新闻类帖子在发布后几个小时内评论应该指数递减」，不是「所有帖都该递减」。

    所以：给了 `posted_at` 就只取 `[posted_at, posted_at + WINDOW_MIN]` 这一段，
    超出的丢掉。不给就退回「以最早评论为起点」并在 `Series.windowed` 里标 False，
    让调用方知道这条结论的窗口是猜的。
    """
    s = Series(mid=mid, total_claim=total_claim)
    ts = sorted(c.ts for c in comments if c.ts > 0)

    if posted_at > 0:
        lo = posted_at
        hi = posted_at + WINDOW_MIN * 60
        ts = [t for t in ts if lo <= t <= hi]
        s.windowed = True
        s.origin_ts = posted_at
    else:
        s.origin_ts = ts[0] if ts else 0.0
        s.windowed = False

    s.n = len(ts)
    if s.n < 2:
        s.error = "有效时间戳不足 2 条"
        return s

    s.first_ts = ts[0]
    s.span_min = (ts[-1] - s.origin_ts) / 60.0
    s.bucket_min = width or bucket_width(max(s.span_min, 1.0))
    nb = int(max(s.span_min, 0) // s.bucket_min) + 1
    buckets = [0] * max(nb, 1)
    for t in ts:
        i = int((t - s.origin_ts) // 60 // s.bucket_min)
        if 0 <= i < len(buckets):
            buckets[i] += 1
    s.per_min = buckets
    s.peak_min = buckets.index(max(buckets)) if buckets else 0

    half = len(buckets) // 2
    if half:
        s.late_share = sum(buckets[half:]) / max(sum(buckets), 1)

    s.slope = _log_slope(buckets)
    return s


def _log_slope(counts: list[int]) -> float:
    """对 `ln(count+1)` 与桶序号做最小二乘，返回**每桶**的斜率。

    `+1` 让 0 条的那些桶不变成 `-inf`。代价是零值多的序列斜率被拉平 ——
    所以 `enough` 要求非空桶 >= 8，且只回归前 `FIT_WINDOW` 个桶。
    """
    n = min(len(counts), FIT_WINDOW)
    if n < 5:
        return 0.0
    xs = list(range(n))
    ys = [math.log(counts[i] + 1) for i in xs]
    mx = sum(xs) / n
    my = sum(ys) / n
    num = sum((xs[i] - mx) * (ys[i] - my) for i in range(n))
    den = sum((xs[i] - mx) ** 2 for i in range(n))
    return (num / den) if den else 0.0


def pull(client, mid: str, pages: int = 12, sleep: float = 2.0,
         log=None) -> tuple[list[Comment], int]:
    """翻页拉评论。返回 `(评论列表, 帖子上写的总数)`。

    **每页睡 `sleep` 秒**。网页端 2 秒稳，1 秒开始出现间歇性 403。
    """
    import time as _t

    out: list[Comment] = []
    seen: set[str] = set()
    max_id = "0"
    total = 0
    for pg in range(1, pages + 1):
        try:
            j = client.comments_web(mid, max_id=max_id)
        except Exception as e:  # noqa: BLE001
            if log:
                log(f"  评论 p{pg} 失败：{type(e).__name__}: {e}")
            break
        rows = j.get("data") or []
        total = int(j.get("total_number") or total)
        added = 0
        for r in rows:
            cid = str(r.get("id") or "")
            if not cid or cid in seen:
                continue
            seen.add(cid)
            ts = parse_time(r.get("created_at") or "")
            u = r.get("user") or {}
            out.append(Comment(
                cid=cid, uid=str(u.get("id") or ""), ts=ts,
                text=(r.get("text") or "")[:200],
                likes=int(r.get("like_counts") or 0),
            ))
            added += 1
        nxt = str(j.get("max_id") or "")
        if log:
            log(f"  评论 p{pg}: {len(rows)} 条（新 {added}）累计 {len(out)} / {total}")
        if not rows or not nxt or nxt == max_id or nxt == "0":
            break
        max_id = nxt
        _t.sleep(sleep)
    return out, total


def note(s: Series) -> str:
    """一行结论。只在可疑时返回非空 —— 正常衰减不报。"""
    if not s.suspicious:
        return ""
    bits = []
    if s.flat:
        bits.append(f"评论未随时间衰减（斜率 {s.slope:+.3f}/{s.bucket_min}分）")
    if s.late:
        bits.append(f"过半评论在后段（{s.late_share:.0%}）")
    if s.peak_min > 5:
        bits.append(f"峰值出现在第 {s.peak_min} 段")
    return ("评论节奏异常：" + "、".join(bits)
            + f"；{s.n} 条 / {s.span_min:.0f} 分钟，采到 {s.coverage:.1%}")
