"""把采集号的关注列表同步进非热搜账号池（MongoDB `monitor.nonhot_accounts`）。

采集号本人登录态下走 weibo.com 的「关注」接口（只返回「关注」）：

    GET https://weibo.com/ajax/friendships/friends?uid={uid}&page={page}

`m.weibo.cn` 的 `231051_-_friends_-_{uid}` 在菜单里叫「推荐/好友」，会混入
互关/推荐账号；`231051_-_followers_-_{uid}` 才是「他的关注」，但超过 10 页会
返回「这里还没有内容」。所以这里以 PC 接口为主。

同步按 uid 去重：新关注写入数据库；已有账号保留原 why（种子不会被冲掉）；
why 恰为 `following:<采集号uid>` 且已不在关注列表里的旧条目会被清理，
可用 `--no-prune` 关闭清理。账号池的唯一数据源是数据库，运行时不再读 YAML。

运行::

    python -m scripts.nonhot_follows --dry              # 只看会新增/清理多少
    python -m scripts.nonhot_follows                    # 拉全量并写回数据库
    python -m scripts.nonhot_follows --uid 1894260514   # 指定采集号
"""
from __future__ import annotations

import argparse
import os
from typing import Callable

from src import nonhot_pool as NP
from src.mongo_store import MongoStore, default_db, default_uri


def _pick_host(store, uid: str = ""):
    """选采集号：优先 --uid；否则在 active 且 crawl=True 的号里取健康分最高者。"""
    active = list(store.active())
    if uid:
        for a in active:
            if str(getattr(a, "uid", "")) == str(uid):
                return a
        raise RuntimeError(f"账号不在 active 列表里：{uid}")
    crawlers = [a for a in active if getattr(a, "crawl", False)]
    if not crawlers:
        raise RuntimeError("没有可用的采集号（active 且 crawl=True）")
    return max(crawlers, key=lambda a: int(getattr(a, "health", 0) or 0))


def _user_row(u: dict, host: str) -> dict | None:
    uid = str(u.get("id") or u.get("idstr") or "").strip()
    if not uid or uid == str(host):
        return None
    return {"uid": uid, "name": str(u.get("screen_name") or "").strip()}


def following_page(session, host: str, page: int = 1) -> tuple[list[dict], int, bool]:
    """一页「他的关注」；返回 (用户行, total, 是否还有下一页)。

    采集号本人已登录，用 weibo.com 的 friendships 接口（顶层 users/total_number/
    next_cursor，不是 data）。接口 ok!=1 或格式不对都抛错——不能把「被挡住」当成
    「关注 0 人」。`231051_-_friends_-` 是「推荐/好友」，`231051_-_followers_-`
    才是「他的关注」，但移动端超过 10 页会返回「这里还没有内容」。
    """
    from src.endpoints import E

    url = E.templates.friends_page_w.format(uid=host, page=page)
    j = session.get_json(url, referer=(E.base.w + "/u/" + str(host)))
    if str(j.get("ok")) != "1":
        raise RuntimeError(
            "关注列表接口失败：%s" % (j.get("msg") or j.get("errno") or j.get("error") or j)
        )
    raw = j.get("users")
    if not isinstance(raw, list):
        raise RuntimeError("关注列表响应缺少 users")
    out: list[dict] = []
    for u in raw:
        if not isinstance(u, dict):
            continue
        row = _user_row(u, host)
        if row:
            out.append(row)
    try:
        total = int(j.get("total_number") or 0)
    except (TypeError, ValueError):
        total = 0
    try:
        nxt = int(j.get("next_cursor") or 0)
    except (TypeError, ValueError):
        nxt = 0
    return out, total, nxt > 0


