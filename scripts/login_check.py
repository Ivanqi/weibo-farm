"""登录态体检：Cookie 还有几天寿命，什么时候该重扫。

## 为什么要单独查

Cookie 不会「报错」，它只会**静默失效**：

    GET m.weibo.cn/api/config      → {"data": {"login": false}}
    GET m.weibo.cn/api/container/… → {"ok": -100, "url": ".../passport/sso/signin"}

抓取端拿到的是一个空结果，不抛异常，于是热搜快照停拍、monitor 一轮轮空转，
表面上进程都活着（2026-11-20 20:20 就这样停了 85 分钟才被发现）。

## 寿命怎么算

`SSOLoginState` 这个 Cookie 里是**登录那一刻的 unix 时间戳**，比我们自己记的元数据可靠。
实测：1894260514 于 2026-11-06 00:25 登录，2026-11-20 20:20 失效 —— **约 15 天**。

    python -m scripts.login_check               # 体检（默认只查在用的采集号/评论号）
    python -m scripts.login_check --warn-days 12 # 剩不到 3 天就提醒
    python -m scripts.login_check --all          # 连不再抓取/评论的养号号也查

## 搜索探针（2026-12-20）

平台可能在第 8 天就把账号提前踢下线，光看 `login` 字段和 15 天寿命推算不够；
所以每次体检还会实际调一次 `search("微博", sort="hot")`，搜索不可用也计为失败。
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.antiban import AccountStore                     # noqa: E402
from src.config import load                              # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri  # noqa: E402
from src.session import Session                          # noqa: E402

DEFAULT_TTL_DAYS = 15.0


def login_at(st) -> float:
    """从 SSOLoginState 取登录时刻（秒）。取不到返回 0。"""
    raw = (st.cookies or {}).get("SSOLoginState") or ""
    try:
        ts = float(raw)
    except (TypeError, ValueError):
        return 0.0
    return ts if 1e9 < ts < 1e11 else 0.0


def wanted(st, include_all: bool = False) -> bool:
    """默认只查在用的号：会抓数据的（crawl）或会发评论的（not no_comment）。

    2026-12-18 起评论从养号号 5619922226 挪到采集号 1894260514；养号号
    crawl=False 且 no_comment=True，默认不再参与登录体检，避免它过期后每晚
    误报重扫。需要人工查看它时加 --all。
    """
    if include_all:
        return True
    return bool(getattr(st, "crawl", True)) or not bool(getattr(st, "no_comment", False))


def check_search(client, keyword: str = "微博") -> tuple[bool, int, str]:
    """真实打一次搜索：能返回至少一条，才说明搜索通道可用。"""
    try:
        items = client.search(keyword, page=1, sort="hot") or []
        n = len(items)
        return (n > 0, n, "" if n else "搜索返回 0 条")
    except Exception as e:                                # noqa: BLE001
        return False, 0, f"{type(e).__name__}: {e}"[:80]


def check_one(cfg, st) -> dict:
    at = login_at(st)
    age = (time.time() - at) / 86400 if at else None
    s = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                      "fingerprint": st.fingerprint})
    client = None
    try:
        from src.client import WeiboClient
        client = WeiboClient(s)
        ok = client.logged_in()      # True / False / None（问不出来）
        err = "" if ok is not None else "login 字段缺失且取不到自己的资料"
    except Exception as e:                                # noqa: BLE001
        ok, err = False, f"{type(e).__name__}: {e}"[:80]
    if client is not None:
        search_ok, search_n, search_err = check_search(client)
    else:
        search_ok, search_n, search_err = False, 0, "客户端未建立"
    return {"uid": st.uid, "nickname": st.nickname, "ok": ok, "err": err,
            "search_ok": search_ok, "search_n": search_n, "search_err": search_err,
            "login_at": at, "age_days": age,
            "left_days": (DEFAULT_TTL_DAYS - age) if age is not None else None,
            "crawl": bool(getattr(st, "crawl", True)),
            "act": bool(getattr(st, "act", True))}


def main() -> int:
    ap = argparse.ArgumentParser(description="检查微博账号登录态剩余寿命")
    ap.add_argument("--warn-days", type=float, default=12.0,
                    help="登录超过这么多天就提醒（默认 12，即剩 3 天）")
    ap.add_argument("--no-store", action="store_true", help="不写 monitor.login_check")
    ap.add_argument("--all", action="store_true",
                    help="连不再抓取/评论的养号号也查（默认跳过）")
    a = ap.parse_args()

    cfg = load()
    store = AccountStore(cfg.path(cfg.get("storage.accounts_file")))
    accounts = [st for st in store.active() if wanted(st, a.all)]
    rows = [check_one(cfg, st) for st in accounts]
    if not rows:
        print("没有需要检测的在用账号（抓取号/评论号）；要查全部加 --all")
        return 2

    print(f"{'uid':>12} {'昵称':<12} {'登录于':<12} {'已登录':>6} {'剩余':>6} {'搜索':>8}  状态")
    print("-" * 92)
    bad = []
    for r in rows:
        at = (time.strftime("%m-%d %H:%M", time.localtime(r["login_at"]))
              if r["login_at"] else "未知")
        age = f"{r['age_days']:.1f}天" if r["age_days"] is not None else "?"
        left = r["left_days"]
        left_s = f"{left:.1f}天" if left is not None else "?"
        search_s = f"{r['search_n']}条" if r["search_ok"] else "失败"
        if not r["ok"]:
            state = "❌ 已失效，需要重扫"
            bad.append(r)
        elif not r["search_ok"]:
            state = "❌ 搜索失败，需要重扫/检查：%s" % (r.get("search_err") or "不可用")
            bad.append(r)
        elif left is not None and left <= 0:
            state = "⚠ 超期但还活着（可能续过），建议重扫"
            bad.append(r)
        elif r["age_days"] is not None and r["age_days"] >= a.warn_days:
            state = "⚠ 快过期"
            bad.append(r)
        else:
            state = "ok"
        role = ("采集" if r["crawl"] else "") + ("/养号" if r["act"] else "")
        print(f"{r['uid']:>12} {(r['nickname'] or '')[:11]:<12} {at:<12} "
              f"{'是' if r['ok'] else '否':>6} {left_s:>6} {search_s:>8}  {state}  {role}")

    if not a.no_store:
        db = MongoStore(default_uri(), default_db())
        ts = time.time()
        for r in rows:
            db.client["monitor"]["login_check"].insert_one(
                {**{k: r[k] for k in ("uid", "ok", "search_ok", "search_n",
                                      "search_err", "login_at", "age_days",
                                      "left_days", "crawl", "act")}, "ts": ts})

    if bad:
        print("\n需要处理：")
        for r in bad:
            print(f"  {r['uid']} {r['nickname']} —— 跑 `bash 监控.sh login` 或 "
                  f"`\"$PY\" -m src.cli login-qr` 重新扫码（扫这个号）")
        return 1
    print("\n登录态正常")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
