"""注册时间集中度：同一批账号是不是同一天（或同一批日子）注册的。

## 为什么单独一个模块

`src/cohort.py` 判「这批号在推同一件事」（话题组合 + uid 号段），
纯计算、不碰网络。这个模块要**打接口**拿 `created_at`，性质不同。

而且它是 cohort 的**第二级验证**：
- cohort 说「这批号一起动了」→ 可能是粉丝团
- batch 说「这批号是同一天注册的」→ 粉丝团不会有这个特征

## 实测（2026-11-07）

商单矩阵 26 个号（`#谁懂谷爱凌…#` + `#波司登AREAL首店开进德基了#`）：

| | 最多单日 | 占比 | 不同注册日期 | 年龄跨度 |
|---|---|---|---|---|
| 商单矩阵 26 个 | **11** | **42.3%** | **7** | 2147 天 |
| 随机对照 ×5 轮 | 1~2 | 3.8~7.7% | 24~26 | 4717~6139 天 |

注册日期分布：
```
2012-12-14  11 个  ███████████     ← uid 3082733262~3082734090 / 3083675680~3083675904
2017-08-30   5 个  █████           ← uid 6355176023~6355176066 / 6357580480~6357580525
2018-08-24   3 个  ███
2016-11-22   2 个  ██
2017-04-27   2 个  ██
2018-10-31   2 个  ██
2018-09-11   1 个  █
```

**uid 号段和注册日期是同一件事的两种表达**：`3082733262~3082734090`（5 个）
全是 2012-12-14，`3083675680~3083675904`（6 个）也是。号段距离 ≈ 注册时间距离。

但注册日期**更直接**：号段要猜 gap（老年段和近年段密度差一个数量级），
注册日期是平台自己给的。

## 和 Cresci 的口径对照

Cresci-2017（2012 年那批脚本注册的机器人）：最多单日注册 300 个 = 30.3%，
真人 6 个 = 0.2%。

这里 42.3% **比那批机器人还高** —— 因为它们本来就是同批注册的，
只是后来被真人接手运营（文案自己写、排期发、互动正常），
所以前面十一个行为信号全都测不出来。

## 判据

```python
BATCH_RATIO = 0.25   # 最多单日占比 ≥25%（对照组最大 7.7%）
BATCH_MIN   = 5      # 至少 5 个号（更少的话统计上没意义）
BATCH_SPREAD = 0.5   # 不同注册日期数 ≤ n*0.5（散号是 24~26 个日期）
```

三个同时满足才判。只满足占比不够 —— 5 个号里有 2 个同日也到 40%，
但样本太小。
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

BATCH_RATIO = 0.25
BATCH_MIN = 5
BATCH_SPREAD = 0.5


def _day(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts).strftime("%Y-%m-%d")


def _month(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts).strftime("%Y-%m")


@dataclass
class Cluster:
    """一批账号的注册时间分布。"""
    n: int = 0
    top_day: str = ""
    top_day_n: int = 0
    top_day_ratio: float = 0.0
    top_month: str = ""
    top_month_n: int = 0
    n_days: int = 0
    age_min: float = 0.0
    age_max: float = 0.0
    by_day: dict[str, int] = field(default_factory=dict)
    members: dict[str, list[str]] = field(default_factory=dict)   # day → [uid]

    @property
    def spread(self) -> float:
        """不同注册日期数 / 账号数。散号接近 1.0，同批注册接近 0。"""
        return self.n_days / self.n if self.n else 1.0

    @property
    def batched(self) -> bool:
        return (self.n >= BATCH_MIN
                and self.top_day_ratio >= BATCH_RATIO
                and self.spread <= BATCH_SPREAD)

    def headline(self) -> str:
        if not self.n:
            return "没有可用画像"
        if self.batched:
            return (f"同批注册：{self.top_day_n}/{self.n} 个账号（"
                    f"{self.top_day_ratio:.0%}）注册于 {self.top_day}，"
                    f"全部只落在 {self.n_days} 个日期上")
        return (f"注册时间分散：{self.n} 个账号落在 {self.n_days} 个日期上"
                f"（最多单日 {self.top_day_n} 个 = {self.top_day_ratio:.0%}）")

    def detail(self) -> str:
        out = [self.headline()]
        if self.n_days <= 12:
            for d, k in sorted(self.by_day.items(), key=lambda x: -x[1]):
                out.append(f"    {d}  {k:>2} 个  {'█' * k}")
        else:
            top = sorted(self.by_day.items(), key=lambda x: -x[1])[:5]
            out.append("    最多的五天：" + "、".join(f"{d}({k})" for d, k in top))
        return "\n".join(out)


def cluster_of(profiles) -> Cluster:
    """从 `profile.Profile` 列表算注册时间分布。没有 created_at 的跳过。"""
    ok = [p for p in profiles
          if getattr(p, "ok", False) and getattr(p, "created_ts", 0)]
    c = Cluster(n=len(ok))
    if not ok:
        return c
    for p in ok:
        d = _day(p.created_ts)
        c.by_day[d] = c.by_day.get(d, 0) + 1
        c.members.setdefault(d, []).append(p.uid)
    ages = sorted(p.days for p in ok)
    c.age_min, c.age_max = ages[0], ages[-1]
    c.n_days = len(c.by_day)
    day, n = max(c.by_day.items(), key=lambda x: x[1])
    c.top_day, c.top_day_n, c.top_day_ratio = day, n, n / len(ok)
    months: dict[str, int] = {}
    for p in ok:
        m = _month(p.created_ts)
        months[m] = months.get(m, 0) + 1
    c.top_month, c.top_month_n = max(months.items(), key=lambda x: x[1])
    return c


def check(session, uids, cache=None, workers: int = 8, rps: float = 6.0,
          log=None) -> Cluster:
    """拉画像 → 算注册时间分布。端到端。"""
    import src.profile as P

    uids = [str(u) for u in uids]
    if not uids:
        return Cluster()
    want = min(len(uids), 40)
    if len(uids) > want:
        # 太多就取前 want 个（调用方一般已经按传播量排过序）
        if log:
            log(f"  [batch] {len(uids)} 个号只查前 {want} 个的注册时间")
        uids = uids[:want]
    ps = P.fetch_many_concurrent(session, uids, cache=cache,
                                 workers=workers, rps=rps, log=None)
    c = cluster_of(ps)
    if log:
        log("  [batch] " + c.headline())
    return c


def evidence(c: Cluster) -> str:
    """给 `early.Evidence` 用的一句话。不是同批就返回空。"""
    if not c.batched:
        return ""
    return (f"{c.top_day_n}/{c.n} 个账号（{c.top_day_ratio:.0%}）注册于同一天 "
            f"{c.top_day}，全部只落在 {c.n_days} 个日期上（对照 26 个随机账号"
            f"落在 24~26 个日期）")