def fetch_following(session, host: str, pages: int = 0,
                    log: Callable[[str], None] = print) -> tuple[list[dict], bool]:
    """按 page 翻完整个关注列表。

    返回 (用户列表, 是否翻到完整列表)；pages=0 表示不设上限。请求失败直接抛错；
    只有累计数达到接口声明的 total 才算完整，缺数据时不会被当成「0 个关注」。
    """
    users: dict[str, dict] = {}
    page = 1
    total = 0
    max_pages = pages if pages > 0 else 10_000
    while page <= max_pages:
        rows, total, more = following_page(session, host, page)
        fresh = 0
        for r in rows:
            if r["uid"] not in users:
                users[r["uid"]] = r
                fresh += 1
        log(f"  第 {page} 页：本页 {len(rows)} · 新增 {fresh} · 累计 {len(users)}"
            f" / 总 {total or '?'} · {'还有下一页' if more else '最后一页'}")
        if total and len(users) >= total:
            return list(users.values()), True
        if not rows:
            return list(users.values()), not total
        if fresh == 0:
            return list(users.values()), False
        if not more:
            return list(users.values()), bool(total and len(users) >= total) or not total
        page += 1
    log(f"  达到页数上限 {max_pages}，未确认已到关注列表末尾")
    return list(users.values()), False


def _open_db() -> MongoStore:
    return MongoStore(default_uri(), default_db())


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="把采集号的关注账号同步进非热搜账号池（数据库）")
    ap.add_argument("--uid", default="", help="指定采集号；省略时选 active 且 crawl 的最高健康分")
    ap.add_argument("--pages", type=int, default=0, help="最多翻几页；0=不设上限")
    ap.add_argument("--dry", action="store_true", help="只抓取并报告，不写数据库")
    ap.add_argument("--no-prune", action="store_true",
                    help="不清理 following:<采集号> 来源里已不在列表的旧条目")
    args = ap.parse_args(argv)

    # 走非热搜车道，不抢 monitor/hot 的令牌；必须在请求前设置。
    os.environ.setdefault("WF_LANE", "nonhot")

    from src.antiban import AccountStore
    from src.config import load as load_cfg
    from src.session import Session

    cfg = load_cfg()
    store = AccountStore(cfg.path(cfg.get("storage.accounts_file")))
    host = _pick_host(store, args.uid)
    db = _open_db()
    try:
        print(f"采集号：{host.uid} {host.nickname or ''}", flush=True)
        sess = Session(cfg, {"uid": host.uid, "cookies": host.cookies,
                             "fingerprint": host.fingerprint})
        sess.rate_limit_rps = 1.0
        follows, complete = fetch_following(sess, host.uid, pages=args.pages)
        existing = NP.load_pool(db)
        existing_uids = {str(r.get("uid") or "") for r in existing}
        follow_uids = {str(r.get("uid") or "") for r in follows}
        new_rows = [r for r in follows if r["uid"] not in existing_uids]
        why = "following:" + str(host.uid)
        stale = [r for r in existing
                 if str(r.get("why") or "").strip() == why
                 and str(r.get("uid") or "") not in follow_uids]
        print(f"关注列表抓到 {len(follows)} 个（翻到末尾={complete}） · 池里已有 {len(existing)} 个"
              f" · 新增 {len(new_rows)} 个 · 将清理旧关注来源 {len(stale)} 个", flush=True)
        if not complete:
            print("提示：接口声明的关注总数与实际返回不一致；可加 --no-prune 关闭清理。",
                  flush=True)
        if args.dry:
            for r in new_rows[:10]:
                print(f"  + {r['uid']} {r['name']}", flush=True)
            if len(new_rows) > 10:
                print(f"  … 其余 {len(new_rows) - 10} 个", flush=True)
            return 0
        st = NP.sync_follows(db, host.uid, follows, prune=not args.no_prune)
        print(f"已写入数据库 nonhot_accounts：新增 {st['added']} · 更新 {st['updated']} · "
              f"清理 {st['removed']} · 未变 {st['unchanged']} · 池子共 "
              f"{len(NP.load_pool(db))} 个", flush=True)
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
