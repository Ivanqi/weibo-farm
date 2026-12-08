#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""出「事件说法卡」（claim 的新单位，见 src/eventclaims.py 顶部说明）。

用法：
    python -m scripts.event_claim_card --family A股 --write     # 单个事件
    python -m scripts.event_claim_card --auto 5 --write         # 自动挑 5 个够格家族
    python -m scripts.event_claim_card --list                   # 只看哪些族够格
"""
from __future__ import annotations

import argparse
import datetime
import sys

CST = datetime.timezone(datetime.timedelta(hours=8))
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.eventclaims import (admit, claims_of, family_posts,  # noqa: E402
                             num_conflicts, render)
from src.mongo_store import MongoStore, default_db, default_uri   # noqa: E402


def _db():
    return MongoStore(default_uri(), default_db())


def families(db, limit=40, days=3.0):
    out = []
    for e in db.client["monitor"]["events"].find({}).sort("n_posts", -1).limit(limit):
        rows = family_posts(db, e.get("words"), days=days)
        if len(rows) < 20:
            continue
        cl = claims_of(rows)
        ok, why = admit(cl)
        out.append({"key": e["key"], "words": e.get("words") or [], "rows": rows,
                    "claims": cl, "ok": ok, "why": why})
    return out

def build(db, fam, write=False):
    body = render(fam["key"], fam["words"], fam["claims"], fam["ok"], fam["why"])
    if not write:
        return body
    # 必须走 pipeline 的单一出口（R23）：直接 `Card(...)` 会绕过段落自检、
    # 卡型白名单与 args 记录 —— 之前 card_single_exit 这条测试就是拦这个的。
    from src.evidence import pipeline as PL
    mids = [r["mid"] for r in fam["rows"]][:200]
    # 正文是本脚本拼好的 → 必须走 `PL.raw`（"没有渲染器模块"的卡型）。
    # 不能走 `PL.build`：那条路会调 claim 模块自己的渲染器，把传进来的 body 丢掉，
    # 卡上印出来的是老模板（第一次就踩了：整张卡都是「说法 ID ?」）。
    c = PL.raw(
        "claim", fam["key"], body,
        verdict="%d 种说法并存（只描述，不判协同）" % len(fam["claims"]),
        scale="%d 帖 / %s" % (len(fam["rows"]), "、".join(fam["words"][:2])),
        mids=mids,
        at=datetime.datetime.now(CST),
        card_args={"kind": "claim", "subject": fam["key"], "days": 3,
                   "unit": "event"},
    )
    p = c.write(db=db, mids=mids)
    print("写入 %s" % p)
    return body


def score(fam: dict) -> float:
    """排序键：「说法数 × 冲突数」。

    为什么不是按帖数：帖多的族往往是「一件事被很多人正常转发」（厨师案 389 帖），
    而卡的价值在「几种说法互相对不上」——说法多、且有数字打架的族才值得看。
    没有冲突也要能出卡（否则只剩数字类事件），所以基线给 说法数×1。
    """
    n = len(fam.get("claims") or [])
    conf = len(num_conflicts(fam.get("claims") or []))
    return n * (1 + conf)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--family", help="事件族键（如 A股）")
    ap.add_argument("--auto", type=int, default=0, help="自动挑 N 个够格家族出卡")
    ap.add_argument("--days", type=float, default=3.0, help="样本窗口（天）")
    ap.add_argument("--list", action="store_true", help="只列够格家族")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    db = _db()
    fams = families(db, days=a.days)
    if a.list:
        for f in sorted(fams, key=lambda x: -score(x)):
            print("%-16s 说法 %-3d 帖 %-5d 分 %-4.1f %s %s"
                  % (f["key"][:14], len(f["claims"]), len(f["rows"]),
                     score(f), "✓" if f["ok"] else "×", f["why"]))
        return 0
    if a.family:
        hit = [f for f in fams if f["key"] == a.family]
        if not hit:
            print("没找到族 %s；用 --list 看可用的" % a.family)
            return 2
        build(db, hit[0], write=a.write)
        if not a.write:
            print(build(db, hit[0], write=False))
        return 0
    if a.auto:
        # 同一族当天只出一张：卡的文件名由 (kind, subject=族键) 决定，同族再跑会命中
        # 同一路径被 write() 的复现判定接住（不新增文件），所以这里只需按分数取前 N。
        ok = sorted([f for f in fams if f["ok"]], key=lambda x: -score(x))[:a.auto]
        print("够格 %d 个族，出 %d 张（按 说法数×冲突数 排序）"
              % (sum(1 for f in fams if f["ok"]), len(ok)))
        for f in ok:
            print("  %-16s 说法 %-3d 冲突 %-2d 分 %.1f"
                  % (f["key"][:14], len(f["claims"]),
                     len(num_conflicts(f["claims"])), score(f)))
            build(db, f, write=a.write)
        return 0
    print("要么 --family，要么 --auto N，要么 --list")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
