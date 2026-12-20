#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""buzz / claim 卡的复核排队与夜间代跑。

为什么要有队列：subject 卡能就地重跑（读卡尾 args → build → 渲染，秒级、零请求），
但 buzz / claim 的重建要走整条采集链（分钟级 + 几十次请求）。这类复核不能塞进
出卡路径（会把 card 车道抽干），也不能靠人记得手跑（不会有人记得）。
所以：白天登记「这张卡想复核」，夜里 04:40 由这个脚本代跑，每天限 N 张。

它**不做判断**，只做两件事：
  1. `--enqueue`：把卡登记进 `monitor.card_recheck_queue`（按 path 去重）；
  2. `--drain N`：取出到期的 N 张，跑 `card_recheck.hint()` 给的那条命令，
     把结果写到 `data/recheck/<日期>/<卡名>.log`。

跑出来的东西是**旁路稿**：卡本身不会被改，索引也不会收它（见 R42 那一节）。
"""
from __future__ import annotations

import argparse
import datetime
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.mongo_store import MongoStore, default_db, default_uri   # noqa: E402
from scripts.card_recheck import hint, parse_args_mark            # noqa: E402

COLL = "card_recheck_queue"
LOGDIR = ROOT / "data" / "recheck"
MAX_TRIES = 2


def _db():
    return MongoStore(default_uri(), default_db())


def _coll(db):
    return db.client["monitor"][COLL]


def _word_from_name(p: Path) -> str:
    """卡名就是 `<kind>-<词条>.md`；老卡没有卡尾 args，只能从名字取回词条。"""
    stem = p.stem
    for k in ("buzz", "claim", "subject", "heat", "actor"):
        if stem.startswith(k + "-"):
            return stem[len(k) + 1:]
    return stem


def _kind_from_path(p: Path) -> str:
    """没有卡尾标记时，从目录/文件名反推卡型（老卡只有这个线索）。"""
    s = p.as_posix()
    for k, pat in (("buzz", "/buzz/"), ("claim", "/claim/"),
                   ("subject", "/spam/")):
        if pat in s:
            return k
    n = p.name
    for k in ("buzz", "claim", "subject", "heat", "actor"):
        if n.startswith(k + "-"):
            return k
    return ""


def enqueue(paths: list[Path]) -> int:
    db = _db()
    c = _coll(db)
    n = 0
    for p in paths:
        text = p.read_text(encoding="utf-8", errors="replace")
        args = parse_args_mark(text)
        kind = (args or {}).get("kind") or _kind_from_path(p)
        if kind not in ("buzz", "claim"):
            continue                     # subject 卡就地重跑，不进队列
        rel = p.resolve().relative_to(ROOT).as_posix()
        # 老卡（RENDER_VER 之前）没有卡尾 args：词条只能从文件名取，日期从目录取。
        # 不补这两个，夜间代跑会变成 `--word ''` 的空跑（复核 = 什么也没干）。
        args = dict(args or {})
        args.setdefault("word", _word_from_name(p))
        args.setdefault("day", p.parent.parent.name)
        args.setdefault("kind", kind)
        c.update_one(
            {"path": rel},
            {"$setOnInsert": {"path": rel, "kind": kind, "at": datetime.datetime.now(
                datetime.timezone.utc), "tries": 0, "state": "queued"},
             "$set": {"args": args}},
            upsert=True,
        )
        n += 1
    print("登记 %d 张（只收 buzz/claim；subject 卡用 recheck --path 就地重跑）" % n)
    return n


def drain(n: int, timeout: int = 900) -> int:
    db = _db()
    c = _coll(db)
    rows = list(c.find({"state": "queued"}).sort("at", 1).limit(n))
    if not rows:
        print("队列空：没有待复核的 buzz/claim 卡")
        return 0
    day = datetime.datetime.now().strftime("%Y%m%d")
    out = LOGDIR / day
    out.mkdir(parents=True, exist_ok=True)
    done = 0
    for r in rows:
        cmd = hint(r.get("kind", ""), r.get("args") or {})
        if cmd.startswith("（"):          # 没有登记命令
            c.update_one({"_id": r["_id"]}, {"$set": {"state": "skip"}})
            continue
        log = out / (Path(r["path"]).stem + ".log")
        print("→ %s" % cmd)
        try:
            p = subprocess.run(cmd, shell=True, cwd=str(ROOT), timeout=timeout,
                               capture_output=True, text=True,
                               executable="/bin/bash" if Path("/bin/bash").exists() else None)
            log.write_text("$ %s\n\n[rc=%d]\n%s\n%s"
                           % (cmd, p.returncode, p.stdout[-20000:], p.stderr[-8000:]),
                           encoding="utf-8")
            ok = p.returncode == 0
        except subprocess.TimeoutExpired:
            log.write_text("$ %s\n\n[超时 %ds]\n" % (cmd, timeout), encoding="utf-8")
            ok = False
        tries = int(r.get("tries") or 0) + 1
        c.update_one({"_id": r["_id"]},
                     {"$set": {"tries": tries, "state": "done" if ok else
                               ("failed" if tries >= MAX_TRIES else "queued"),
                               "log": log.relative_to(ROOT).as_posix(),
                               "last_at": datetime.datetime.now(datetime.timezone.utc)}})
        if ok:
            done += 1
    print("夜间复核：跑成 %d / 取 %d 张，日志在 %s" % (done, len(rows), out.relative_to(ROOT)))
    return done


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--path", action="append", default=[], help="要登记复核的卡（可多次）")
    ap.add_argument("--day", help="登记这一天全部 buzz/claim 卡")
    ap.add_argument("--drain", type=int, default=0, help="跑 N 张（夜间定时用）")
    ap.add_argument("--timeout", type=int, default=900, help="单张超时秒数")
    ap.add_argument("--show", action="store_true", help="看队列")
    a = ap.parse_args()
    if a.show:
        c = _coll(_db())
        for r in c.find({}).sort("at", 1).limit(30):
            print("%-10s %-6s %s" % (r.get("state"), r.get("tries"), r.get("path")))
        return 0
    if a.drain:
        return 0 if drain(a.drain, a.timeout) >= 0 else 1
    paths = [Path(x) for x in a.path]
    if a.day:
        base = ROOT / "article" / "evidence" / a.day
        from src.evidence.card import is_claim_lead_report
        paths += sorted(p for p in base.rglob("*.md")
                        if ".recheck" not in p.name and ".light" not in p.name
                        and p.name != "index.md" and not is_claim_lead_report(p))
    if not paths:
        print("没给 --path / --day，也没给 --drain；用 --show 看队列")
        return 2
    enqueue(paths)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
