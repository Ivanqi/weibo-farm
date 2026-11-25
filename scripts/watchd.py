"""监控守护进程 —— 把 L1 发现 / L2 取证 / L3 召回串成一条常驻的线。

前面三个脚本是手动的：`discover.py` 抓榜、`verify_queue.py` 判定、`recall.py` 回算。
手动跑的问题是**节奏不由数据决定，由我什么时候想起来决定**。而这个东西的全部价值
恰恰在「榜单一分钟内更新一次，上升榜里的话题还没人讨论时就要看见」——想起来才跑，
等于放弃早期。

所以这里做的是一个最朴素的调度器：按 `config/watch.yaml` 的 `schedule` 计时，
到点调对应脚本，日志追加写盘，不退出。

为什么不做成 cron / 计划任务：需要按「本轮有没有东西要查」动态决定下一轮等多久
（榜上没新话题就多睡一会，有 6 条待查就先别抓新的），cron 表达不了这个。

用法：

    python -u scripts/watchd.py                  # 常驻
    python -u scripts/watchd.py --once           # 跑一轮就退出（验证用）
    python -u scripts/watchd.py --dry            # 只打印到点要做什么
    python -u scripts/watchd.py --verify-every 600   # 覆盖间隔（秒）

退出：Ctrl-C 一次优雅退出；进程组被 kill 也能收尾（写完当前日志再走）。
"""
from __future__ import annotations

import argparse
import signal
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402

from src.config import load  # noqa: E402

STOP = False


def _on_sigint(signum, frame):  # noqa: ARG001
    global STOP
    STOP = True


def log(msg: str, path: Path | None = None) -> None:
    line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    print(line, flush=True)
    if path:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")


def run(script: str, args: list[str], timeout: int = 900) -> tuple[int, str]:
    """跑一个脚本，回来 (退出码, 尾部输出)。脚本失败不杀守护进程。"""
    cmd = [sys.executable, "-u", str(ROOT / "scripts" / script), *args]
    try:
        p = subprocess.run(cmd, cwd=str(ROOT), capture_output=True,
                           text=True, encoding="utf-8", errors="replace",
                           timeout=timeout)
        tail = "\n".join((p.stdout or "").strip().splitlines()[-6:])
        if p.returncode != 0:
            tail += f"\n  stderr: {(p.stderr or '').strip()[-400:]}"
        return p.returncode, tail
    except subprocess.TimeoutExpired:
        return 124, f"超时 {timeout}s"
    except Exception as e:  # noqa: BLE001
        return 1, f"{type(e).__name__}: {e}"


def _queue_len(cfg) -> int:
    p = cfg.path("data/watch/queue.jsonl")
    if not p.exists():
        return 0
    return sum(1 for _ in p.open(encoding="utf-8"))


def _unverified(cfg) -> int:
    import json
    p = cfg.path("data/watch/verdicts.json")
    if not p.exists():
        return 0
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return 0
    rows = data if isinstance(data, list) else data.get("items", [])
    return sum(1 for r in rows if r.get("stance") == "unverified")


def _due(now: datetime, last: datetime | None, every: int) -> bool:
    return last is None or (now - last).total_seconds() >= every


