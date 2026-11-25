"""抓取专用限速 —— 和 antiBan 分开，因为风控阈值完全不同。

`src/antiban.py` 管的是「发评论」的配额：一天几十条，每条 30~120 秒间隔，
超了就换号。抓取是**只读**操作，一天几千次请求，风控看的是另外几件事：

  1. 单号请求速率（不是单号发帖数）
  2. 同一 IP 上挂了多少个号
  3. 请求间隔是否过于规整（人不会每 2.500 秒点一次）
  4. 是否连续翻页不停手
  5. 深夜活跃度

所以这个模块独立实现，只借 `AccountStore` 拿 cookie。

## 三层限速

```
全局令牌桶  max_qps        所有协程共享。这不是「每号多少个」，是「整个机器
                           多少个」—— 微博的风控按 IP 也算一份。
单号最小间隔 min_gap       同一个号两次请求之间至少隔这么久（带抖动）
轮换周期    rotate_every    一个号连续用 N 次就停手，换下一个
```

## 为什么要抖

固定的 2.500 秒间隔比随机的 1.8~3.2 秒更容易被认出来 —— 人不会精确到毫秒。
`_jitter()` 给的是 ±30% 的乘性抖动加上偶尔的长停（模拟「看了一会儿」。

## 熔断

`trip()` 一旦触发，全局进入冷却。触发条件由调用方决定（`ok=-100`、
`passport` 跳转、连续 N 次失败）。**冷却期内的 `acquire()` 会睡到结束**，
不是抛异常 —— 后台服务不该因为一次风控就退出。
"""
from __future__ import annotations

import asyncio
import random
import time
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Slot:
    """一个抓取槽位 = 一个账号 + 它的当前状态。"""

    uid: str
    cookies: dict
    fingerprint: dict = field(default_factory=dict)
    uses: int = 0                 # 本轮连续使用次数
    total: int = 0                # 累计请求数（只做统计）
    fails: int = 0                # 连续失败次数
    last_at: float = 0.0          # 上次请求的 monotonic 时间
    cooldown_until: float = 0.0   # 冷却到什么时候（monotonic）
    dead: str = ""                # 非空 = 这个号废了，原因写在这

    def usable(self, now: float) -> bool:
        return not self.dead and now >= self.cooldown_until


