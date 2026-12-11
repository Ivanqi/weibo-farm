"""跨进程文件锁（Windows `msvcrt.locking` / POSIX `fcntl.flock`）。

为什么单独一个模块
------------------
同一份「用锁文件做互斥」的实现原来写在 `src/ratelimit.py` 的 `_Lock` 里，只服务令牌桶。
账号状态（`data/accounts.json`）是多进程读写的第二处，如果各写一份（R4 违反），
两边对「锁柄常开、不删锁文件、超时抢占」的约定就会漂开 —— 而漂开的后果在 Windows
上是 `WinError 5 拒绝访问`，在 POSIX 上是静默丢更新。

为什么不用「创建锁文件 + 用完删除」
----------------------------------
删文件在 Windows 上与并发打开抢共享冲突：A 删掉锁文件、B 正打开它 → B 拿到的是
已删除的句柄，互斥失效。锁柄常开（`open(..,"a+b")`）没有这一步。

超时语义
--------
`stale_s` 到了就**放行**（返回但不报错）。这是刻意的：宁可这一次可能写重，也不要让
一个卡住的进程把所有采集堵死（与令牌桶同一条取舍）。锁内的工作必须短 —— 只做读写，
不做网络请求。
"""
from __future__ import annotations

import os
import time
from pathlib import Path


class FileLock:
    """`with FileLock(path) as lk:` —— 拿不到锁最多等 `stale_s` 秒，然后放行。"""

    def __init__(self, path: Path | str, stale_s: float = 5.0, poll_s: float = 0.02):
        self.path = Path(path)
        self.stale_s = float(stale_s)
        self.poll_s = float(poll_s)
        self.f = None
        self.acquired = False

    def __enter__(self) -> "FileLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.f = open(self.path, "a+b")
        deadline = time.time() + self.stale_s
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    self.f.seek(0)
                    msvcrt.locking(self.f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self.f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.acquired = True
                return self
            except OSError:
                if time.time() > deadline:
                    return self          # 抢占：宁可这一次可能写重，也不堵死调用方
                time.sleep(self.poll_s)

    def __exit__(self, *exc) -> None:
        try:
            if self.acquired:
                if os.name == "nt":
                    import msvcrt
                    self.f.seek(0)
                    msvcrt.locking(self.f.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self.f.fileno(), fcntl.LOCK_UN)
        finally:
            self.f.close()
            self.f = None
            self.acquired = False


def lock_path_for(target: Path | str) -> Path:
    """`data/accounts.json` → `data/accounts.json.lock`（锁与数据分开，不改后缀）。"""
    p = Path(target)
    return p.with_name(p.name + ".lock")


def locked(target: Path | str, stale_s: float = 5.0) -> FileLock:
    return FileLock(lock_path_for(target), stale_s=stale_s)
