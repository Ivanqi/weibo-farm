"""注册时间秒级：同一天是影子，同一秒是本体

## 它判的是「同批」，不是「水军」

这句话必须写在最前面，因为它的 AUC 会让人误用。

`data/botset/weibo_dataset.csv`（568 号，274 水军 / 294 正常）上跑：

    账号年龄 AUC = 0.445          ← 水军注册得**更早**，不是更晚
    随机抽 10 个号 × 200 轮       ← 触发 0 次 = 0.0% 误报

0.445 的意思是「拿注册时间当分类器，还不如瞎猜」。原因不是判据坏了，
而是它根本不在回答那个问题：那 274 个水军是**各自注册、各自使用**的，
它们的注册时间分散在十年里，`regtime` 一声不响；而它真正抓的是
「26 个商单矩阵号里有 11 个注册于 2012-12-14 同一秒」这种**批次**。

所以正确的说法是：

    regtime 检测                  → 「这批号是同一个来源造出来的」
    它不检测，也不该被用来检测   → 「这个号是水军」

批次是「怎么来的」，水军是「怎么用的」。一个批次可以全被真人运营十几年
（那 26 个商单号就是这样：文案自己写、CV 正常、信用极好），也可以全是
一天发两千条的机器号。判后者要靠 `burst` / `repeat`，不是这里。

反过来也成立：散号也可以是水军（那 274 个就是），因为它们是一个个买的。

## 判据本身

前面那条「注册时间集中度」只用到了**天**：

    26 个商单矩阵号 → 11 个同一天注册（42.3%）  vs  随机 26 个 → 3.8%
    11 倍差距，是目前唯一活着的账号层信号。

但 `created_at` 是**精确到秒**的。按天聚合等于把 86,400 秒的信息压成 1 位。
把秒摊开之后，同一批号立刻分成三类，而且不需要任何对照样本：

    2026-11-08  76 个号
      23:30:57  14 个号同一秒      ← 脚本批量（或同一批买来后统一激活）
      23:31:00  12 个号同一秒
      23:33:43  13 个号同一秒
      23:50:01  12 个号同一秒
      23:50:04  12 个号同一秒
      （其余零散）

    2016-10-09   6 个号，整组跨度 34 秒       ← 脚本批量
    2017-03-21   6 个号，整组跨度 102 秒      ← 半自动
    2018-07-19   5 个号，整组跨度 2,663 秒    ← 人工批量（一个个填，隔几分钟）
    2016-12-21   6 个号，整组跨度 40,248 秒   ← 人工（上午五个 + 晚上一个）
    2009-08-28  53 个号，跨度 10,984 秒      ← 微博内测首日，平台代名人开号，时间天然散

秒级把「同一批」拆成三种物理成因：
    同秒   → 一次 API 调用批量创建（或批量导入的号库里时间戳被统一写）
    同分钟 → 同一支脚本循环 submitted
    同小时/同天 → 一个人手工填表

判据只用第一个：

    same_sec_n >= 3 且 same_sec_ratio >= 10%  → 「同秒批次」

为什么两个条件都要：
    只看比例 —— 3 个号里 1 个同秒就是 33%，样本太小
    只看数量 —— 14 个号里 14 个同秒才 100%，但同一天几十个号里 3 个同秒
               可能只是巧合（微博注册高峰时每秒都有几十人注册，同一秒撞上的概率
               不低）。所以比例门槛挡「大盘噪声」，数量门槛挡「小样本」。

实测大盘噪声：2026-11-08 这 76 个号里有 5 组同秒批次（14/12/13/12/12），
而 2009-08-28 那 53 个内测号里同秒最多 2 个 —— 老号库里没有这种结构。
说明同秒批次的信号不是「微博注册量大」，而是「这批号是一起造出来的」。

这一条的特殊性（相对前面 11 个死掉的信号）：
    1. 不需要正例 —— 同秒这件事自己就成立
    2. 不需要观测深度 —— 跟抓了多少条转发无关
    3. 不受「粉丝团与买量团伙同构」影响 —— 粉丝团自己注册，号是散的
"""

from __future__ import annotations