class FetchGate:
    """所有抓取请求都要先 `await gate.acquire()`，用完 `gate.release()`。

    典型用法：

        slot = await gate.acquire()
        try:
            rows = client.search(kw, page=1)
            gate.release(slot, ok=True)
        except WeiboError as e:
            gate.release(slot, ok=False, kind=str(e))
    """

    def __init__(
        self,
        accounts: list[dict],
        max_qps: float = 0.4,
        min_gap: float = 1.8,
        rotate_every: int = 25,
        jitter: float = 0.30,
        long_pause_every: int = 45,
        long_pause: tuple[float, float] = (12.0, 40.0),
        max_fails: int = 3,
        cooldown: tuple[float, float] = (300.0, 900.0),
    ):
        if not accounts:
            raise ValueError("FetchGate 需要至少一个账号")
        self.slots = [
            Slot(
                uid=str(a.get("uid") or ""),
                cookies=a.get("cookies") or {},
                fingerprint=a.get("fingerprint") or {},
            )
            for a in accounts
        ]
        self.max_qps = max(0.05, float(max_qps))
        self.min_gap = max(0.0, float(min_gap))
        self.rotate_every = max(1, int(rotate_every))
        self.jitter = min(0.9, max(0.0, float(jitter)))
        self.long_pause_every = max(0, int(long_pause_every))
        self.long_pause = long_pause
        self.max_fails = max(1, int(max_fails))
        self.cooldown = cooldown

        self._lock = asyncio.Lock()
        self._next_global = 0.0       # 全局下一个可用时刻（monotonic）
        self._trip_until = 0.0
        self._trip_reason = ""
        self._reqs = 0                # 累计请求数
        self._cursor = 0              # 轮换游标

    # ---------------------------------------------------------------- 内部

    def _jitter(self, base: float) -> float:
        """乘性抖动 + 偶发长停。

        长停的触发是「每 long_pause_every 次请求」随机挑一次，不是固定周期 ——
        固定周期本身也是一个指纹。
        """
        d = base * (1.0 + random.uniform(-self.jitter, self.jitter))
        if self.long_pause_every and self._reqs and self._reqs % self.long_pause_every == 0:
            if random.random() < 0.5:
                d += random.uniform(*self.long_pause)
        return max(0.0, d)

    def _pick(self, now: float) -> Slot | None:
        """挑下一个可用槽位：先按轮换游标往后找，都不行就返回 None。"""
        n = len(self.slots)
        for i in range(n):
            s = self.slots[(self._cursor + i) % n]
            if not s.usable(now):
                continue
            if s.uses >= self.rotate_every:
                # 用到上限了，让它歇一会儿再回来
                s.cooldown_until = now + random.uniform(60.0, 180.0)
                s.uses = 0
                continue
            return s
        return None

    def _sleep_for(self, now: float) -> float:
        """现在还不能发请求的话，至少还要等多久。"""
        wait = 0.0
        if now < self._trip_until:
            wait = self._trip_until - now
        return wait

    # ---------------------------------------------------------------- 对外

    async def acquire(self) -> Slot:
        """阻塞直到拿到一个槽位。内部串行排队，调用方不用自己协调。"""
        while True:
            async with self._lock:
                now = time.monotonic()
                # 熔断中：整个机器停手
                if now < self._trip_until:
                    wait = self._trip_until - now
                else:
                    slot = self._pick(now)
                    if slot is None:
                        # 全部冷却：睡到最早能用的那个
                        cand = [s.cooldown_until for s in self.slots if not s.dead]
                        wait = (min(cand) - now) if cand else 60.0
                        wait = max(1.0, min(wait, 300.0))
                    else:
                        # 全局令牌桶
                        gap = max(0.0, self._next_global - now)
                        # 单号最小间隔（带抖动）
                        own = max(0.0, slot.last_at + self.min_gap - now)
                        if gap <= 0.0 and own <= 0.0:
                            d = self._jitter(1.0 / self.max_qps)
                            self._next_global = now + d
                            slot.last_at = now
                            slot.uses += 1
                            slot.total += 1
                            self._reqs += 1
                            self._cursor = (self._cursor + 1) % len(self.slots)
                            return slot
                        wait = max(gap, own)
                # 出了锁再睡，否则会把其他协程全挡住
            await asyncio.sleep(min(max(wait, 0.05), 300.0))

    def release(self, slot: Slot, ok: bool = True, kind: str = "") -> None:
        """报告这次请求的结果。连续失败会让这个号进入冷却，全挂就全局熔断。"""
        now = time.monotonic()
        if ok:
            slot.fails = 0
            return
        slot.fails += 1
        k = (kind or "").lower()
        # 这几类是「号/会话死了」，不是临时失败
        if any(x in k for x in ("-100", "passport", "login", "401", "403")):
            slot.dead = kind or "会话失效"
            slot.cooldown_until = now + 3600.0
        elif slot.fails >= self.max_fails:
            slot.cooldown_until = now + random.uniform(*self.cooldown)
            slot.fails = 0
        alive = [s for s in self.slots if not s.dead]
        if not alive:
            self.trip("所有账号都不可用")
        elif len([s for s in alive if s.usable(now)]) == 0:
            # 全在冷却 = 大概率被集体限流，整个机器停一会儿
            self.trip("全部账号进入冷却")

    def trip(self, reason: str = "", seconds: float = 0.0) -> None:
        """全局熔断。秒数不给就按 min_gap 推算一个保守值。"""
        secs = seconds or max(120.0, 60.0 / max(self.max_qps, 0.05))
        self._trip_until = time.monotonic() + secs
        self._trip_reason = reason or "手动熔断"

    @property
    def alive(self) -> int:
        return len([s for s in self.slots if not s.dead])

    def stats(self) -> dict:
        now = time.monotonic()
        return {
            "reqs": self._reqs,
            "alive": self.alive,
            "total": len(self.slots),
            "trip_in": round(max(0.0, self._trip_until - now), 1),
            "trip_reason": self._trip_reason,
            "slots": [
                {
                    "uid": s.uid,
                    "uses": s.uses,
                    "total": s.total,
                    "fails": s.fails,
                    "dead": s.dead,
                    "cool": round(max(0.0, s.cooldown_until - now), 1),
                }
                for s in self.slots
            ],
        }
