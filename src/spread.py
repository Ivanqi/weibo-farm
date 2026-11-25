"""转发链特征采集 —— 只记录，不判定。

为什么只记录不判定，见本文件最后「为什么没有阈值」那一节。简单说：
四个水军特征（注册时间集中度 / 历史互动 / 间隔规律性 / 文案一致）里，
能在微博上量到三个，但**一个正例样本都没有**，所以任何阈值都是猜的。

这个模块的作用是把特征**先攒起来**，等有标注样本再定阈值。

数据来源：`GET /api/statuses/repostTimeline?id=MID&page=N`（实测可用，
返回原始转发事件，`created_at` 精确到秒，带 `user` 完整对象）。

为什么不用搜索结果：`scripts/probe_astroturf_features.py` 实测，85 条去重样本里
最大同文案组只有 2 条、间隔 1 小时 37 分——搜索被反作弊洗过，能被搜到的都是有
正常传播路径的内容。**在搜索流里观测水军，样本本身就是有偏的。**

实测三案的转发链（`scripts/probe_repost_chain.py`）：

| 案子 | 转发数 | 抓取 | 间隔变异系数 | <=5 秒 | 整 5 秒 | 纯「转发微博」 |
|---|---|---|---|---|---|---|
| 袁成杰失信 | 25 | 35 | 1.40 | 9% | 26% | 53% |
| 王子璇预制 | 132 | 35 | 3.15 | 3% | 26% | 31% |
| 九寨沟插队 | 479 | 34 | 1.89 | 3% | 21% | 42% |

自然传播的变异系数 1.4~3.15，整 5 秒占比 21~26%（随机约 20%）。
三个案子的账号特征也几乎没有差别：粉丝中位数 235 / 76 / 68，
<100 粉丝的占 10/35、20/35、20/33 —— **这正是微博上参与热点转发的人群常态，
不是水军特征**。
"""
from __future__ import annotations

import statistics
import time
from dataclasses import dataclass, field
from typing import Any

from .client import WeiboClient
from .rumor import parse_count, strip_topics
from .session import M_WEIBO


def _ts(s: str) -> float:
    try:
        return time.mktime(time.strptime(s, "%a %b %d %H:%M:%S %z %Y"))
    except Exception:  # noqa: BLE001
        return 0.0


@dataclass
class RepostEvent:
    """一次转发。"""
    ts: float
    when: str
    uid: str
    name: str
    text: str            # 转发语（"转发微博" = 没写字）
    statuses: int = 0    # 该用户发过多少条微博
    followers: int = 0
    follow: int = 0
    urank: int = 0
    verified_type: int = -1

    @property
    def is_bare(self) -> bool:
        """纯转发，没写任何评论。"""
        return not self.text or self.text.strip() in ("转发微博", "Repost", "转发")


@dataclass
class SpreadFeatures:
    """一条帖子的转发链特征。全部是「量」，不含任何判定。"""
    mid: str = ""
    n: int = 0
    span_minutes: float = 0.0
    gap_mean: float = 0.0
    gap_sd: float = 0.0
    gap_cv: float = 0.0          # 变异系数 = sd/mean
    tight_5s: float = 0.0        # 间隔 <=5 秒的占比
    round5_ratio: float = 0.0    # 时间戳落在整 5 秒的占比（随机约 20%）
    bare_ratio: float = 0.0      # 纯「转发微博」占比
    text_kinds: int = 0          # 转发语去重后几种
    statuses_median: float = 0.0
    followers_median: float = 0.0
    low_follower: float = 0.0    # 粉丝 <100 的占比
    low_statuses: float = 0.0    # 微博数 <100 的占比
    verified_ratio: float = 0.0  # 有认证的占比
    events: list[RepostEvent] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        d = {k: v for k, v in self.__dict__.items() if k != "events"}
        return d


def fetch(client: WeiboClient, mid: str, pages: int = 3,
          pace: float = 1.2, log=print) -> list[RepostEvent]:
    """拉一条帖子的转发列表。"""
    out: list[RepostEvent] = []
    for page in range(1, max(1, pages) + 1):
        try:
            j = client.s.get_json(
                f"{M_WEIBO}/api/statuses/repostTimeline",
                params={"id": mid, "page": page},
                referer=f"{M_WEIBO}/detail/{mid}",
            )
        except Exception as e:  # noqa: BLE001
            log(f"  转发 p{page} 失败 {type(e).__name__}")
            break
        rows = ((j.get("data") or {}).get("data") or [])
        if not rows:
            break
        for r in rows:
            u = r.get("user") or {}
            created = r.get("created_at") or ""
            out.append(RepostEvent(
                ts=_ts(created),
                when=created[4:25] if created else "",
                uid=str(u.get("id") or ""),
                name=u.get("screen_name") or "",
                text=strip_topics(WeiboClient.strip_html(r.get("text") or "")),
                statuses=u.get("statuses_count") or 0,
                followers=parse_count(u.get("followers_count")),
                follow=u.get("follow_count") or 0,
                urank=u.get("urank") or 0,
                verified_type=u.get("verified_type", -1),
            ))
        time.sleep(pace)
    return [e for e in out if e.ts > 0]