import statistics as st
from dataclasses import dataclass, field
from datetime import datetime
from src import safe

SAME_SEC_GAP = 2.0      # 秒差 <= 2 算同一批（容忍跨秒抖动；3 秒会把相邻两批并掉）
SAME_SEC_MIN = 3        # 一批至少几个号
SAME_SEC_RATIO = 0.10   # 同秒号占整组的比例
SCRIPT_SPAN = 60.0      # 整组跨度 <= 60 秒 → 脚本批量
MANUAL_SPAN = 3600.0    # 整组跨度 > 3600 秒 → 人工（同一天但不连续）


def _fmt(ts: float) -> str:
    try:
        return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")
    except (OSError, OverflowError, ValueError):
        return f"{ts:.0f}"


def _hhmmss(ts: float) -> str:
    try:
        return datetime.fromtimestamp(ts).strftime("%H:%M:%S")
    except (OSError, OverflowError, ValueError):
        return f"{ts:.0f}"


@dataclass
class SecGroup:
    """一批同秒（或秒差 <= gap）注册的号"""
    start: float
    end: float
    uids: list[str] = field(default_factory=list)
    names: list[str] = field(default_factory=list)
    followers: list[float] = field(default_factory=list)

    @property
    def n(self) -> int:
        return len(self.uids)

    @property
    def span(self) -> float:
        return self.end - self.start

    @property
    def exact(self) -> bool:
        """严格同一秒"""
        return self.span == 0

    @property
    def fans_med(self) -> float:
        """这批号的粉丝中位数（没数据返回 -1）"""
        fs = [f for f in self.followers if f >= 0]
        return st.median(fs) if fs else -1.0

    def headline(self) -> str:
        who = "、".join([x for x in self.names[:4] if x]) or "（无昵称）"
        more = "" if self.n <= 4 else f" 等 {self.n} 个"
        fm = self.fans_med
        fans = "" if fm < 0 else f"，粉丝中位 {fm:,.0f}"
        if self.exact:
            return f"{self.n} 个号在 {_hhmmss(self.start)} 同一秒注册（{who}{more}{fans}）"
        return (f"{self.n} 个号在 {_hhmmss(self.start)}~{_hhmmss(self.end)} 注册"
                f"（{self.n} 秒内，{who}{more}{fans}）")

    def detail(self) -> str:
        lines = [self.headline()]
        for u, n in zip(self.uids, self.names):
            lines.append(f"    {u}  {n}")
        return "\n".join(lines)


@dataclass
class RegShape:
    """一组号的注册时间形状"""
    n: int = 0
    n_days: int = 0
    top_day: str = ""
    top_day_n: int = 0
    groups: list[SecGroup] = field(default_factory=list)   # 同秒批次（n >= SAME_SEC_MIN）
    span_s: float = 0.0
    gap_med: float = 0.0
    same_sec_n: int = 0
    same_sec_ratio: float = 0.0
    biggest: int = 0

    @property
    def batched(self) -> bool:
        """同秒批次成立"""
        return self.same_sec_n >= SAME_SEC_MIN and self.same_sec_ratio >= SAME_SEC_RATIO

    @property
    def script_like(self) -> bool:
        """整组挤在 60 秒内 —— 一支脚本跑出来的"""
        return self.n >= SAME_SEC_MIN and 0 < self.span_s <= SCRIPT_SPAN

    @property
    def manual_like(self) -> bool:
        """整组摊开一小时以上 —— 一个人手工填的"""
        return self.span_s > MANUAL_SPAN

    def headline(self) -> str:
        if not self.n:
            return ""
        if self.batched:
            g = self.groups[0] if self.groups else None
            return f"同批注册：{self.same_sec_n}/{self.n} 个号（{self.same_sec_ratio:.0%}）注册于同一秒" + (
                f"，最大一批 {g.headline()}" if g else "")
        if self.script_like:
            return f"脚本批量：{self.n} 个号全在 {self.span_s:.0f} 秒内注册"
        if self.manual_like:
            return f"同一天但不连续：{self.n} 个号摊在 {self.span_s / 3600:.1f} 小时内（像人工填表）"
        return ""

    def detail(self) -> str:
        if not self.n:
            return ""
        lines = [
            f"{self.n} 个号 · {self.n_days} 个注册日期 · 最多单日 {self.top_day} {self.top_day_n} 个"
            f" · 跨度 {self.span_s:.0f}s · 间隔中位 {self.gap_med:.0f}s",
        ]
        head = self.headline()
        if head:
            lines.append(head)
        for g in self.groups[:4]:
            lines.append(g.detail())
        return "\n".join(lines)


