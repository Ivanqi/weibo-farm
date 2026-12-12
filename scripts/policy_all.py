"""政策文本每日增量常驻（把「每天 23:10 的定时任务」变成后台服务）。

## 为什么要改

原来是 DSH 的定时任务：每天 23:10 由人/调度器触发一次。实际后果（2026-12-12 实测）：
`monitor.policy` 最新一条的 `fetched_at` 停在 **12-07**，五天一格没进 ——
定时任务没跑没人知道，因为没有心跳、没有数据面判据（R2：空与失败不可区分）。

常驻化以后：
- 每轮跑三段（热词增量 / 正文解析 / 连回废止），**跑完写一条运行记录**
  `monitor.policy_runs`（`_id` = 东八区日期）。
- 心跳写 `policy`（`items_out` = 本轮入库条数；0 命中按 R7 记 None，
  因为「政策库只到国务院层面，今天没命中」是正常，不是空转）。
- `scripts/sched.py` 的探针查 `policy_runs.at`（36 小时没记录 = 没跑），
  **不是**查 `policy.fetched_at` —— 后者在「跑了但 0 命中」时不会变，
  会把「正常空跑」误报成停摆。

## 用法

    bash scripts/daemons.sh start policy      # 常驻
    "$PY" -m scripts.policy_all --once        # 立刻跑一轮（调试）
    touch data/.policy_stop                   # 优雅退出（本轮跑完再退）
"""
from __future__ import annotations

import datetime as dt
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import safe                                          # noqa: E402
from src import subrun                                        # noqa: E402

try:                                                          # 行缓冲：nohup 落文件时默认块缓冲
    sys.stdout.reconfigure(line_buffering=True)
    sys.stderr.reconfigure(line_buffering=True)
except Exception as _e:                                        # noqa: BLE001
    safe.skip(__file__, _e)

STOP = ROOT / "data" / ".policy_stop"

# 每天几点跑（东八区）。23:10 是原来定时任务的时间，沿用，避免和白天交互抢配额。
AT = os.environ.get("POLICY_AT", "23:10")
HOT_N = int(os.environ.get("POLICY_HOT_N", "10"))             # 取当日热搜前 N 个词
PER_N = int(os.environ.get("POLICY_PER_N", "8"))              # 每个词取几条
BODIES = int(os.environ.get("POLICY_BODIES", "12"))           # 每轮补几条正文
KEEPALIVE = float(os.environ.get("POLICY_KEEPALIVE_S", "45"))

RE_INS = re.compile(r"入库 (\d+) 条")
RE_HIT = re.compile(r"命中 (\d+) / (\d+) 个词")
RE_BODY = re.compile(r"抓到正文 (\d+) / (\d+) 条")
RE_REPEAL = re.compile(r"连回 (\d+) · 建骨架 (\d+)")


def beat(items: int | None = None, ok: bool = True, extra: dict | None = None) -> None:
    """写心跳。绝不因心跳失败影响业务。"""
    try:
        from src import heartbeat as HB
        HB.beat("policy", items_out=(None if items is None else int(items)), ok=ok,
                extra=extra or {})
    except Exception as e:                                    # noqa: BLE001
        safe.skip(__file__, e)


def _cst_now() -> dt.datetime:
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=8)))


def due_today(now: dt.datetime | None = None) -> float:
    """**今天**该跑的时刻（epoch）。已经过了也照样返回今天的那个点（不滚动到明天）。"""
    now = now or _cst_now()
    hh, mm = (int(x) for x in AT.split(":"))
    return now.replace(hour=hh, minute=mm, second=0, microsecond=0).timestamp()


def next_due(now: dt.datetime | None = None) -> float:
    """下一次该跑的时刻（epoch）：过了今天那个点就顺延到明天。"""
    now = now or _cst_now()
    t = due_today(now)
    return t if t > now.timestamp() else t + 86400


def _day(now: dt.datetime | None = None) -> str:
    return (now or _cst_now()).strftime("%Y-%m-%d")


def _record(day: str, hits: int, n_words: int, ins: int, bodies: int,
            n_bodies: int, repeals: int) -> None:
    """写运行记录（探针看这条，不看 `policy.fetched_at` —— 0 命中时它不会变）。

    `hit=0` 也要写：那正是「跑了但今天没有新政策」，与「没跑」必须能区分（R2）。
    """
    try:
        from src.mongo_store import MongoStore, default_db, default_uri
        db = MongoStore(default_uri(), default_db()).client["monitor"]
        db["policy_runs"].update_one(
            {"_id": day},
            {"$set": {"at": dt.datetime.now(dt.timezone.utc).replace(tzinfo=None),
                      "hits": int(hits), "n_words": int(n_words), "ins": int(ins),
                      "bodies": int(bodies), "n_bodies": int(n_bodies),
                      "repeals": int(repeals)}},
            upsert=True)
    except Exception as e:                                    # noqa: BLE001
        safe.skip(__file__, e)
        print("  ⚠ 运行记录没写成（不影响下一轮）：%r" % (e,))


