#!/usr/bin/env python
"""词条级证据卡常驻（热点覆盖）：每 N 分钟从热搜快照里挑词、出卡、留痕。

## 为什么它要单独一个进程，而不是塞进 cards_watch

两件事的时间尺度差一个量级：
- 议题卡（`scripts.evidence --alarms`）跟着**报警**走，15 分钟一轮，几十秒出完；
- 词条卡要抓 3 个词的转发链/评论/主页（40~80 个请求一个词），一轮 5~15 分钟。

放在同一个循环里，词条卡那 15 分钟会把议题卡的巡检间隔顶成 30 分钟；
而且 card 车道是**一个桶**：两边同时跑，20 个令牌要等 811 秒（实测 2026-11-25）。
分开以后 `--words-every` 的语义清清楚楚：这个进程只管「热点覆盖」。

## 日志

- 每轮一行汇总到 `data/daemons/words.log`（stdlib logging，带时间戳与耗时）；
- 每轮写心跳 `monitor.heartbeat`（`items_out` = 本轮出卡数），
  `bash mongo.sh sched` 能看见「活着但在空转」；
- 出卡明细仍由 `scripts.evidence_words` 自己打到 stdout，落进同一份日志。
"""
from __future__ import annotations

import argparse
import logging
import subprocess
import sys
import time

from src import safe as _safe
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
STOP = ROOT / "data" / ".words_stop"
LOG_PATH = ROOT / "data" / "daemons" / "words.log"

log = logging.getLogger("words")


def _setup_log() -> None:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)-5s %(message)s", "%m-%d %H:%M:%S")
    fh = logging.FileHandler(LOG_PATH, encoding="utf-8")
    fh.setFormatter(fmt)
    handlers: list[logging.Handler] = [fh]
    # 常驻模式下 bash 把 stdout 也重定向到**同一个文件**，再加 StreamHandler
    # 会让每行日志出现两遍（2026-11-26 首跑看到的就是这种）。只有交互式才加。
    if sys.stdout.isatty():
        sh = logging.StreamHandler(sys.stdout)
        sh.setFormatter(fmt)
        handlers.append(sh)
    log.handlers = handlers
    log.setLevel(logging.INFO)


def run_words(hours: float, limit: int, reg_budget: int, timeout: int) -> tuple[int, float, str]:
    """跑一轮词条卡。返回 (出卡数, 耗时秒, 最后几行输出)。"""
    cmd = [sys.executable, "-u", "-m", "scripts.evidence_words",
           "--hours", "%g" % hours, "--limit", "%d" % limit,
           "--reg", "--reg-budget", "%d" % reg_budget,
           # 定时的卡必须有转发层与画像，否则卡上「转发者画像」永远是 0 号
           # （2026-11-26 用户指出）。代价：每词 +2~4 个转发请求 + <=10 次主页核验。
           "--layers", "2", "--demog", "10"]
    t0 = time.time()
    try:
        p = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True,
                           timeout=timeout, encoding="utf-8", errors="replace")
        out = (p.stdout or "") + (p.stderr or "")
    except subprocess.TimeoutExpired as e:
        out = ((e.stdout or "") if isinstance(e.stdout, str) else "") + "\n[超时 %ds 被切断]" % timeout
    made = sum(1 for ln in out.splitlines() if "→" in ln and ".md" in ln)
    if out.strip():
        for ln in out.rstrip().splitlines()[-12:]:
            log.info("  | %s", ln)
    return made, time.time() - t0, out


def round_once(a) -> None:
    if STOP.exists():
        log.info("看到 data/.words_stop → 本轮不出卡")
        return
    log.info("开始：近 %g 小时 · 最多 %d 个词 · 注册日预算 %d 号", a.hours, a.limit, a.reg_budget)
    made, took, out = run_words(a.hours, a.limit, a.reg_budget, a.timeout)
    log.info("本轮完成：%d 张 · 用时 %.0fs", made, took)
    try:
        from src import heartbeat as HB
        HB.beat("words", items_out=made, took_s=took,
                extra={"hours": a.hours, "limit": a.limit})
    except Exception as e:                                   # noqa: BLE001
        # 不影响出卡，但会让 sched 把 words 判成「很久没动」——要计数
        _safe.skip("words_watch.heartbeat", e)
        log.warning("心跳写入失败（不影响出卡）：%s: %s", type(e).__name__, e)
    # 空转要显眼：连续几轮 0 张，说明候选池或登录态出了问题
    if made == 0:
        log.warning("本轮 0 张：要么候选池没词，要么抓取失败 —— 往上翻上面 12 行输出")
        for ln in out.splitlines()[-6:]:
            if "失败" in ln or "Error" in ln or "error" in ln:
                log.warning("  线索：%s", ln)


def main() -> int:
    ap = argparse.ArgumentParser(description="词条级证据卡常驻（热点覆盖）")
    ap.add_argument("--once", action="store_true", help="只跑一轮就退出（给 bash 循环用）")
    ap.add_argument("--every", type=float, default=1800.0, help="--once 模式外的内部间隔秒")
    ap.add_argument("--hours", type=float, default=12.0, help="候选词回看窗口")
    ap.add_argument("--limit", type=int, default=3, help="每轮最多出几个词条卡")
    ap.add_argument("--reg-budget", type=int, default=12, help="每轮最多核几个号的注册日")
    ap.add_argument("--timeout", type=int, default=1500, help="单轮超时秒")
    a = ap.parse_args()
    _setup_log()

    if a.once:
        round_once(a)
        return 0

    log.info("常驻启动：每 %.0f 分钟一轮 · 近 %g 小时 · 最多 %d 词",
             a.every / 60.0, a.hours, a.limit)
    while True:
        if STOP.exists():
            STOP.unlink(missing_ok=True)
            log.info("收到 data/.words_stop → 退出")
            return 0
        round_once(a)
        log.info("睡 %.0f 秒", a.every)
        time.sleep(a.every)


if __name__ == "__main__":
    raise SystemExit(main())