def same_second(rows, gap: float = SAME_SEC_GAP) -> list[SecGroup]:
    """把 (uid, ts, name[, followers]) 按秒聚类，只返回 n >= SAME_SEC_MIN 的批

    rows 允许 2/3/4 元组；ts 是 epoch 秒（float/int），<= 0 的丢掉。
    followers 缺省记 -1（表示「不知道」，不参与中位数）。
    """
    clean: list[tuple[float, str, str, float]] = []
    for r in rows or []:
        if not r or len(r) < 2:
            continue
        uid, ts = r[0], r[1]
        name = r[2] if len(r) >= 3 else ""
        try:
            fo = float(r[3]) if len(r) >= 4 and r[3] is not None else -1.0
        except (TypeError, ValueError):
            fo = -1.0
        try:
            t = float(ts)
        except (TypeError, ValueError) as e:
            safe.skip(__file__, e)
            continue
        if t <= 0:
            continue
        clean.append((t, str(uid), str(name or ""), fo))
    if not clean:
        return []

    def _mk(cur: list[tuple[float, str, str, float]]) -> SecGroup:
        return SecGroup(cur[0][0], cur[-1][0],
                        [c[1] for c in cur], [c[2] for c in cur], [c[3] for c in cur])

    clean.sort()
    out: list[SecGroup] = []
    cur = [clean[0]]
    for item in clean[1:]:
        if item[0] - cur[-1][0] <= gap:
            cur.append(item)
        else:
            if len(cur) >= SAME_SEC_MIN:
                out.append(_mk(cur))
            cur = [item]
    if len(cur) >= SAME_SEC_MIN:
        out.append(_mk(cur))

    out.sort(key=lambda g: -g.n)
    return out


def shape(rows) -> RegShape:
    """一组号的注册时间形状。空输入返回全零的 RegShape。"""
    ts: list[float] = []
    days: dict[str, int] = {}
    for r in rows or []:
        try:
            t = float(r[1])
        except (TypeError, ValueError, IndexError) as e:
            safe.skip(__file__, e)
            continue
        if t <= 0:
            continue
        ts.append(t)
        d = _fmt(t)[:10]
        days[d] = days.get(d, 0) + 1
    if not ts:
        return RegShape()

    ts.sort()
    groups = same_second(rows)
    same_n = sum(g.n for g in groups)
    top = max(days.items(), key=lambda kv: kv[1]) if days else ("", 0)
    gaps = [b - a for a, b in zip(ts, ts[1:]) if b > a]
    return RegShape(
        n=len(ts),
        n_days=len(days),
        top_day=top[0],
        top_day_n=top[1],
        groups=groups,
        span_s=ts[-1] - ts[0],
        gap_med=st.median(gaps) if gaps else 0.0,
        same_sec_n=same_n,
        same_sec_ratio=same_n / len(ts),
        biggest=groups[0].n if groups else 0,
    )


def note(rows, min_ratio: float = SAME_SEC_RATIO) -> str:
    """一行证据文案；判据不成立时返回空串

    只报「同批注册」，不报「同一天」—— 同一天已经在 batch.py 里报过了，
    两边都说会重复。

    文案里刻意写「同源」不写「水军」：判据证明的是「这批号一起被造出来」，
    不证明它们在刷量。真实商单矩阵就是同批注册 + 真人运营。
    """
    sh = shape(rows)
    if not sh.n or not sh.batched or sh.same_sec_ratio < min_ratio:
        return ""
    g = sh.groups[0]
    return (f"同批注册：{sh.same_sec_n}/{sh.n} 个号（{sh.same_sec_ratio:.0%}）注册于同一秒"
            f"（说明这批号同源，不说明它们在刷量）；最大一批 {g.headline()}")
