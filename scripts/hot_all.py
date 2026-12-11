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

# 行缓冲（2026-12-11）。常驻是 `nohup … >> hot.log`，stdout 落文件时 Python 用
# **块缓冲**：几行日志能在缓冲区里躺十几分钟。于是「拍榜失败 rc=…」这种关键失败
# 看不见，表现成 `hot_items` 停在 20:14 一小时、日志里还停在「hot_all 起来」。
# 排障必须能实时看到子任务结果，否则只能靠猜。
try:
    sys.stdout.reconfigure(line_buffering=True)
    sys.stderr.reconfigure(line_buffering=True)
except Exception as _e:                                  # noqa: BLE001
    safe.skip(__file__, _e)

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
STREAM_TOP = int(os.environ.get("HOT_STREAM_TOP", "18"))
# 领域哨点：每轮额外直搜 N 个词（不看榜，见 src/sentinel.py）。
# 成本 1 请求/词；默认 8 → 约 +8 请求/轮（hot 车道 5%）。
STREAM_SENTINEL = os.environ.get("HOT_STREAM_SENTINEL", "6")
# 实体层采集（2026-12-10 用户批准）：不靠词条，靠「谁」去搜。
# 一件热门事会被切成几十上百个词条（纽约厨师 7 天 267 个），榜单抓取永远追不全；
# 这里每 ENTITY_EVERY 秒挑 N 个「语料里在聊、还没当过搜索词」的话题标签直搜。
# 成本：N 次搜索 + 1.5 秒间隔 ≈ 15~40 秒，走 hot 车道。
# 2026-12-10 夜：**默认关**。挂上当晚实测它会卡在 hot 车道排队（一轮 300 秒只有
# 36 个请求，抓帖先吃掉大半），260 秒都回不来，于是 hot_all 每轮超时被重启。
# 明天按三条改完再开：①ENTITY_EVERY 1800 / --n 5 ②给 entity 独立车道
# ③先空转验 rc 口径。（不要只把这里调大就开 —— 排队问题不在频率。）
ENTITY_EVERY = int(os.environ.get("HOT_ENTITY_EVERY", "1800"))
ENTITY_N = int(os.environ.get("HOT_ENTITY_N", "5"))
# 配额账（2026-12-10 实测）：hot 车道 0.12 qps → 一个 300 秒周期只有 **36 个请求**。
# stream 25 + sentinel 8 + entity 8 = 41 > 36 → 一轮跑不完，日志表现为「抓帖永远停在
# 第 10 个词」、心跳 timeout。所以把 stream 降回 18、sentinel 降到 6：
# 18 + 6 + 8 = 32 ≤ 36，留 4 个余量给重试。要加词先加配额，别加词。


