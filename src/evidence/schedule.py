"""证据卡的出卡时间窗。

为什么要卡时间：证据卡是**给人看的东西**，不是机器告警。凌晨三点落一张卡，
没人看，第二天还被新卡盖掉；而每条报警本身已经在 monitor 的 `lines` 里报过了。
所以报警照报，卡片攒到人能读的时段再落。

窗口（用户 2026-11-24 指定，按分钟计，左闭右开）：

    00:00 – 08:58   早上出门前能看一眼
    12:01 – 13:58   午休
    18:01 – 24:00   晚上

其余时段（08:58–12:01、13:58–18:01）不出卡，报警进队列，等到下一个窗口补出。
队列存在的意义：**窗口外不能丢证据**——一张卡的代价是几十行 Markdown，
丢一张等于当天那次判定白做。

可用 `EVIDENCE_HOURS` 覆盖，格式 `"0-8:58,12:01-13:58,18:01-24:00"`。
"""

from __future__ import annotations

import os
import time
from src import safe

# (起, 止) 分钟，止为开区间；1440 = 当天 24:00
_DEFAULT = ((0, 538), (721, 838), (1081, 1440))


def _parse(spec: str) -> tuple[tuple[int, int], ...]:
    out = []
    for part in spec.split(","):
        part = part.strip()
        if not part or "-" not in part:
            continue
        a, b = part.split("-", 1)
        try:
            out.append((_hm(a), _hm(b)))
        except ValueError as e:
            safe.skip(__file__, e)
            continue
    return tuple(out) or _DEFAULT


def _hm(s: str) -> int:
    s = s.strip()
    if not s:
        raise ValueError("empty")
    if ":" in s:
        h, m = s.split(":", 1)
        return int(h) * 60 + int(m)
    return int(s) * 60


ALLOWED = _parse(os.environ.get("EVIDENCE_HOURS", ""))


def minute_of_day(ts: float | None = None) -> int:
    t = time.localtime(ts if ts is not None else time.time())
    return t.tm_hour * 60 + t.tm_min


def in_window(ts: float | None = None) -> bool:
    """现在能不能出卡。"""
    m = minute_of_day(ts)
    return any(a <= m < b for a, b in ALLOWED)


def next_window(ts: float | None = None) -> float:
    """下一个窗口起点的 epoch 秒（用于队列的到期时间）。"""
    now = ts if ts is not None else time.time()
    base = time.localtime(now)
    midnight = time.mktime((base.tm_year, base.tm_mon, base.tm_mday, 0, 0, 0, 0, 0, -1))
    m = minute_of_day(now)
    for a, _b in ALLOWED:
        if a > m:
            return midnight + a * 60
    return midnight + 86400 + ALLOWED[0][0] * 60


def label() -> str:
    """给人读的窗口描述。"""
    out = []
    for a, b in ALLOWED:
        out.append("%02d:%02d-%s" % (a // 60, a % 60, "24:00" if b >= 1440 else "%02d:%02d" % (b // 60, b % 60)))
    return " · ".join(out)
