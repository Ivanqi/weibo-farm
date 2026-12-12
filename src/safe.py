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
import time
import traceback
from collections import Counter

# 计数器按「位置 + 异常类型」归类，位置用文件名的最后一段，避免整条路径太长
SKIPS: Counter = Counter()
LAST: dict[str, str] = {}

# 跨进程落盘：常驻进程各跑各的，内存计数器活不过一次重启；而日报要回答的是
# 「过去几天哪些地方一直在跳过」。这里追加写 JSONL，由 `report_file()` 汇总。
# 写失败一律吞掉 —— 观测设施自身不许影响业务（R41 的例外，写明了才成立）。
LOG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "data", ".safe_skips.jsonl")
LOG_MAX = 4 * 1024 * 1024


def in_test() -> bool:
    """这次跳过是不是测试跑出来的。

    2026-12-12 复盘实测：`.safe_skips.jsonl` 里 252 条来自
    `vetting.py/TypeError: test_harvest_stops_after_three_failures.<locals>.boom()`
    —— 测试**故意**注入的异常被当成生产缺陷记进基线，会把 triage 的排名搞乱
    （「最该修的」可能是一个测试）。判定只看进程形态，不改 skip() 的调用签名：
    测试通过 `tests/_runner`（argv 含 tests）或 pytest/unittest 跑。
    """
    if os.environ.get("WF_TEST") == "1":
        return True
    argv0 = (sys.argv[0] or "").replace("\\", "/").lower()
    if "/tests/" in argv0 or argv0.endswith("_runner.py"):
        return True
    return "pytest" in sys.modules or "unittest" in sys.modules


def _append(key: str, exc: BaseException | None) -> None:
    try:
        import json
        if os.path.exists(LOG) and os.path.getsize(LOG) > LOG_MAX:
            os.replace(LOG, LOG + ".1")           # 只留一代，够日报看趋势
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps({"t": int(time.time()), "k": key,
                                "e": (str(exc)[:160] if exc else ""),
                                "p": os.getpid(),
                                "s": "test" if in_test() else "prod"},
                               ensure_ascii=False) + "\n")
    except Exception:                             # noqa: BLE001
        # noqa: silent-except —— 观测设施自己出错时无处上报：这里再写日志就是递归。
        # preflight 的裸 except 检查按注释豁免；这一处是整个仓库唯一合法的例外。
        pass                                      # 落盘失败不影响业务


def report_file(days: float = 7.0, top: int = 8) -> dict:
    """汇总最近 `days` 天的跳过次数：{位置/异常: 次数}（跨进程）。"""
    import json
    cut = time.time() - days * 86400
    cnt: Counter = Counter()
    try:
        with open(LOG, encoding="utf-8") as f:
            for line in f:
                try:
                    row = json.loads(line)
                except Exception:                 # noqa: BLE001
                    continue                      # 半行 JSON 是常态
                if float(row.get("t") or 0) >= cut:
                    cnt[str(row.get("k") or "?")] += 1
    except (FileNotFoundError, OSError):
        return {}
    return dict(cnt.most_common(top))


def file_lines(days: float = 7.0, top: int = 6) -> list[str]:
    """日报/体检用的一行式摘要（跨进程）。0 次时给一句「✓」，不占版面。"""
    rows = report_file(days, top)
    tot = sum(report_file(days, 999).values())
    if not tot:
        return ["跳过计数   0 次（近 %d 天）" % int(days)]
    head = "%d 次 · 前 %d 类" % (tot, len(rows)) if len(rows) < top else "%d 次" % tot
    parts = ["%s %d" % (k, v) for k, v in rows.items()]
    return ["跳过计数   %s · %s" % (head, "、".join(parts))]


def gc(days: float = 30.0) -> dict:
    """清掉超过 `days` 天的跳过记录（含轮转出来的 .1）。返回 {删, 留}。

    不清理就会无限长；清理太狠又看不出趋势。30 天与 family_gc 对齐。
    """
    import json
    cut = time.time() - days * 86400
    kept, dropped = 0, 0
    for path in (LOG, LOG + ".1"):
        try:
            lines = open(path, encoding="utf-8").read().splitlines()
        except FileNotFoundError:      # noqa: silent-except（日志文件还没建，不是错误）
            continue
        keep: list[str] = []
        for ln in lines:
            try:
                row = json.loads(ln)
            except Exception:                 # noqa: BLE001
                continue                      # 半行直接丢（本就不可读）
            if float(row.get("t") or 0) >= cut:
                keep.append(ln)
            else:
                dropped += 1
        kept += len(keep)
        try:
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write("".join(x + chr(10) for x in keep))
            os.replace(tmp, path)
        except OSError:
            safe_skip_gc_failed = True  # 清不掉不影响业务
    return {"kept": kept, "dropped": dropped}


def _where(where: str) -> str:
    return os.path.basename(str(where).replace("\\", "/"))


def skip(where: str, exc: BaseException | None = None, note: str = "") -> None:
    """记一次「这里跳过了一条」。永不抛异常（观测设施不许影响业务）。"""
    try:
        key = "%s/%s" % (_where(where), type(exc).__name__ if exc is not None else "skip")
        if note:
            key += ":" + note[:24]
        SKIPS[key] += 1
        _append(key, exc)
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