def features(mid: str, events: list[RepostEvent]) -> SpreadFeatures:
    """把转发事件算成特征。不做任何判断。"""
    f = SpreadFeatures(mid=mid, n=len(events))
    if not events:
        return f
    ev = sorted(events, key=lambda e: e.ts)
    f.events = ev
    f.span_minutes = (ev[-1].ts - ev[0].ts) / 60

    gaps = [b.ts - a.ts for a, b in zip(ev, ev[1:])]
    if gaps:
        f.gap_mean = statistics.mean(gaps)
        f.gap_sd = statistics.pstdev(gaps)
        f.gap_cv = f.gap_sd / f.gap_mean if f.gap_mean else 0.0
        f.tight_5s = sum(1 for g in gaps if g <= 5) / len(gaps)

    secs = [int(e.ts % 60) for e in ev]
    f.round5_ratio = sum(1 for s in secs if s % 5 == 0) / len(secs)
    f.bare_ratio = sum(1 for e in ev if e.is_bare) / len(ev)
    f.text_kinds = len({e.text for e in ev if e.text})

    st = [e.statuses for e in ev]
    fo = [e.followers for e in ev]
    f.statuses_median = statistics.median(st) if st else 0
    f.followers_median = statistics.median(fo) if fo else 0
    f.low_follower = sum(1 for v in fo if v < 100) / len(fo) if fo else 0.0
    f.low_statuses = sum(1 for v in st if v < 100) / len(st) if st else 0.0
    f.verified_ratio = sum(1 for e in ev if e.verified_type in (0, 1, 2, 3)) / len(ev)
    return f


def report(f: SpreadFeatures) -> str:
    """一行摘要。注意措辞：全部是描述，没有「疑似水军」这种话。"""
    if not f.n:
        return "转发链无可读事件"
    return (
        f"转发 {f.n} 条 / 跨度 {f.span_minutes:.0f} 分钟｜"
        f"间隔均值 {f.gap_mean:.0f}s 变异系数 {f.gap_cv:.2f} "
        f"（<=5s {f.tight_5s:.0%}）｜"
        f"整5秒 {f.round5_ratio:.0%}｜纯转发 {f.bare_ratio:.0%}（{f.text_kinds} 种转发语）｜"
        f"粉丝中位 {f.followers_median:.0f}（<100 占 {f.low_follower:.0%}）｜"
        f"微博数中位 {f.statuses_median:.0f}｜认证 {f.verified_ratio:.0%}"
    )


# ── 为什么没有阈值 ──────────────────────────────────────────────────────
#
# 用户 m04017 提的四个特征，实测情况：
#
# 1. **账号注册时间集中度** —— 拿不到。微博 `user` 对象里没有 `created_at`
#    （实测字段见 scripts/probe_astroturf_features.py 的 docstring）。
#    代理指标 `statuses_count` / `followers` 实测三个案子几乎一样：
#    粉丝中位 235 / 76 / 68，<100 粉丝的占 29% / 57% / 61%。
#    微博上参与热点转发的本来就是小号多，区分不出来。
#
# 2. **间隔规律性** —— 能量，但没有对照。三个案子变异系数 1.40 / 3.15 / 1.89，
#    整 5 秒占比 26% / 26% / 21%（随机 20%）。如果「机器调度 cv < 0.3」这个
#    预设成立，那三个案子都不是机器调度；**但我没有一条确认是刷量的转发链
#    拿来验证这个预设**。而且现实里的刷量脚本普遍带随机延迟，cv 未必低。
#
# 3. **文案错字一致性** —— 等价于文案指纹，already 由 `detail_sync` 的
#    `overlap_ratio` 覆盖。另外实测纯「转发微博」占比 53% / 31% / 42%，
#    三案差别不大。
#
# 4. **历史互动关系** —— 要抓每个账号的互动史（谁转过谁、谁回复过谁），
#    成本是 O(账号数 × 每号页数)，而且需要图结构存储。本轮没做。
#
# 共同的问题：**一个水军正例样本都没有。** 这和「没有谣言 ground truth 所以
# 测不出召回率」是同一个问题——没有正例，阈值只能猜，猜出来的数字看起来
# 精确，实际没有任何依据。
#
# 所以这个模块的定位是**采集器**：把特征记下来，等有标注样本或等到真实的
# 刷量案例，再回头定阈值。在那之前，`coordinated_push` 信号维持「口号型 +
# 多重文本重叠」这个纯文本判据，不引入时间/账号特征。
