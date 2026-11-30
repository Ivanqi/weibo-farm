"""被吞掉的异常，至少要留下一个可数的痕迹（R21）。

## 为什么需要这个模块

两天返工里，「安静地给出错误结果」出现了 8 次：`time.time()` 的 NameError 让注册表
整天空、`as_db` 的 import 丢失让锚点永远是空、`int("18.5万")` 让对账段整段消失。
它们的共同点不是代码写错，而是**错了以后没人知道**——`except Exception: pass`
把「我坏了」写成了「没有数据」。

`pass` / `continue` 本身不一定错（半行 JSON、解析失败的单元格确实该跳过），
错的是跳过的次数从来不进任何报表。所以这里只做一件事：**每次跳过都计数**。

## 用法

    from src import safe

    for line in f:
        try:
            row = json.loads(line)
        except json.JSONDecodeError as e:
            safe.skip(__file__, e)          # 或者 safe.skip("posts.jsonl", e)
            continue

    ...
    safe.report()                            # {"posts.jsonl/JSONDecodeError": 3}

打印策略：默认不打印（这些跳过的量可以到万级，逐条打会把日志淹掉），
但 `WF_SKIP_DEBUG=1` 时立刻打一行，`safe.report()` 在体检脚本里汇总输出。
真正需要「一个都不能跳过」的路径不要用 skip，直接把异常抛出去。
"""
from __future__ import annotations

import os
import sys
import traceback
from collections import Counter

# 计数器按「位置 + 异常类型」归类，位置用文件名的最后一段，避免整条路径太长
SKIPS: Counter = Counter()
LAST: dict[str, str] = {}


def _where(where: str) -> str:
    return os.path.basename(str(where).replace("\\", "/"))


def skip(where: str, exc: BaseException | None = None, note: str = "") -> None:
    """记一次「这里跳过了一条」。永不抛异常（观测设施不许影响业务）。"""
    try:
        key = "%s/%s" % (_where(where), type(exc).__name__ if exc is not None else "skip")
        if note:
            key += ":" + note[:24]
        SKIPS[key] += 1
        if exc is not None:
            LAST[key] = "%s: %s" % (type(exc).__name__, exc)
        if os.environ.get("WF_SKIP_DEBUG"):
            print("  · 跳过 %s（%s）" % (key, LAST.get(key, "")), file=sys.stderr)
    except Exception:                                   # noqa: BLE001
        traceback.clear_frames(None) if False else None  # 绝不因观测失败影响业务


def total() -> int:
    return sum(SKIPS.values())


def report(top: int = 10) -> dict:
    """给体检脚本用：返回 {位置/异常: 次数}，并按次数降序。"""
    return dict(SKIPS.most_common(top))


def report_lines(label: str = "被跳过的异常", top: int = 10) -> list[str]:
    rows = SKIPS.most_common(top)
    if not rows:
        return ["✓ %s：0 次" % label]
    out = ["%s：共 %d 次（前 %d 类）" % (label, total(), len(rows))]
    for k, v in rows:
        out.append("  %-42s %6d   %s" % (k, v, LAST.get(k, "")[:60]))
    return out


def reset() -> None:
    SKIPS.clear()
    LAST.clear()