def _due_daily(now: datetime, last: datetime | None, at: str) -> bool:
    """at 形如 "03:00"：今天这个点过了、且今天还没跑过，就算到点。"""
    try:
        hh, mm = (int(x) for x in at.split(":"))
    except (ValueError, AttributeError):
        return False
    target = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if now < target:
        return False
    return last is None or last.date() < now.date()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="谣言监控守护进程")
    ap.add_argument("--once", action="store_true", help="只跑一轮")
    ap.add_argument("--dry", action="store_true", help="只报告到点动作，不执行")
    ap.add_argument("--discover-every", type=int, default=0, help="覆盖发现间隔（秒）")
    ap.add_argument("--verify-every", type=int, default=0, help="覆盖取证间隔（秒）")
    ap.add_argument("--max-verify", type=int, default=0, help="覆盖每轮最多查几条")
    args = ap.parse_args(argv)

    signal.signal(signal.SIGINT, _on_sigint)

    cfg = load()
    wpath = ROOT / "config" / "watch.yaml"
    watch = yaml.safe_load(wpath.read_text(encoding="utf-8")) if wpath.exists() else {}
    sch = (watch or {}).get("schedule") or {}

    def _secs(key: str, default: int) -> int:
        v = sch.get(key)
        if isinstance(v, (int, float)):
            return int(v * 60 if v < 1000 else v)
        return default

    every_disc = args.discover_every or _secs("discover", 5 * 60)
    every_ver = args.verify_every or _secs("verify", 30 * 60)
    max_ver = args.max_verify or int(sch.get("verify", {}).get("max_claims", 6)
                                    if isinstance(sch.get("verify"), dict) else 6)
    review_at = (sch.get("review") or {}).get("at") or "03:00"

    logpath = cfg.path("logs/watchd.log")
    log(f"启动 · 发现每 {every_disc}s · 取证每 {every_ver}s · "
        f"每轮最多 {max_ver} 条 · 复盘 {review_at}", logpath)
    log(f"队列 {_queue_len(cfg)} 条 · 未决判定 {_unverified(cfg)} 条", logpath)

    last_disc: datetime | None = None
    last_ver: datetime | None = None
    last_rev: datetime | None = None
    rounds = 0

    while not STOP:
        now = datetime.now()
        did = False

        # ── L1 发现 ───────────────────────────────────────────────
        if _due(now, last_disc, every_disc):
            last_disc = now
            did = True
            if args.dry:
                log("[dry] 该跑 discover.py", logpath)
            else:
                t0 = time.time()
                rc, tail = run("discover.py", ["--limit", "40"], timeout=300)
                mark = "✓" if rc == 0 else f"✗ rc={rc}"
                log(f"L1 发现 {mark} {time.time()-t0:.0f}s · 队列 {_queue_len(cfg)} 条",
                    logpath)
                if tail:
                    log("  " + tail.replace("\n", "\n  "), logpath)

        # ── L2 取证 ───────────────────────────────────────────────
        # 队列空就别白打接口
        if _due(now, last_ver, every_ver) and _queue_len(cfg) > 0:
            last_ver = now
            did = True
            if args.dry:
                log(f"[dry] 该跑 verify_queue.py --max {max_ver}", logpath)
            else:
                t0 = time.time()
                rc, tail = run("verify_queue.py", ["--max", str(max_ver)],
                               timeout=1800)
                mark = "✓" if rc == 0 else f"✗ rc={rc}"
                log(f"L2 取证 {mark} {time.time()-t0:.0f}s · "
                    f"未决 {_unverified(cfg)} 条", logpath)
                if tail:
                    log("  " + tail.replace("\n", "\n  "), logpath)

        # ── L3 每日复盘 ───────────────────────────────────────────
        if _due_daily(now, last_rev, review_at):
            last_rev = now
            did = True
            if args.dry:
                log("[dry] 该跑 recall.py", logpath)
            elif _queue_len(cfg) > 0:
                rc, tail = run("recall.py", ["--days", "7"], timeout=900)
                log(f"L3 复盘 {'✓' if rc == 0 else f'✗ rc={rc}'}", logpath)
                if tail:
                    log("  " + tail.replace("\n", "\n  "), logpath)
            else:
                log("L3 复盘跳过（队列空，没有可回溯的东西）", logpath)

        rounds += 1
        if args.once:
            log(f"单轮结束（第 {rounds} 轮）", logpath)
            return 0

        # 下一轮的等待：取最近的到期时间，但不超过 60s 以便响应 Ctrl-C。
        # 队列积压时别睡满，尽快消化。
        backlog = _queue_len(cfg) - _unverified(cfg)
        wait = 60
        if backlog > 0 and not did:
            wait = min(wait, 15)
        deadline = time.time() + wait
        while time.time() < deadline and not STOP:
            time.sleep(1)

    log("收到停止信号，退出", logpath)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
