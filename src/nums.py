"""微博数字的统一解析（`12` / `"12"` / `"18.5万"` / `"1.2亿"` / `None`）。

## 为什么单独一个文件

两天里踩了三次同一类：`int("18.5万")` 抛 ValueError、`int(None)` 抛 TypeError、
`""` 被当成 0。每次修在调用点，下次换个文件又踩（R4：概念一处实现）。

微博的计数字段（`followers` / `fans` / `reposts_count`）来源不同：
- 接口 JSON：干净的 int；
- 页面渲染（分类榜、桌面端）："`18.5万`"、"`1.2亿`" 这类字符串；
- 缓存里：可能是 `""` 或缺失。

统一走 `to_int()`，**解析不出来返回 fallback（默认 0）**，绝不抛。
"""
from __future__ import annotations

import re

_NUM = re.compile(r"-?\d+(?:\.\d+)?")
_UNIT = {"万": 1e4, "w": 1e4, "W": 1e4, "亿": 1e8, "千": 1e3, "k": 1e3, "K": 1e3}


def to_int(v, fallback: int = 0) -> int:
    """尽量把微博计数转成 int；转不出来给 fallback。"""
    if v is None or isinstance(v, bool):
        return fallback
    if isinstance(v, (int, float)):
        return int(v)
    s = str(v).strip().replace(",", "").replace("，", "").replace(" ", "")
    if not s:
        return fallback
    mult = 1.0
    for u, m in _UNIT.items():
        if s.endswith(u):
            mult = m
            s = s[: -len(u)]
            break
    m = _NUM.search(s)
    if not m:
        return fallback
    try:
        return int(float(m.group(0)) * mult)
    except (TypeError, ValueError):
        return fallback
