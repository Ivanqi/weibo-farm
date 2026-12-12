"""调度视图：一张表看清「谁在跑、干出了什么、有没有空转」。

为什么不是「一个 master 管全部」：这个项目最大的损失不是进程多，是**看不见**
（`_full_text` 的 NameError 空转两天、cookie 失效静默空转 14.8 天）。
一张读心跳的表就能治，不需要新加一层控制面。

用法：
    python -m scripts.sched status          # 一张表
    python -m scripts.sched check           # 只报异常，异常时退出码 1（给定时任务用）
    python -m scripts.sched status --json

判据（两条件都要，缺一不可）：
    1. `at` 超过该插件的 `stale_after`  → 死了 / 卡住；
    2. `items_out == 0` 连续 N 轮         → **活着但没干活**（空转）。
第 2 条是本项目最贵的一类故障，普通心跳看不见它。
`items_out=None` 的插件（没有产出概念，如只拍快照的）不参与第 2 条 —— 缺失不等于 0。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from src import safe

CST = timezone(timedelta(hours=8))

# 插件的期望画像。这里**不是**调度配置（调度仍在 daemons.sh），只是判活所需的两个常数：
# - stale_after：多久没心跳算异常。要按「一轮最长可能多久」来定，取实测的上界。
# - zero_rounds：连续几轮零产出算空转。2 太敏感（正常的空窗口），5 太钝（一天才发现）。
PLUGINS = {
    "monitor":   {"stale_after": 3600, "zero_rounds": 3, "every": "~20 分钟"},
    # 2026-11-26：n 45→90 之后一轮要 90/0.104≈14.5 分钟（配额限速），
    # 900 秒的阈值会把「正在跑」误报成「没心跳」——阈值要跟着一轮最长时长走。
    "cascade":   {"stale_after": 1800, "zero_rounds": 3, "every": "300 秒 + 采样"},

    "hot":   {"stale_after": 1200, "zero_rounds": 3, "every": "~5 分钟（拍榜 15 分钟 / 抓帖 5 分钟）"},
    "patrol": {"stale_after": 1800, "zero_rounds": 3, "every": "10 分钟（巡检 9 个常驻）"},
    "words":     {"stale_after": 3600, "zero_rounds": 3, "every": "30 分钟"},
    "cards":     {"stale_after": 2400, "zero_rounds": 4, "every": "15 分钟"},
    "cprobe":    {"stale_after": 2400, "zero_rounds": 3, "every": "10 分钟"},
    # comments 只在活动时段跑（养号 active_hours：工作日 6-9 / 18-24，周末全时段），
    # 深夜没心跳是**按设计**，不是故障。`quiet` 里的小时不报异常。
    "comments":  {"stale_after": 3600, "zero_rounds": 3, "every": "按配额",
                  "quiet": (0, 6)},
    # 下面三个用 bash 循环跑、脚本内部没有「一轮产出」的概念，
    # 所以由循环末尾调 `sched beat <名>` 报活，items_out=None（不参与零产出判定）。
    "event":     {"stale_after": 2700, "zero_rounds": 3, "every": "~10 分钟"},
    "threads":   {"stale_after": 3600, "zero_rounds": 3, "every": "~15 分钟"},
    # 政策增量常驻（2026-12-12）：一天一轮，一轮最长三段合计约 45 分钟（900+1500+600）。
    # stale_after 取 3 小时（等一轮跑完 + 余量）；items_out 为 None 是常态
    # （0 命中按 R7 记 None），所以 zero_rounds 实际不参与判定。
    "policy":    {"stale_after": 10800, "zero_rounds": 3, "every": "每天 23:10"},
    # 实体车道：hot_all 里的第三个子任务（每 30 分钟），自己有心跳（items_out=本轮跑成数）。
    # stale_after 取 90 分钟 = 3 个周期，避开「一轮被 hot 抓帖挤后」。
    "entity":    {"stale_after": 5400, "zero_rounds": 3, "every": "30 分钟"},
}


def _w(s: str, width: int) -> str:
    """按东亚宽度对齐（中文按 2 列算）。"""
    n = sum(2 if ord(c) > 0x2E80 else 1 for c in str(s))
    return str(s) + " " * max(0, width - n)


# 数据面探针（2026-12-11）。心跳只证明「进程在跑」，不证明「数据在长」：
# 昨夜 hot 静默 11.5 小时（快照间隔 695 分钟），而 hot_all 每 20 秒一次心跳、
# sched 全程报 ok —— 因为它在「没到点」时按设计发 items=None，不参与零产出判定
# （R7 的副作用）。所以对**有明确落地集合**的插件再补一条数据面判据：
# 集合里最新一行超过 max_age 就报 silent。阈值取「正常周期 × 3~4」，避开慢一轮。
DATA_PROBES = {
    "hot":      {"coll": "hot_posts",  "field": "ts",         "max_age": 3600,  "what": "热搜帖"},
    "monitor":  {"coll": "posts",      "field": "fetched_at", "max_age": 7200,  "what": "议题帖"},
    "cascade":  {"coll": "post_stats", "field": "at",         "max_age": 7200,  "what": "级联采样"},
    "comments": {"coll": "comments",   "field": "fetched_at", "max_age": 10800, "what": "评论"},
    # 政策常驻（2026-12-12）：每天一轮，阈值取 36 小时（错过一轮就该响）。
    # **查运行记录不看 `policy.fetched_at`**：0 命中（政策库只到国务院层面）时
    # fetched_at 本来就不变，拿它当探针会把「正常空跑」误报成停摆（R2）。
    "policy":   {"coll": "policy_runs", "field": "at",        "max_age": 129600, "what": "政策运行记录"},
    # 实体车道（2026-12-12 接常驻验收）：它和 hot 写在同一个集合，只能靠 `src` 区分 ——
    # 不补这条的话，`hot` 探针永远新鲜（拍榜/抓帖在写），实体子任务死了半个月也没人知道。
    "entity":   {"coll": "hot_posts",  "field": "ts",         "max_age": 7200,  "what": "实体采集帖",
                 "query": {"src": "entity"}},
}


def _age_of(v, now: float) -> float | None:
    """把「时间戳」折算成秒龄。库里两种存法都有：epoch 浮点 / naive UTC datetime。"""
    if isinstance(v, (int, float)):
        return max(0.0, now - float(v))
    if isinstance(v, datetime):
        t = v.replace(tzinfo=timezone.utc) if v.tzinfo is None else v
        return max(0.0, now - t.timestamp())
    return None


def probe_data(name: str, now: float) -> tuple[str, str]:
    """查数据面：`("ok"|"silent"|"unknown", 说明)`。没配探针的插件一律 ok。"""
    p = DATA_PROBES.get(name)
    if not p:
        return "ok", ""
    try:
        from src.mongo_store import MongoStore, as_db, default_db, default_uri

        db = as_db(MongoStore(default_uri(), default_db()))
        f, cut = p["field"], now - float(p["max_age"])
        base = dict(p.get("query") or {})            # 同一集合里的分车道用 query 区分（实体车道）
        # 两种存法都试，谁命中用谁 —— 别按集合名硬编码类型，换集合就错。
        newest = None
        for q in (dict(base, **{f: {"$gte": cut}}),
                  dict(base, **{f: {"$gte": datetime.fromtimestamp(cut, timezone.utc).replace(tzinfo=None)}})):
            d = db[p["coll"]].find_one(q, {f: 1, "_id": 0}, sort=[(f, -1)])
            if d and d.get(f) is not None:
                newest = d.get(f)
                break
        if newest is None:
            return "silent", "%s 超过 %s 没有新行" % (p["what"], _ago(p["max_age"]))
        age = _age_of(newest, now)
        if age is None:
            return "ok", ""
        return "ok", "%s 最新 %s 前" % (p["what"], _ago(age))
    except Exception as e:  # noqa: BLE001
        safe.skip(__file__, e)
        return "unknown", "数据面探针失败：%s" % type(e).__name__


def _ago(sec: float) -> str:
    if sec < 90:
        return f"{sec:.0f}s"
    if sec < 5400:
        return f"{sec/60:.0f}m"
    return f"{sec/3600:.1f}h"


def cmd_status(as_json: bool = False) -> int:
    from src import heartbeat as HB

    beats = HB.all_beats()
    now = time.time()
    rows = []
    for name, cfg in PLUGINS.items():
        b = beats.get(name) or {}
        state, why = HB.judge(b, now, cfg["stale_after"], cfg["zero_rounds"])
        # 心跳说 ok 还不够：再问一句「数据在长吗」（2026-12-11 起）。
        if state == "ok":
            dstate, dwhy = probe_data(name, now)
            if dstate == "silent":
                state, why = "silent", dwhy
            elif dwhy:
                # 心跳正常时把「数据面最新一条多久前」并进去：这一列原来只说明心跳，
                # 读者要自己再去库里确认有没有东西在长。
                why = why + " · " + dwhy
        # 静默时段（例如深夜不跑评论）：不报异常，但仍显示状态，免得「不报警」被当成「没问题」
        q = cfg.get("quiet")
        if q and state in ("absent", "stale"):
            hour = datetime.now().hour
            lo, hi = q
            inside = (lo <= hour < hi) if lo <= hi else (hour >= lo or hour < hi)
            if inside:
                state, why = "quiet", "静默时段(%02d-%02d 点不跑)" % (lo, hi)
        rows.append({
            "name": name,
            "state": state,
            "why": why,
            "every": cfg["every"],
            "items": b.get("items_out"),
            "prev": b.get("prev_items_out"),
            "streak": b.get("zero_streak"),
            "took": b.get("took_s"),
            "wait": b.get("quota_wait_s"),
            "round": b.get("round_no"),
            "code": b.get("code_md5"),
            "pid": b.get("pid"),
        })
    if as_json:
        print(json.dumps({"now": now, "plugins": rows}, ensure_ascii=False, indent=2))
        return 0

    print(_w("插件", 12) + _w("状态", 8) + _w("说明", 22) + _w("周期", 12)
          + _w("上轮产出", 10) + _w("零产出", 8) + _w("用时", 8) + _w("等配额", 8)
          + _w("代码", 10) + "pid")
    print("-" * 118)
    bad = 0
    for r in rows:
        if r["state"] in ("stale", "zero", "err", "absent"):
            bad += 1
        items = "?" if r["items"] is None else str(r["items"])
        prev = "?" if r["prev"] is None else str(r["prev"])
        took = "-" if r["took"] is None else _ago(r["took"])
        wait = "-" if r["wait"] is None else _ago(r["wait"])
        streak = "-" if r["streak"] is None else str(r["streak"])
        print(_w(r["name"], 12) + _w(r["state"], 8) + _w(r["why"], 22)
              + _w(r["every"], 12) + _w(f"{items}({prev})", 10) + _w(streak, 8)
              + _w(took, 8) + _w(wait, 8) + _w(r["code"] or "-", 10) + str(r["pid"] or "-"))
    print("-" * 118)
    # 进程是否还在（心跳正常但进程被杀了 → 也是异常）
    try:
        out = subprocess.run(["bash", "scripts/daemons.sh", "status"],
                             capture_output=True, text=True, encoding="utf-8",
                             errors="replace", timeout=120)
        alive = [ln.split()[0] for ln in (out.stdout or "").splitlines()
                 if ln.strip() and "在跑" in ln]
        print("常驻在跑：" + ("、".join(alive) if alive else "无"))
    except Exception as e:
        safe.skip(__file__, e)
        pass
    print(f"异常 {bad} 个 · 代码指纹 {next((r['code'] for r in rows if r['code']), '-')}"
          f" · {datetime.now(CST):%m-%d %H:%M}")
    return 0


def cmd_check(quiet: bool = False) -> int:
    """只报异常；有异常返回 1（给计划任务/巡检用）。"""
    from src import heartbeat as HB

    beats = HB.all_beats()
    now = time.time()
    bad = []
    for name, cfg in PLUGINS.items():
        state, why = HB.judge(beats.get(name) or {}, now, cfg["stale_after"], cfg["zero_rounds"])
        if state == "ok":
            dstate, dwhy = probe_data(name, now)
            if dstate == "silent":
                state, why = "silent", dwhy
        if state != "ok":
            bad.append(f"{name}: {state} · {why}")
    if bad:
        print("异常 " + str(len(bad)) + " 个")
        for b in bad:
            print("  " + b)
        return 1
    if not quiet:
        print("全部正常（" + str(len(PLUGINS)) + " 个插件）")
    return 0


def cmd_beat(name: str, items: int | None, ok: bool, err: str | None) -> int:
    """给 bash 循环用的报活入口（没有产出概念时 items 留空 ≠ 0）。"""
    from src import heartbeat as HB

    HB.beat(name, items_out=items, ok=ok, err=err)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd")
    s1 = sub.add_parser("status")
    s1.add_argument("--json", action="store_true")
    s2 = sub.add_parser("check")
    s2.add_argument("--quiet", action="store_true")
    s3 = sub.add_parser("beat")
    s3.add_argument("name")
    s3.add_argument("--items", type=int, default=None)
    s3.add_argument("--fail", action="store_true")
    s3.add_argument("--err", default=None)
    a = ap.parse_args(argv)
    if a.cmd == "status":
        return cmd_status(a.json)
    if a.cmd == "check":
        return cmd_check(a.quiet)
    if a.cmd == "beat":
        return cmd_beat(a.name, a.items, not a.fail, a.err)
    return cmd_status(False)


if __name__ == "__main__":
    sys.exit(main())