def run_round() -> int:
    """跑一轮三段，返回入库总数。每段失败只记日志，后面的段照跑。"""
    print("政策增量开始（%s）：--hot %d --n %d / --bodies %d / --link-repeals"
          % (_day(), HOT_N, PER_N, BODIES))
    beat(items=None, extra={"stage": "hot"})

    rc1, out1 = subrun.run("scripts.policy_fetch",
                           ["--hot", str(HOT_N), "--n", str(PER_N), "--write"],
                           timeout=900, logname="policy_hot", keepalive=KEEPALIVE,
                           on_keepalive=lambda: beat(items=None, extra={"stage": "hot"}))
    m_hit = RE_HIT.search(out1 or "")
    m_ins = RE_INS.search(out1 or "")
    hits = int(m_hit.group(1)) if m_hit else 0
    n_words = int(m_hit.group(2)) if m_hit else 0
    ins = int(m_ins.group(1)) if m_ins else 0
    subrun.echo(out1, ("命中", "入库", "检索失败", "Traceback", "Error"))
    print("  ← 热词增量：命中 %d/%d · 入库 %d（rc=%s）" % (hits, n_words, ins, rc1))

    rc2, out2 = subrun.run("scripts.policy_fetch",
                           ["--bodies", str(BODIES), "--write"],
                           timeout=1500, logname="policy_bodies", keepalive=KEEPALIVE,
                           on_keepalive=lambda: beat(items=None, extra={"stage": "bodies"}))
    m_b = RE_BODY.search(out2 or "")
    n_bodies = int(m_b.group(1)) if m_b else 0
    subrun.echo(out2, ("抓到正文", "正文为空", "抓正文失败", "Traceback", "Error"))
    print("  ← 正文解析：%d 条（rc=%s）" % (n_bodies, rc2))

    rc3, out3 = subrun.run("scripts.policy_fetch", ["--link-repeals", "--write"],
                           timeout=600, logname="policy_repeals", keepalive=KEEPALIVE,
                           on_keepalive=lambda: beat(items=None, extra={"stage": "repeals"}))
    m_r = RE_REPEAL.search(out3 or "")
    repeals = int(m_r.group(1)) if m_r else 0
    subrun.echo(out3, ("连回", "骨架", "Traceback", "Error"))
    print("  ← 连回废止：%d 部（rc=%s）" % (repeals, rc3))

    _record(_day(), hits, n_words, ins, n_bodies, BODIES, repeals)
    # items_out：入库 >0 才算有产出；0 命中是**正常**（政策库只含国务院层面），记 None（R7）
    beat(items=(ins if ins > 0 else None),
         ok=(rc1 == 0 or rc2 == 0 or rc3 == 0),
         extra={"hits": hits, "n_words": n_words, "ins": ins,
                "bodies": n_bodies, "repeals": repeals})
    print("政策增量结束：热词命中 %d/%d · 入库 %d · 正文 %d · 连回 %d"
          % (hits, n_words, ins, n_bodies, repeals))
    return ins


def _ran_today() -> bool:
    """今天已经跑过一轮了吗（查运行记录，不只靠进程内存）。

    进程重启或按 R3 重载之后，内存里的 `last_day` 是空的 —— 若只看内存，
    23:30 重启就会**当天再跑一遍**（三段加起来要几十分钟，纯浪费）。
    """
    try:
        from src.mongo_store import MongoStore, default_db, default_uri
        db = MongoStore(default_uri(), default_db()).client["monitor"]
        return db["policy_runs"].find_one({"_id": _day()}) is not None
    except Exception as e:                                    # noqa: BLE001
        safe.skip(__file__, e)
        return False


def main() -> int:
    once = "--once" in sys.argv
    print("policy_all 起来：每天 %s 跑一轮（--hot %d / --bodies %d）" % (AT, HOT_N, BODIES))
    # 今天已经跑过就不再补跑（重载/重启不该重复付费）
    last_day = _day() if _ran_today() else ""
    if last_day:
        print("今天（%s）已经跑过一轮，等下一个 %s" % (last_day, AT))
    while True:
        if STOP.exists():
            print("看到 data/.policy_stop → 退出")
            try:
                STOP.unlink()
            except OSError as e:
                safe.skip(__file__, e)
            return 0
        now = _cst_now()
        day = now.strftime("%Y-%m-%d")
        if once:
            run_round()
            return 0
        # 双重保险：今天该跑了（过点）且今天还没跑过。进程重启不重复跑，也不漏当天。
        if day != last_day and now.timestamp() >= due_today(now):
            run_round()
            last_day = _day()
        else:
            beat(items=None, extra={"waiting": "下一次 %s" % (
                dt.datetime.fromtimestamp(next_due(now)).strftime("%m-%d %H:%M"))})
        time.sleep(60)


if __name__ == "__main__":
    raise SystemExit(main())
