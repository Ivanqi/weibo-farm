"""把当天的评论额度补满 —— 让「一天 5 条」不再靠人盯着。

## 为什么要这个

用户的要求是：工作日 9 点前、18 点后，周末全天，**一天要发够 5 条评论**。
但 `src/cli run --limit N` 是个「一次跑完就退」的命令，而且：

- `antiban.pacing.burst_limit=2`：连发 2 条必须长休息（十几分钟），所以一轮最多推进 2 条；
- `content.comment_probability`：每条目标还有概率被当作「只浏览」跳过；
- 早上那次很容易遇到「热榜取词 0 个」或两次都随机跳过 —— 那天就只发了 1 条。

所以需要一个**幂等的补额入口**：谁叫我（定时任务、手工）都行，它只做一件事 ——
看今天还差几条，还差且在活跃时段，就带着 `--limit 剩余条数` 去跑一轮。

## 设计

- `--target`（默认取 config 的 `antiban.health.warmup_daily_comment`，现在 5）
- 只统计 `act=True` 的账号（采集号不参与互动）
- 不在活跃时段就直接返回 0：工作日 `[[6,9],[18,24]]`，周末 `[[0,24]]`（见 `runner.active_ranges`）
- `--force-hours` 可越过时段（手工调试用）
- 退出码：0 = 已满额或无需动作；1 = 跑了一轮但没发出去（便于定时任务里看出来）

用法：
    "$PY" -u -m scripts.fill_comments            # 补到今天的额度
    "$PY" -u -m scripts.fill_comments --dry      # 只看还差几条
"""
from __future__ import annotations

import argparse
import os
import random
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("WF_LANE", "act")   # 跨进程请求配额的车道

from src.config import load                          # noqa: E402
from src.runner import active_ranges, _in_active_hours  # noqa: E402
from src.antiban import AccountStore                 # noqa: E402
from src import safe

LOCK = ROOT / "data" / ".fill_comments.lock"

# 开跑前的抖动区间（秒）。整点冷会话直接发，403 概率最高。
WARMUP_JITTER = (20.0, 60.0)


def _locked() -> bool:
    """同一个时间只允许一个补额进程 —— 两个进程同时发会互相把 burst 计数搞乱。"""
    try:
        pid = int(LOCK.read_text().strip() or 0)
    except Exception:  # noqa: BLE001
        return False
    if not pid:
        return False
    try:
        os.kill(pid, 0)          # 只探活，不发信号
        return True
    except OSError:
        return False


def today_done(cfg) -> tuple[int, int]:
    """返回 (已发条数, 目标条数)。只算会互动的账号。"""
    store = AccountStore(cfg.path("data/accounts.json"))
    target = int(os.environ.get("COMMENT_DAILY_TARGET")
                 or cfg.get("antiban.health.warmup_daily_comment", 5))
    done = 0
    for st in store.accounts.values():
        if getattr(st, "archived", False) or not getattr(st, "act", True):
            continue
        st.roll()                                    # 跨天要先把 daily_comment 归零
        done += int(st.daily_comment or 0)
    return done, target


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", type=int, default=0, help="今日目标条数（默认取 config）")
    ap.add_argument("--dry", action="store_true", help="只打印还差几条，不真的执行")
    ap.add_argument("--force-hours", action="store_true", help="无视活跃时段")
    ap.add_argument("--no-warmup", action="store_true",
                    help="不做开跑前抖动（调试用；正式补额别关）")
    args = ap.parse_args(argv)

    cfg = load()
    done, target = today_done(cfg)
    if args.target:
        target = args.target
    left = max(0, target - done)

    ranges = active_ranges(cfg)
    in_hours = _in_active_hours(cfg)
    print(f"今日评论 {done}/{target} · 还差 {left} 条 · 活跃时段 {ranges} · "
          f"{'在' if in_hours else '不在'}时段")

    if left <= 0:
        print("额度已满，今天不用再发了")
        return 0
    if not in_hours and not args.force_hours:
        print("不在活跃时段（工作日 6-9 / 18-24，周末全天），等下一个窗口")
        return 0
    if args.dry:
        return 0
    if _locked():
        print("已有补额进程在跑，本次跳过")
        return 0

    cmd = [sys.executable, "-u", "-m", "src.cli", "run",
           "--live", "--yes", "--limit", str(left)]
    if args.force_hours:
        cmd.append("--force-hours")

    # 开跑前抖一下再动手（2026-12-09）。
    # 根因：补额窗口是「到点就跑」，第一条评论在进程启动 30 秒内就发出去，
    # 此时会话是冷的、且同一个 Cookie 正被 monitor/cascade 共用 —— 403 概率最高。
    # 真人也不会一到 18:00 整点就发，会先刷一会儿再留言。
    if not args.no_warmup:
        jitter = random.uniform(*WARMUP_JITTER)
        print(f"预热：先等 {jitter:.0f} 秒（避免整点冷会话直接发）")
        time.sleep(jitter)

    print("→", " ".join(cmd[2:]))
    LOCK.write_text(str(os.getpid()), encoding="utf-8")
    try:
        rc = subprocess.call(cmd, cwd=str(ROOT))
    finally:
        try:
            LOCK.unlink()
        except OSError as e:
            safe.skip(__file__, e)
            pass
    after, _ = today_done(cfg)
    print(f"跑完：今日评论 {after}/{target}")
    if after <= done:
        print("这一轮没发出去（被 pacing 跳过或目标不足），下一次窗口再补")
        return 1
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
