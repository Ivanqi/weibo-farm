"""评论区采样（第 7 个常驻）：靠近「刚发出来、评论在涨」的帖，抓评论并查同句同窗。

用法：
    "$PY" -u -m scripts.comment_watch --once            # 跑一轮
    "$PY" -u -m scripts.comment_watch --loop --every 600 --n 12

为什么是独立进程而不是挂在 monitor 里：monitor 一轮 20~30 分钟，评论要按分钟级靠近
（控评只存在于帖子头几小时）。挂进去等于用「半小时粒度的采集」去看「十分钟内发生的事」。
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import time

os.environ.setdefault("WF_LANE", "hot")

from src import comments as C          # noqa: E402
from src.antiban import AccountStore   # noqa: E402
from src.config import load            # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri  # noqa: E402
from src.session import Session        # noqa: E402
from src.client import WeiboClient     # noqa: E402
from src import safe


def _client(cfg):
    """建一个 client。评论接口在 m.weibo.cn 侧，用移动端 cookie 就够。"""
    store = AccountStore(cfg.path(cfg.get("storage.accounts_file")))
    for a in store.active():
        cookies = getattr(a, "cookies", None) or {}
        if not cookies:
            continue
        sess = Session(cfg, {"uid": a.uid, "cookies": cookies,
                             "fingerprint": getattr(a, "fingerprint", "")})
        try:
            sess.ensure_m_weibo()
            # Session 没有 api_config()，验登录用 is_logged_in()（内部查 /api/config）
            if sess.is_logged_in():
                return WeiboClient(sess), a
        except Exception as e:
            safe.skip(__file__, e)
            continue
    raise RuntimeError("没有可用的登录态（先跑 scripts.login_check 看看 Cookie）")


def one_cycle(cfg, db, n: int, pages: int, verbose: bool = True) -> dict:
    cli, acct = _client(cfg)
    picks = C.pick(db, n=n)
    tot_c = tot_g = 0
    hit_mids = []
    for r in picks:
        mid = str(r.get("mid"))
        try:
            rows = []
            max_id = None
            for _ in range(max(1, pages)):
                payload = cli.comments_web(mid, max_id=max_id)
                got = C.rows_of(payload)
                rows.extend(got)
                max_id = payload.get("max_id") if isinstance(payload, dict) else None
                if not got or not max_id:
                    break
                time.sleep(1.0)
        except Exception as e:             # noqa: BLE001
            if verbose:
                print("  %s 失败 %s: %s" % (mid, type(e).__name__, str(e)[:60]))
            continue
        if not rows:
            continue
        stored = C.store(db, mid, r.get("topic") or "", rows)
        groups = C.scan(rows)
        tot_c += stored
        tot_g += len(groups)
        if groups:
            hit_mids.append((mid, len(groups)))
            if verbose:
                g = groups[0]
                print("  ⚠ %s · %d 组 · 最像：%d 号 / %.0f 秒 /「%s」" % (
                    mid, len(groups), g["n_uids"], g["span_s"], g["text"][:40]))
        time.sleep(1.2)
    out = {"posts": len(picks), "comments": tot_c, "groups": tot_g,
           "hits": hit_mids, "uid": getattr(acct, "uid", "")}
    if verbose:
        print("完成 · 帖 %d · 评论新入库 %d · 同句同窗组 %d" % (len(picks), tot_c, tot_g))
    return out


def _beat(r: dict) -> None:
    """报活。`--once` 与 `--loop` 两条入口都走这里（R4）——2026-12-12 事故：
    心跳只写在 `--loop` 分支里，而 daemons.sh 跑的是 `--once` 循环，于是
    `monitor.heartbeat` 里**从来没有 comments 这一行**，`sched` 天天报
    「comments: absent · 从未心跳」，实际它每轮都在入库 170 条评论（R2 的活样本）。
    """
    try:
        from src import heartbeat as HB
        HB.beat("comments", items_out=int(r["comments"]),
                extra={"posts": int(r["posts"]), "groups": int(r["groups"])})
    except Exception as e:                 # noqa: BLE001
        safe.skip(__file__, e)


def main() -> int:
    ap = argparse.ArgumentParser(description="评论区采样（同句同窗检测）")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--loop", action="store_true")
    ap.add_argument("--every", type=int, default=600)
    ap.add_argument("--n", type=int, default=12, help="每轮看几条帖")
    ap.add_argument("--pages", type=int, default=1, help="每条帖翻几页评论")
    ap.add_argument("--stop-file", default="data/.comments_stop")
    ap.add_argument("-q", "--quiet", action="store_true")
    args = ap.parse_args()

    cfg = load()
    store = MongoStore(default_uri(), default_db())
    db = store.db
    stop = cfg.path(args.stop_file)

    if args.once:
        r = one_cycle(cfg, db, args.n, args.pages, not args.quiet)
        _beat(r)
        return 0 if r["posts"] else 1

    if not args.loop:
        ap.error("要 --once 或 --loop")

    rounds = 0
    while True:
        if stop.exists():
            print("看到 %s → 退出" % stop)
            try:
                stop.unlink()
            except OSError as e:
                safe.skip(__file__, e)
                pass
            return 0
        rounds += 1
        try:
            r = one_cycle(cfg, db, args.n, args.pages, not args.quiet)
            _beat(r)
            print("[%s] 第 %d 轮 · 帖 %d · 评论 %d · 组 %d" % (
                dt.datetime.now(C.CST).strftime("%H:%M:%S"), rounds,
                r["posts"], r["comments"], r["groups"]))
        except Exception as e:             # noqa: BLE001
            print("[%s] 第 %d 轮失败 %s: %s" % (
                dt.datetime.now(C.CST).strftime("%H:%M:%S"), rounds,
                type(e).__name__, str(e)[:120]))
        for _ in range(max(30, args.every)):
            if stop.exists():
                break
            time.sleep(1)


if __name__ == "__main__":
    raise SystemExit(main())
