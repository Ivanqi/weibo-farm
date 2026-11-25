"""单人连转：一个人在一分钟内转了多少条不同帖

为什么换这条路：

前面 11 个信号全部死在「观测深度」或「粉丝团与买量团伙同构」上。
原因是它们都在问「**这一群人**是不是一伙」。而抓到的样本只有 23 个人（0.018%），
问「一群人」永远不够。

这条只问「**一个人**机器不机器」——一个人就够了，不需要对照样本。

实测（1019 个号 / 676,104 条转发）：
    60 秒内连转 >=  3 条：362 个号（41.0%）  ← 刷时间线本来就连着转，正常
    60 秒内连转 >=  5 条：162 个号（18.3%）
    60 秒内连转 >= 10 条： 29 个号（ 3.3%）  ← 从这里开始异常
    60 秒内连转 >= 20 条：  3 个号（ 0.3%）

单独用「连转」会命中机构批量导入（灞桥区法院 10 秒间隔、山西卫视、海城发布），
所以必须叠加「零互动」：机器发的东西没人理。

    连转 >=10 且 零互动 >80% 且 非机构认证 → 7 个号（0.69%）
      2322616045 爱搞事视频          连转 20 · 间隔中位  7s · 零互动 92.2%
      7485072515 TMTYN             连转 15 · 间隔中位 39s · 零互动 96.8%
      1893590832 yangjimmy         连转 13 · 间隔中位 30s · 零互动 89.5%
      7659597238 琦辉的白天           连转 11 · 间隔中位  8s · 零互动 82.7%
      7438380496 用户7438380496      连转 10 · 间隔中位  7s · 零互动 82.8%
      2280129202 王一博的小美人        连转 12 · 间隔中位 775s · 零互动 83.5%  ← 粉头，间隔不像机器
      7444812336 冲浪时不慎撞到神明…     连转 10 · 间隔中位 3582s · 零互动 92.3%  ← 同上

前五个是硬的，后两个是「互动少但节奏正常」——所以阈值卡在连转 + 间隔两条一起看。
"""

from __future__ import annotations

import statistics as st
from dataclasses import dataclass

BURST_SEC = 60.0        # 窗口
BURST_MIN = 10          # 窗口内至少几条
GAP_FAST = 120.0        # 间隔中位低于这个才算「快」
ZERO_INTER = 0.80       # 零互动占比
ORG_TYPES = {"1", "2", "3", "7"}   # 政府 / 企业 / 媒体 / 官方


def chain(ts: list[float], window: float = BURST_SEC) -> int:
    """最长的一个 window 秒窗口里塞了多少条"""
    if not ts:
        return 0
    s = sorted(ts)
    best = 1
    j = 0
    for i in range(len(s)):
        if j < i:
            j = i
        while j + 1 < len(s) and s[j + 1] - s[i] <= window:
            j += 1
        best = max(best, j - i + 1)
    return best


def gap_median(ts: list[float]) -> float:
    if len(ts) < 2:
        return 0.0
    s = sorted(ts)
    return st.median([b - a for a, b in zip(s, s[1:])])


@dataclass
class Burst:
    uid: str
    n: int                  # 转发总数
    peak: int               # 最长窗口内的条数
    gap_med: float          # 间隔中位
    zero_inter: float       # 零互动占比（0~1），未知为 -1
    verified: str = ""
    name: str = ""

    @property
    def burst(self) -> bool:
        """窗口内连转够多"""
        return self.peak >= BURST_MIN

    @property
    def sustained(self) -> bool:
        """整体间隔也快 —— 用来排除「偶发一次爆发但平时很慢」

        例：王一博的小美人 peak=12（有一次连转），但整体间隔中位 775 秒 ——
        那是粉丝偶尔连着转几条，不是机器一直快。
        """
        return 0 < self.gap_med <= GAP_FAST

    @property
    def fast(self) -> bool:
        return self.burst and self.sustained

    @property
    def silent(self) -> bool:
        return self.zero_inter >= ZERO_INTER

    @property
    def org(self) -> bool:
        return self.verified in ORG_TYPES

    @property
    def hit(self) -> bool:
        """四条同时满足：连转够密 + 整体也快 + 没人理 + 不是机构"""
        return self.fast and self.silent and not self.org

    def headline(self) -> str:
        parts = [f"{self.name or self.uid} 60 秒内连转 {self.peak} 条"]
        if self.gap_med:
            parts.append(f"转发间隔中位 {self.gap_med:.0f} 秒")
        if self.zero_inter >= 0:
            parts.append(f"零互动 {self.zero_inter:.0%}")
        return " · ".join(parts)

    def detail(self) -> str:
        base = self.headline()
        if self.org:
            return base + f"（机构号 verified_type={self.verified}，不计）"
        if not self.burst:
            return base + "（连转不够密，不计）"
        if not self.sustained:
            return base + f"（整体间隔 {self.gap_med:.0f} 秒，不是持续快，不计）"
        if not self.silent:
            return base + "（有互动，不计）"
        return base


def from_series(uid: str, ts: list[float], zero_inter: float = -1.0,
                verified: str = "", name: str = "") -> Burst:
    return Burst(uid=uid, n=len(ts), peak=chain(ts), gap_med=gap_median(ts),
                 zero_inter=zero_inter, verified=verified, name=name)


def note(items: list[Burst], top: int = 2) -> str:
    """给 L2 用的证据句；没有硬命中返回空串"""
    hits = [b for b in items if b.hit]
    if not hits:
        return ""
    hits.sort(key=lambda b: -b.peak)
    head = hits[0]
    s = f"单人连转：{head.headline()}"
    if len(hits) > 1:
        s += f"；另有 {len(hits) - 1} 个号同样形态"
    return s