def _run(mod: str, args: list[str], timeout: float, env: dict | None = None) -> int:
    """跑一个子任务；失败只记日志，不打断循环。

    **2026-12-10：跑的时候必须继续心跳。** 原来是 `subprocess.run` 阻塞等结果，
    期间没有任何 beat —— 实体子任务（entity 车道 0.02 qps，5 个请求 + 搜索 ≈ 4~6 分钟）
    一跑，hot 的心跳就断 4~6 分钟，守护判 stale 直接重启，子任务被杀又从头来，
    日志表现成「→ 实体子任务 开始」紧跟「hot_all 起来」，永远跑不完。
    拍榜（15 分钟一张）同样有这个问题，只是以前恰好没超过阈值。
    改法：Popen + 每 KEEPALIVE 秒打一次心跳（items=None，不污染零产出计数）。
    """
    cmd = [PY, "-u", "-m", mod] + args
    keepalive = float(os.environ.get("HOT_KEEPALIVE_S", "45"))
    t0 = time.time()
    # 子进程输出写**文件**而不是 PIPE（2026-12-11）。用 PIPE + 轮询 `poll()` 时，
    # 子进程一旦写出超过管道缓冲（Windows 约 64 KB）就会**阻塞在 write 上**，
    # 而父进程要等它退出才去 `communicate()` → 互相等死，只能靠 timeout 杀。
    # 现场表现：`hot_all` 心跳每 45 秒照打（保活线程），但热点日志十几分钟不前进，
    # 手动跑同一个子任务只要 365 秒。写文件既不会阻塞，也能 `tail` 实时看。
    logf = ROOT / "data" / "daemons" / ("sub_%s.log" % mod.rsplit(".", 1)[-1])
    try:
        logf.parent.mkdir(parents=True, exist_ok=True)
        fh = open(logf, "w", encoding="utf-8", errors="replace")
    except OSError as e:
        safe.skip(__file__, e)
        fh = None
    try:
        _env = dict(os.environ, **(env or {}))
        proc = subprocess.Popen(cmd, cwd=str(ROOT), env=_env,
                                stdout=(fh or subprocess.DEVNULL),
                                stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8", errors="replace")
    except OSError as e:
        safe.skip(__file__, e)
        print("  [%s] 起不来：%s" % (mod, e))
        return 1
    last_beat = time.time()
    timed_out = False
    while True:
        if proc.poll() is not None:
            break
        if time.time() - t0 > timeout:
            timed_out = True
            proc.kill()
            break
        time.sleep(1.0)
        if time.time() - last_beat >= keepalive:
            # items=None：这不是一轮的产出，只是"我还活着"，不能冲掉零产出口径
            beat(0, 0, items=None, err=False)
            last_beat = time.time()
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
        print("  [%s] 超时 %.0fs，跳过（已跑 %.0fs，明细见 %s）"
              % (mod, timeout, time.time() - t0, logf.name))
        return 1
    # 143 = 128+15(SIGTERM)：子进程被外部杀掉（daemons restart / taskkill /T 会连子进程一起杀）。
    # 这不是子任务失败，不该记「失败」——本机 2026-12-10 就因为这条把重启当成失败刷进日志。
    if proc.returncode == 143:
        print("  [%s] 被外部终止（重启/停止），不计失败" % mod)
        return 0
    out = (out or "").strip()
    # 2026-12-03：原来只打印最后 4 行，导致「出榜续跟」「额度重分配」这类**中间行**
    # 永远进不了日志 —— 我在 daemons/hot.log 里找它找了半小时，明明跑了却查不到
    # （不是缓冲问题：cmd 本来就带 -u，是这里把行丢了）。
    # 规则：含关键标记的行一律保留，再补最后 4 行。
    _KEY = ("出榜续跟", "热榜取词", "额度重分配", "去重", "失败", "Traceback", "Error",
            "跳过", "实体", "选中", "搜到", "写库", "本轮")
    lines = out.splitlines()
    keep = [ln for ln in lines if any(k in ln for k in _KEY)]
    tail = [ln for ln in lines[-4:] if ln not in keep]
    for line in keep + tail:
        print("  " + line)
    return proc.returncode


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
    last_entity = 0.0
    print("hot_all 起来：拍榜每 %ds / 抓帖每 %ds / 实体每 %ds" % (
        SNAP_EVERY, STREAM_EVERY, ENTITY_EVERY))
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
        n_snap = n_stream = n_entity = 0
        # 子任务「按计划跳过」（拍榜不足 14 分钟、抓帖全被去重）也是 rc=0，
        # 不能算零产出/失败 —— 否则 sched 会把正常节流报成「上一轮失败」。

        # **拍榜可以被饿死**（2026-12-11 实锤）：一轮里 stream 1200 秒 + 实体 900 秒，
        # 两个都超时就是 35 分钟，而拍榜排在最后 —— 只要一轮被外部重启打断，
        # 拍榜永远轮不到。表现：`hot_posts` 一直新鲜（stream 在写），
        # `hot_items`/`.hot_snap` 停在几小时前，而 `sched` 仍报 `hot ok`（心跳来自保活）。
        # 所以：拍榜一旦逾期就**提到最前面**跑，并把它逾期这件事打进日志。
        overdue_snap = (not once) and (now - last_snap >= SNAP_EVERY * 1.6)
        if overdue_snap:
            if last_snap:
                print("  ⚠ 距上次拍榜 %d 分钟（>1.6 个周期），本轮先拍榜"
                      % int((now - last_snap) / 60))
            else:
                print("  ⚠ 本进程还没拍过榜，本轮先拍榜")
        if once or overdue_snap or now - last_snap >= SNAP_EVERY:
            # 2026-12-05：timeout 300 秒不够 —— 带 --collect 时拍榜+采集会超过 5 分钟，
            # 子进程被杀后 rc≠0、又不打日志，表现成「一小时没拍过快照」且无人发现。
            rc = _run("scripts.hot_watch",
                      ["--limit", SNAP_LIMIT, "--collect", SNAP_COLLECT], timeout=900)
            last_snap = time.time()
            if rc == 0:
                n_snap = 1
            else:
                print("拍榜失败 rc=%s（超时或异常，下一轮 %ds 后重试）" % (rc, SNAP_EVERY))

        # 先抓帖（便宜、快），再拍榜（贵、慢）：让便宜的节奏不被贵的拖垮
        if once or now - last_stream >= STREAM_EVERY:
            rc = _run("scripts.hot_stream",
                      ["--top", str(STREAM_TOP), "--pages", "1", "--write",
                       "--sentinel", str(STREAM_SENTINEL)], timeout=1200)
            last_stream = time.time()
            if rc == 0:
                n_stream = 1
        if (ENTITY_EVERY > 0 or once) and (once or now - last_entity >= ENTITY_EVERY):
            print("  → 实体子任务 开始（--n %d）" % ENTITY_N)
            rc = _run("scripts.entity_stream",
                      ["--n", str(ENTITY_N), "--write"], timeout=900,
                      env={"WF_LANE": "entity"})
            print("  → 实体子任务 结束 rc=%s" % rc)
            last_entity = time.time()
            if rc == 0:
                n_entity = 1

        # items_out 用「跑成的子任务数」而不是条文数：节流跳过与去重跳过都算跑成。
        # 2026-11-29：**两个子任务都还没到点**时不写条目数（items=None），
        # 否则这个 20 秒一圈的轮询每轮都记「0 产出」，zero_streak 立刻到 3，
        # sched 把「正常等待下一次拍榜」报成「上一轮失败」（实测 history 20 条全 0）。
        if n_snap + n_stream + n_entity == 0:
            beat(0, 0, items=None, err=False)
        else:
            beat(n_snap, n_stream, items=(n_snap + n_stream + n_entity), err=False)
        if once:
            return 0
        time.sleep(20)


if __name__ == "__main__":
    raise SystemExit(main())
