"""跑一个「子任务进程」并在此期间继续打心跳（R4：只此一处实现）。

## 为什么需要它

常驻进程都是「循环里起子进程干活」。两个坑反复踩：

1. **阻塞把心跳拖死**（2026-12-10 实锤）：`subprocess.run` 等结果，期间一次心跳都不打。
   实体子任务跑 4~6 分钟，hot 的心跳就断 4~6 分钟 → 守护判 stale → 重启 → 子任务被杀 →
   从头再来，日志表现成「开始」紧跟「重启」，永远跑不完。
2. **PIPE 死锁**（2026-12-11 实锤）：`PIPE + poll()` 时子进程写满管道缓冲（Windows ~64 KB）
   就阻塞在 write 上，父进程等它退出才去 `communicate()` → 互相等死，只能靠 timeout 杀。
   现场表现：心跳照打，但日志十几分钟不前进。

所以：**子进程输出写文件**，父进程每秒 `poll()`，每 `keepalive` 秒调一次 `on_keepalive()`。

## 用法

    from src import subrun
    rc, out = subrun.run("scripts.entity_stream", ["--n", "5"], timeout=900,
                         env={"WF_LANE": "entity"}, logname="entity",
                         on_keepalive=lambda: beat(items=None))
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

from src import safe

ROOT = Path(__file__).resolve().parents[1]
LOG_DIR = ROOT / "data" / "daemons"


def run(mod: str, args: list[str], timeout: float, *, env: dict | None = None,
        logname: str = "", keepalive: float = 45.0, on_keepalive=None) -> tuple[int, str]:
    """跑一个子任务，返回 `(returncode, 输出全文)`。

    - `logname`：子进程输出文件名（`data/daemons/sub_<logname>.log`），默认取模块末段。
    - `on_keepalive`：每 `keepalive` 秒调一次（用来打心跳，传 `None` 表示「只是活着」）。
    - 超时返回 1；被外部 SIGTERM（143，重启/停止时 taskkill /T 会连子进程一起杀）
      按**成功**返回 0 —— 那不是子任务的失败。
    """
    name = logname or mod.rsplit(".", 1)[-1]
    logf = LOG_DIR / ("sub_%s.log" % name)
    cmd = [sys.executable, "-u", "-m", mod] + list(args)
    t0 = time.time()
    fh = None
    try:
        logf.parent.mkdir(parents=True, exist_ok=True)
        fh = open(logf, "w", encoding="utf-8", errors="replace")
    except OSError as e:
        safe.skip(__file__, e)
    try:
        proc = subprocess.Popen(cmd, cwd=str(ROOT), env=dict(os.environ, **(env or {})),
                                stdout=(fh or subprocess.DEVNULL),
                                stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8", errors="replace")
    except OSError as e:
        safe.skip(__file__, e)
        if fh is not None:
            fh.close()
        print("  [%s] 起不来：%s" % (mod, e))
        return 1, ""
    last = time.time()
    timed_out = False
    while True:
        if proc.poll() is not None:
            break
        if time.time() - t0 > timeout:
            timed_out = True
            proc.kill()
            break
        time.sleep(1.0)
        if on_keepalive is not None and time.time() - last >= keepalive:
            on_keepalive()
            last = time.time()
    if fh is not None:
        try:
            fh.close()
        except OSError as e:
            safe.skip(__file__, e)
    out = ""
    try:
        out = logf.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        safe.skip(__file__, e)
    if timed_out:
        print("  [%s] 超时 %.0fs，跳过（明细见 %s）" % (mod, timeout, logf.name))
        return 1, out
    if proc.returncode == 143:
        print("  [%s] 被外部终止（重启/停止），不计失败" % mod)
        return 0, out
    return int(proc.returncode or 0), out


def echo(out: str, keys: tuple[str, ...], tail: int = 4) -> None:
    """把子任务输出里**关键行** + 最后几行打到自己的日志。

    2026-12-03 教训：原来只打最后 4 行，中间行（「出榜续跟」「额度重分配」）永远进不了
    日志 —— 明明跑了却查不到，我找了半小时。
    """
    lines = (out or "").strip().splitlines()
    keep = [ln for ln in lines if any(k in ln for k in keys)]
    rest = [ln for ln in lines[-tail:] if ln not in keep]
    for ln in keep + rest:
        print("  " + ln)
