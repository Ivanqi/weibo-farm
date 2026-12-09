"""一个进程管两条热搜通道（把 hot_watch 与 hot_stream 合起来）。

## 为什么要合

两条通道其实是同一件事的两半：`hot_watch` 拍**榜单**（每 15 分钟一张，
给「空降/飙升/长尾」用），`hot_stream` 抓**词下实时帖**（每 5 分钟一批，
给打榜信号与图谱用）。它们各自要一个常驻进程、各自登录、各自 sleep，
还都往 `hot_posts` 里写同一批 mid —— 24 小时写 35,389 行、唯一 mid 只有
18,207（重复率 49%，去重已由 `dedup_post_docs()` 兜住）。

合并后：一个进程、一份客户端、一个节流表、两条节奏（15 分钟拍榜 / 5 分钟抓帖），
进程数 10 → 9。子任务仍然各自 `python -m` 起独立进程，**互不拖死**
（一个 403 不该把另一个也带下去），但退出、看门狗、日志只剩一处。

## 用法

    bash scripts/daemons.sh start hot      # 常驻（内部按节奏跑两个子任务）
    "$PY" -m scripts.hot_all --once        # 立刻各跑一次（调试用）
    touch data/.hot_stop                   # 优雅退出（本轮子任务跑完再退）
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from src import safe

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

STOP = ROOT / "data" / ".hot_stop"
PY = sys.executable

SNAP_EVERY = int(os.environ.get("HOT_SLEEP", "900"))          # 拍榜节奏
STREAM_EVERY = int(os.environ.get("HOT_STREAM_EVERY", "300"))  # 抓帖节奏
SNAP_LIMIT = os.environ.get("HOT_LIMIT", "60")
SNAP_COLLECT = os.environ.get("HOT_COLLECT", "6")
# 每轮抓多少个词条的帖。12 → 20（2026-12-09）：近 12 小时榜上 879 个词条，
# 而我们只给 12 个抓了帖 —— `hot_posts` 里够 8 帖的词条只有 11 个，
# 这是「一天只出 8 张 buzz 卡」的根因（判据/冷却都是第二层）。
# 成本：20 词 × 1 页 = 20 请求 ≈ 192 秒（hot 车道 0.104 qps），仍在 300 秒周期内。
STREAM_TOP = os.environ.get("HOT_STREAM_TOP", "20")
# 领域哨点：每轮额外直搜 N 个词（不看榜，见 src/sentinel.py）。
# 成本 1 请求/词；默认 8 → 约 +8 请求/轮（hot 车道 5%）。
STREAM_SENTINEL = os.environ.get("HOT_STREAM_SENTINEL", "8")


def _run(mod: str, args: list[str], timeout: float) -> int:
    """跑一个子任务；失败只记日志，不打断循环。"""
    cmd = [PY, "-u", "-m", mod] + args
    try:
        r = subprocess.run(cmd, cwd=str(ROOT), timeout=timeout,
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace")
    except subprocess.TimeoutExpired:
        print("  [%s] 超时 %.0fs，跳过" % (mod, timeout))
        return 1
    out = ((r.stdout or "") + (r.stderr or "")).strip()
    # 2026-12-03：原来只打印最后 4 行，导致「出榜续跟」「额度重分配」这类**中间行**
    # 永远进不了日志 —— 我在 daemons/hot.log 里找它找了半小时，明明跑了却查不到
    # （不是缓冲问题：cmd 本来就带 -u，是这里把行丢了）。
    # 规则：含关键标记的行一律保留，再补最后 4 行。
    _KEY = ("出榜续跟", "热榜取词", "额度重分配", "去重", "失败", "Traceback", "Error", "跳过")
    lines = out.splitlines()
    keep = [ln for ln in lines if any(k in ln for k in _KEY)]
    tail = [ln for ln in lines[-4:] if ln not in keep]
    for line in keep + tail:
        print("  " + line)
    return r.returncode


def beat(n_snap: int = 0, n_stream: int = 0, items: int | None = 0,
         err: bool = False) -> None:
    try:
        from src import heartbeat as HB
        HB.beat("hot", items_out=(None if items is None else int(items)), ok=not err,
                extra={"snap": int(n_snap), "stream": int(n_stream)})
    except Exception as e:
        safe.skip(__file__, e)
        pass


def main() -> int:
    once = "--once" in sys.argv
    last_snap = 0.0
    last_stream = 0.0
    print("hot_all 起来：拍榜每 %ds / 抓帖每 %ds" % (SNAP_EVERY, STREAM_EVERY))
    while True:
        if STOP.exists():
            print("看到 data/.hot_stop → 退出")
            try:
                STOP.unlink()
            except OSError as e:
                safe.skip(__file__, e)
                pass
            return 0
        now = time.time()
        n_snap = n_stream = 0
        # 子任务「按计划跳过」（拍榜不足 14 分钟、抓帖全被去重）也是 rc=0，
        # 不能算零产出/失败 —— 否则 sched 会把正常节流报成「上一轮失败」。

        # 先抓帖（便宜、快），再拍榜（贵、慢）：让便宜的节奏不被贵的拖垮
        if once or now - last_stream >= STREAM_EVERY:
            rc = _run("scripts.hot_stream",
                      ["--top", STREAM_TOP, "--pages", "1", "--write",
                       "--sentinel", STREAM_SENTINEL], timeout=1200)
            last_stream = time.time()
            if rc == 0:
                n_stream = 1
        if once or now - last_snap >= SNAP_EVERY:
            # 2026-12-05：timeout 300 秒不够 —— 带 --collect 时拍榜+采集会超过 5 分钟，
            # 子进程被杀后 rc≠0、又不打日志，表现成「一小时没拍过快照」且无人发现。
            rc = _run("scripts.hot_watch",
                      ["--limit", SNAP_LIMIT, "--collect", SNAP_COLLECT], timeout=900)
            last_snap = time.time()
            if rc == 0:
                n_snap = 1
            else:
                print("拍榜失败 rc=%s（超时或异常，下一轮 %ds 后重试）" % (rc, SNAP_EVERY))
        # items_out 用「跑成的子任务数」而不是条文数：节流跳过与去重跳过都算跑成。
        # 2026-11-29：**两个子任务都还没到点**时不写条目数（items=None），
        # 否则这个 20 秒一圈的轮询每轮都记「0 产出」，zero_streak 立刻到 3，
        # sched 把「正常等待下一次拍榜」报成「上一轮失败」（实测 history 20 条全 0）。
        if n_snap + n_stream == 0:
            beat(0, 0, items=None, err=False)
        else:
            beat(n_snap, n_stream, items=(n_snap + n_stream), err=False)
        if once:
            return 0
        time.sleep(20)


if __name__ == "__main__":
    raise SystemExit(main())
