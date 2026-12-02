"""常驻进程巡检服务（把「每小时人工看一遍」变成后台进程）。

## 为什么要它

巡检原先靠 plan 里的定时提醒，每小时由人（或我）跑一次 `daemons.sh ensure --reload`
再看表。问题有三个：
1. **人不在就没人看**——2026-11-21 断过 8 小时 40 分就是这么来的；
2. **看到也不留痕**——补启了谁、为什么 stale、水位到哪，全在对话里，事后无法追溯；
3. **异常静默**——`hot_posts` 写库失败那次，日志里只有一行括号，巡检脚本照样打「常驻正常」。

这个服务每 `--interval` 秒做一轮，只做三件事：**看表 → 按规则动手 → 写清楚做了什么**。

## 动作规则（与人工巡检的纪律一致）

| 现象 | 动作 |
|---|---|
| 进程显示「停了」 | `daemons.sh start <名>`（顺带清 `.xxx_stop` 残留） |
| 「代码」列是「⚠ N 个文件更新」 | `daemons.sh restart <名>`（跑旧代码是本项目最高频事故源） |
| 热搜快照超过 `HOT_STALE` 秒 | `daemons.sh restart hot`，再验一张新快照 |
| monitor 停了 | 顺带看 `monitor.log` 尾部有没有 `ok: -100` / `login: false`，有就记 `LOGIN_DEAD`（不自动扫码） |

## 日志（三份，各有用途）

- `data/daemons/patrol.log`   人读：每轮一行结论 + 每个动作一行；8 MB 自动轮转成 `.1`
- `data/patrol/rounds.jsonl`  机读：每轮一条 JSON（完整状态表 / 动作 / 水位 / 耗时 / 异常栈）
- `monitor.heartbeat`         `bash scripts/sched.sh status` 能看到 `patrol` 在不在
- `data/.patrol_alarm`        连续 `ALARM_AFTER` 轮出错才写（写清原因），成功后自动删

## 用法

```bash
python -m scripts.patrol --start      # 后台起（写 pidfile，nohup 脱离）
python -m scripts.patrol --stop
python -m scripts.patrol --status
python -m scripts.patrol --once       # 跑一轮就退（改完代码先这么验）
python -m scripts.patrol --once --dry # 只看要做什么，不动手
```
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

PIDFILE = ROOT / "data" / ".patrol.pid"
STOPFILE = ROOT / "data" / ".patrol_stop"
ALARM = ROOT / "data" / ".patrol_alarm"
HUMAN_LOG = ROOT / "data" / "daemons" / "patrol.log"
JSONL = ROOT / "data" / "patrol" / "rounds.jsonl"
MON_LOG = ROOT / "data" / "daemons" / "monitor.log"

INTERVAL = 600.0          # 一轮间隔
HOT_STALE = 1200.0        # 热搜快照超过这么久算卡住（人工巡检门槛 20 分钟）
HUMAN_MAX = 8 * 1024 * 1024
ALARM_AFTER = 3           # 连续 3 轮异常才报警，避免偶发抖动刷屏
TOPICS = ("monitor", "cascade", "hot", "event", "threads", "comments",
          "cards", "words", "cprobe")   # 巡检对象（不含自己）

RE_ROW = re.compile(r"^([a-z][a-z0-9_]*)\s+(在跑|停了)\s+(\S.*)?$")
# 表里的名字与 `daemons.sh start/restart` 认的名字不是一套：表用进程名（含后缀），
# 启停用短名。第一次只按短名匹配 → 只认出 5 个（monitor/comments/cards/words/cprobe），
# cascade/hot/event/threads 全部漏掉，白打印「5/9 在跑」。
ALIAS = {"cascade_watch": "cascade", "hot_all": "hot",
         "event_sweep": "event", "deep_threads": "threads"}
RE_POSTS = re.compile(r"posts\s+最新\s+(\d{2}-\d{2} \d{2}:\d{2})")
RE_SNAP = re.compile(r"热搜快照\s+(\d{2}-\d{2} \d{2}:\d{2}:\d{2})")
RE_LOGIN = re.compile("\"ok\":\\s*-100|login[\"']?\\s*[:=]\\s*[Ff]alse|passport/sso/signin")


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def log(msg: str) -> None:
    HUMAN_LOG.parent.mkdir(parents=True, exist_ok=True)
    try:
        if HUMAN_LOG.exists() and HUMAN_LOG.stat().st_size > HUMAN_MAX:
            HUMAN_LOG.replace(HUMAN_LOG.with_suffix(".log.1"))
    except OSError:
        pass
    line = "[%s] %s" % (_now(), msg)
    print(line, flush=True)
    try:
        with HUMAN_LOG.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def sh(args: list[str], timeout: float = 180.0) -> tuple[int, str]:
    """跑一段命令，永远返回 (rc, 输出)，不抛异常（巡检自己不许把巡检搞崩）。"""
    try:
        # 2026-12-01：patrol 自己是 detached（无控制台）进程，它再起 `bash daemons.sh start`
        # 时 Windows 会给子进程**新分配一个控制台窗口** —— 这就是「每 10 分钟弹一个黑窗」的
        # 最后来源（任务已经改成 VBS 隐藏启动了，patrol 重启常驻时仍会闪）。
        # CREATE_NO_WINDOW 让子进程不分配控制台；它不影响 bash 内部再 nohup 的子进程（那些
        # 保持脱离，日志照旧进 data/daemons/*.log）。
        _flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        p = subprocess.run(args, cwd=str(ROOT), capture_output=True, text=True,
                           timeout=timeout, encoding="utf-8", errors="replace",
                           creationflags=_flags)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except Exception as e:                                   # noqa: BLE001
        return -1, "%s: %s" % (type(e).__name__, e)


def daemons(cmd: str, name: str = "") -> tuple[int, str]:
    args = ["bash", "scripts/daemons.sh", cmd] + ([name] if name else [])
    return sh(args)


def parse_table(text: str) -> tuple[dict, dict]:
    """从 `daemons.sh status` 里抠出状态表与水位。表里还会混着配速表，只能按行匹配。"""
    rows: dict[str, dict] = {}
    for raw in text.splitlines():
        m = RE_ROW.match(raw.strip())
        if not m:
            continue
        name, state, code = m.group(1), m.group(2), (m.group(3) or "").strip()
        name = ALIAS.get(name, name)
        if name not in TOPICS:
            continue
        rows[name] = {"state": state, "code": code or "-",
                      "stale": code.startswith("⚠")}
    water = {}
    if m := RE_POSTS.search(text):
        water["posts"] = m.group(1)
    if m := RE_SNAP.search(text):
        water["snap"] = m.group(1)
    return rows, water


def snap_age(water: dict) -> float | None:
    s = water.get("snap")
    if not s:
        return None
    try:
        t = datetime.strptime("%d-%s" % (datetime.now().year, s), "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None
    return max(0.0, (datetime.now() - t).total_seconds())


def monitor_login_dead() -> bool:
    try:
        if not MON_LOG.exists():
            return False
        tail = MON_LOG.read_text(encoding="utf-8", errors="replace")[-4000:]
        return bool(RE_LOGIN.search(tail))
    except OSError:
        return False


def act(rows: dict, water: dict, dry: bool) -> list[dict]:
    """按规则动手。每个动作都返回一条可入 JSONL 的记录（含 rc 与输出尾部）。"""
    done: list[dict] = []
    for name in TOPICS:
        r = rows.get(name)
        if not r:
            continue
        if r["state"] == "停了":
            stopfile = ROOT / "data" / (".%s_stop" % name)
            if stopfile.exists():
                log("  %s 有停止标记 %s，清掉再起" % (name, stopfile.name))
                if not dry:
                    try:
                        stopfile.unlink()
                    except OSError:
                        pass
            if dry:
                log("  [dry] 会补启 %s" % name)
                done.append({"action": "start", "name": name, "dry": True})
                continue
            rc, out = daemons("start", name)
            ok = rows.get(name, {}).get("state") == "在跑"
            log("  %s 补启 rc=%s %s" % (name, rc, out.strip().splitlines()[-1] if out.strip() else ""))
            done.append({"action": "start", "name": name, "rc": rc,
                         "out": out.strip()[-300:]})
        if r["code"].startswith("⚠"):
            if dry:
                log("  [dry] 会重载 %s（%s）" % (name, r["code"]))
                done.append({"action": "restart", "name": name, "why": r["code"], "dry": True})
                continue
            rc, out = daemons("restart", name)
            log("  %s 重载（%s）rc=%s" % (name, r["code"], rc))
            done.append({"action": "restart", "name": name, "why": r["code"], "rc": rc,
                         "out": out.strip()[-300:]})

    age = snap_age(water)
    if age is not None and age > HOT_STALE:
        if dry:
            log("  [dry] 热搜快照 %.0f 分钟前，会重启 hot" % (age / 60))
            done.append({"action": "restart", "name": "hot", "why": "snap %.0fmin" % (age / 60), "dry": True})
        else:
            rc, out = daemons("restart", "hot")
            log("  热搜快照 %.0f 分钟前 → 重启 hot rc=%s" % (age / 60, rc))
            done.append({"action": "restart", "name": "hot",
                         "why": "snap %.0fmin" % (age / 60), "rc": rc, "out": out.strip()[-300:]})

    if rows.get("monitor", {}).get("state") == "停了" and monitor_login_dead():
        log("  !! monitor.log 尾部出现 ok:-100 / login:false —— 登录态失效，需要人工扫码")
        done.append({"action": "login_check", "name": "monitor", "why": "ok:-100"})
    return done


def beat(items: int, err: str | None = None, extra: dict | None = None) -> None:
    try:
        from src import heartbeat as HB
        HB.beat("patrol", items_out=items, ok=err is None, err=err, extra=extra)
    except Exception:                                        # noqa: BLE001
        pass


WW_ALARM = ROOT / "data" / ".watchwords_alarm"
NL = chr(10)
WW_MIN_UNITS = 30          # 词表可出卡的单元少于这个数 = 词表坏了
WW_MIN_CARDS = 5           # 今日 spam 议题卡少于这个数 = 出卡链路坏了
WW_MAX_STALE_D = 9.0       # 日更源多久没成功刷新算过期（3 个刷新周期）


def check_watchwords() -> str | None:
    """词表与出卡的护栏（用户 2026-12-01 第 2 项）。

    这三个数任何一个是零/很小，页面上都不会报错——只会「今天卡少了」。
    8 天前词条卡静默停更 17 小时就是这么丢的，所以放进巡检每轮看。
    """
    import json
    why = []
    try:
        from src.mongo_store import MongoStore, default_db, default_uri
        from src import watchwords as WW
        db = MongoStore(default_uri(), default_db())
        n_units = len(WW.units(db, 500))
        if n_units < WW_MIN_UNITS:
            why.append("词表单元 %d < %d" % (n_units, WW_MIN_UNITS))
    except Exception as e:                                   # noqa: BLE001
        why.append("词表读不出 %s" % type(e).__name__)
    try:
        day = time.strftime("%Y%m%d")
        d = ROOT / "article" / "evidence" / day
        n_cards = len(list(d.glob("subject-*-spam.md"))) if d.is_dir() else 0
        if n_cards < WW_MIN_CARDS:
            why.append("今日议题卡 %d < %d" % (n_cards, WW_MIN_CARDS))
    except Exception as e:                                   # noqa: BLE001
        why.append("卡片目录读不出 %s" % type(e).__name__)
    try:
        f = ROOT / "data" / "sentinel_auto.json"
        if not f.exists():
            why.append("哨点词表从未刷新")
        else:
            src = (json.loads(f.read_text(encoding="utf-8")) or {}).get("sources") or {}
            for k, v in src.items():
                age = (time.time() - float(v.get("at") or 0)) / 86400
                if age > WW_MAX_STALE_D:
                    why.append("%s 源 %.0f 天没刷新" % (k, age))
    except Exception as e:                                   # noqa: BLE001
        why.append("词表心跳读不出 %s" % type(e).__name__)
    if not why:
        try:
            WW_ALARM.unlink()
        except FileNotFoundError:
            pass
        except Exception:                                    # noqa: BLE001
            pass
        return None
    msg = "；".join(why)
    try:
        WW_ALARM.write_text(NL.join([time.strftime("%F %T"), msg]), encoding="utf-8")
    except Exception:                                        # noqa: BLE001
        pass
    return msg


SENTINEL = ROOT / "data" / "sentinel_auto.json"
SENTINEL_EVERY_H = 24.0


def refresh_sentinel() -> str | None:
    """哨点词表日更（用户 2026-12-01 第 1 项）：文件超过 24 小时就刷一次。

    放在巡检里而不是单独一个常驻：它一天只干一次、每次几秒，
    为它多养一个进程不值得（R19 的总账）。
    """
    try:
        if SENTINEL.exists():
            age_h = (time.time() - SENTINEL.stat().st_mtime) / 3600.0
            if age_h < SENTINEL_EVERY_H:
                return None
        rc, out = sh(["bash", "-lc", "cd %s && \"$PY\" -u -m scripts.sentinel_refresh"
                      % ROOT], timeout=300.0)
        tail = (out or "").strip().splitlines()[-1:] or [""]
        log("词表日更 rc=%d %s" % (rc, tail[0][:80]))
        return None if rc == 0 else "日更失败 rc=%d" % rc
    except Exception as e:                                   # noqa: BLE001
        return "日更异常 %s" % type(e).__name__


def one_round(no: int, dry: bool = False) -> dict:
    t0 = time.perf_counter()
    rec: dict = {"round": no, "at": _now(), "dry": dry, "actions": [], "errors": []}
    try:
        rc, text = daemons("status")
        rows, water = parse_table(text)
        rec.update({"rc_status": rc, "rows": rows, "water": water,
                    "snap_age_s": round(snap_age(water) or -1, 1)})
        bad = [n for n, r in rows.items() if r["state"] == "停了" or r["stale"]]
        need = len(bad)
        actions = act(rows, water, dry)
        rec["actions"] = actions
        # 动作后再看一次表，确认真的起来了（不能只信 rc）
        if actions and not dry:
            time.sleep(8)
            rc2, text2 = daemons("status")
            rows2, water2 = parse_table(text2)
            rec["rows_after"] = rows2
            still = [n for n, r in rows2.items() if r["state"] == "停了" or r["stale"]]
            rec["still_bad"] = still
        else:
            still = bad
            rec["still_bad"] = still if not dry else bad
        rec["n_daemons"] = len(rows)
        rec["ms"] = round((time.perf_counter() - t0) * 1000, 1)
        age = snap_age(water)
        head = "#%d %s %d/%d 在跑" % (no, "dry" if dry else "ok", len(rows), len(TOPICS))
        if actions:
            head += " · 动作 " + ",".join("%s:%s" % (a["action"], a["name"]) for a in actions)
        else:
            head += " · 无动作"
        if age is not None:
            head += " · 热搜 %.1f 分钟前" % (age / 60)
        if water.get("posts"):
            head += " · posts %s" % water["posts"]
        if still:
            head += " · 仍异常 " + ",".join(still)
        log(head)
        rec["head"] = head
        rec["sentinel"] = refresh_sentinel() if not dry else None
        ww = check_watchwords()
        rec["watchwords"] = ww
        if ww:
            log("WARN 词表/出卡护栏：%s" % ww)
        beat(len(actions), extra={"n_daemons": len(rows), "still_bad": still})
        return rec
    except Exception as e:                                   # noqa: BLE001
        rec["ms"] = round((time.perf_counter() - t0) * 1000, 1)
        rec["errors"].append({"err": "%s: %s" % (type(e).__name__, e),
                              "tb": traceback.format_exc()[-1500:]})
        log("ERROR 第 %d 轮 %s: %s" % (no, type(e).__name__, e))
        beat(0, err=str(e))
        return rec


def write_jsonl(rec: dict) -> None:
    try:
        JSONL.parent.mkdir(parents=True, exist_ok=True)
        with JSONL.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError as e:                                     # noqa: BLE001
        log("写 rounds.jsonl 失败: %s" % e)


def set_alarm(reason: str | None) -> None:
    try:
        if reason:
            ALARM.write_text("%s %s\n" % (_now(), reason), encoding="utf-8")
        elif ALARM.exists():
            ALARM.unlink()
    except OSError:
        pass


def loop(interval: float) -> int:
    log("patrol 起来：每 %.0f 秒一轮 · 对象 %d 个 · pid %d" % (interval, len(TOPICS), os.getpid()))
    no, bad_streak = 0, 0
    while True:
        if STOPFILE.exists():
            log("看到 %s，优雅退出" % STOPFILE.name)
            try:
                STOPFILE.unlink()
            except OSError:
                pass
            return 0
        no += 1
        rec = one_round(no)
        write_jsonl(rec)
        if rec["errors"]:
            bad_streak += 1
            if bad_streak >= ALARM_AFTER:
                set_alarm("连续 %d 轮异常" % bad_streak)
        else:
            bad_streak = 0
            set_alarm(None)
        # 睡到下一轮（用 stop 文件轮询，别用裸 sleep：优雅退出要 10 分钟内生效）
        deadline = time.time() + interval
        while time.time() < deadline:
            if STOPFILE.exists():
                break
            time.sleep(min(5.0, max(0.5, deadline - time.time())))


def _pid_exists(pid: int) -> bool:
    """Windows 上 `ps -ef` 看不到脱离会话的 python（实测 grep 不出来 → 判「没在跑」
    → 又起一个，两个 patrol 同时重启常驻，日志里同一动作出现三遍）。改用 tasklist。"""
    if pid <= 0:
        return False
    rc, out = sh(["tasklist", "/FI", "PID eq %d" % pid, "/NH"], timeout=20)
    return rc == 0 and re.search(r"\b%d\b" % pid, out or "") is not None


def pid_alive() -> int:
    try:
        pid = int(PIDFILE.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return 0
    return pid if _pid_exists(pid) else 0


def start(interval: float) -> int:
    pid = pid_alive()
    if pid:
        print("patrol 已在跑 pid=%d" % pid)
        return 0
    if STOPFILE.exists():
        STOPFILE.unlink()
    HUMAN_LOG.parent.mkdir(parents=True, exist_ok=True)
    logf = open(HUMAN_LOG, "a", encoding="utf-8")
    # start_new_session 在 Windows 上只给 CREATE_NEW_PROCESS_GROUP，父 shell 退出时
    # 子进程仍会被连坐杀掉（实测：起来跑完一轮 #1 就消失，日志停在那个时刻）。
    # DETACHED_PROCESS 才是「脱离」，外加上 WRITE 让 taskkill 按 pid 还能收。
    flags = 0
    if os.name == "nt":
        flags = (subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
                 | subprocess.CREATE_BREAKAWAY_FROM_JOB)
    p = subprocess.Popen([sys.executable, "-u", "-m", "scripts.patrol",
                          "--interval", str(interval)],
                         cwd=str(ROOT), stdout=logf, stderr=subprocess.STDOUT,
                         start_new_session=True, creationflags=flags,
                         env={**os.environ, "PATROL_DAEMON": "1"})
    PIDFILE.write_text(str(p.pid), encoding="utf-8")
    print("patrol 已启动 pid=%d（日志 data/daemons/patrol.log）" % p.pid)
    return 0


def stop() -> int:
    pid = pid_alive()
    if not pid:
        print("patrol 没在跑")
        try:
            PIDFILE.unlink()
        except OSError:
            pass
        return 0
    STOPFILE.write_text("stop", encoding="utf-8")
    for _ in range(20):
        if not pid_alive():
            break
        time.sleep(0.5)
    if pid_alive():
        rc, _out = sh(["taskkill", "//PID", str(pid), "//F"], timeout=30)
        log("patrol 未优雅退出，taskkill rc=%s" % rc)
    try:
        PIDFILE.unlink()
    except OSError:
        pass
    try:
        STOPFILE.unlink()
    except OSError:
        pass
    print("patrol 已停")
    return 0


def status() -> int:
    pid = pid_alive()
    print("patrol %s" % ("在跑 pid=%d" % pid if pid else "停了"))
    if ALARM.exists():
        print("报警：%s" % ALARM.read_text(encoding="utf-8").strip())
    if JSONL.exists():
        try:
            last = JSONL.read_text(encoding="utf-8").strip().splitlines()[-1]
            j = json.loads(last)
            print("最近一轮：%s" % j.get("head", ""))
        except (OSError, IndexError, ValueError):
            pass
    return 0 if pid else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="常驻进程巡检服务")
    ap.add_argument("--start", action="store_true")
    ap.add_argument("--stop", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--interval", type=float, default=INTERVAL)
    a = ap.parse_args()
    if a.start:
        return start(a.interval)
    if a.stop:
        return stop()
    if a.status:
        return status()
    if a.once:
        rec = one_round(0, dry=a.dry)
        write_jsonl(rec)
        return 0 if not rec["errors"] else 1
    return loop(a.interval)


if __name__ == "__main__":
    raise SystemExit(main())
