"""把采集号的关注列表同步进非热搜账号池（config/nonhot_accounts.yaml）。

走 m.weibo.cn 的 container（与 scripts/fetch_follow.py 同一接口，避免 weibo.com
对非粉丝隐藏关注列表的门槛）：

    containerid=231051_-_friends_-_{uid}   → 每页约 20 个关注，翻页用 since_id

只做「追加」：已有账号原样保留，新关注按 uid 去重后追加，why 记
``following:<采集号 uid>``。不删除已取关的账号（避免手工维护的种子被冲掉）。

运行::

    python -m scripts.nonhot_follows --dry              # 只看会新增多少
    python -m scripts.nonhot_follows                    # 拉全量并写回账号池
    python -m scripts.nonhot_follows --uid 1894260514   # 指定采集号
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Callable

import yaml

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ACCOUNTS = ROOT / "config" / "nonhot_accounts.yaml"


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
    uid = str(u.get("id") or "").strip()
    if not uid or uid == str(host):
        return None
    return {"uid": uid, "name": str(u.get("screen_name") or "").strip()}


def following_page(session, host: str, since_id: str = "") -> tuple[list[dict], str]:
    """一页关注列表；返回 (用户行, 下一页 since_id)。

    接口 ok!=1、无 data、解析失败都抛错——不能把「被挡住」当成「关注 0 人」。
    """
    from src.endpoints import E

    url = E.templates.friends_container_m.format(uid=host)
    if since_id:
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}since_id={since_id}"
    j = session.get_json(url, referer=(E.base.m + "/u/" + str(host)))
    if str(j.get("ok")) != "1":
        raise RuntimeError(
            "关注列表接口失败：%s" % (j.get("msg") or j.get("errno") or j.get("error") or j)
        )
    data = j.get("data")
    if not isinstance(data, dict):
        raise RuntimeError("关注列表响应缺少 data")
    out: list[dict] = []
    for card in data.get("cards") or []:
        for g in (card.get("card_group") or []):
            row = _user_row(g.get("user") or {}, host)
            if row:
                out.append(row)
    nxt = str((data.get("cardlistInfo") or {}).get("since_id") or "")
    return out, nxt


def fetch_following(session, host: str, pages: int = 0,
                    log: Callable[[str], None] = print) -> tuple[list[dict], bool]:
    """按 since_id 翻完整个关注列表。

    返回 (用户列表, 是否翻到末尾)；pages=0 表示不设上限。请求失败直接抛错；
    空页且没有下一页视为结束，但不会写「抓到了 0 个」这种假成功。
    """
    users: dict[str, dict] = {}
    since = ""
    page = 0
    max_pages = pages if pages > 0 else 10_000
    while page < max_pages:
        page += 1
        rows, nxt = following_page(session, host, since)
        fresh = 0
        for r in rows:
            if r["uid"] not in users:
                users[r["uid"]] = r
                fresh += 1
        log(f"  第 {page} 页：本页 {len(rows)} · 新增 {fresh} · 累计 {len(users)}"
            f" · 下一页 {nxt or '-'}")
        if not nxt or nxt == since:
            return list(users.values()), True
        if not rows:
            # 保留了 since_id 却是空页，继续翻通常只是死循环。
            return list(users.values()), True
        since = nxt
    log(f"  达到页数上限 {max_pages}，未确认已到关注列表末尾")
    return list(users.values()), False


def load_pool(path: str | Path = DEFAULT_ACCOUNTS) -> list[dict]:
    p = Path(path)
    raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    rows = raw.get("accounts") if isinstance(raw, dict) else raw
    if not isinstance(rows, list):
        raise ValueError(f"账号池格式错误（accounts 应是列表）：{p}")
    return [r for r in rows if isinstance(r, dict) and str(r.get("uid") or "").strip()]


def merge_accounts(existing: list[dict], follows: list[dict], host: str) -> list[dict]:
    """保留已有账号，返回新增行（uid 去重）。"""
    have = {str(r.get("uid") or "").strip() for r in existing}
    out: list[dict] = []
    why = f"following:{host}"
    for r in follows:
        uid = str(r.get("uid") or "").strip()
        if not uid or uid in have:
            continue
        have.add(uid)
        out.append({"uid": uid, "name": str(r.get("name") or "").strip(), "why": why})
    return out


def append_accounts(path: str | Path, new_rows: list[dict], host: str) -> int:
    """把新行追加到 YAML 文件末尾，保留原注释与原有条目。"""
    p = Path(path)
    if not new_rows:
        return 0
    text = p.read_text(encoding="utf-8")
    if not text.endswith("\n"):
        text += "\n"
    # 只有 accounts 一个顶层键时才安全追加到文件末尾。
    raw = yaml.safe_load(text) or {}
    if not isinstance(raw, dict) or set(raw.keys()) != {"accounts"}:
        raise ValueError("账号池必须只有一个顶层键 accounts，才能安全追加")
    old_n = len(raw.get("accounts") or [])
    lines = ["", "  # --- 采集号 %s 的关注列表（scripts/nonhot_follows.py 同步）---" % host]
    for r in new_rows:
        lines.append(
            "  - {uid: %s, name: %s, why: %s}" % (
                json.dumps(str(r["uid"]), ensure_ascii=False),
                json.dumps(str(r.get("name") or ""), ensure_ascii=False),
                json.dumps(str(r.get("why") or ""), ensure_ascii=False),
            )
        )
    new_text = text + "\n".join(lines) + "\n"
    got = yaml.safe_load(new_text) or {}
    if len(got.get("accounts") or []) != old_n + len(new_rows):
        raise ValueError("追加后的账号池校验失败")
    p.write_text(new_text, encoding="utf-8")
    return len(new_rows)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="把采集号的所有关注账号同步进非热搜账号池")
    ap.add_argument("--uid", default="", help="指定采集号；省略时选 active 且 crawl 的最高健康分")
    ap.add_argument("--path", default=str(DEFAULT_ACCOUNTS))
    ap.add_argument("--pages", type=int, default=0, help="最多翻几页；0=不设上限")
    ap.add_argument("--dry", action="store_true", help="只抓取并报告，不写文件")
    args = ap.parse_args(argv)

    # 走非热搜车道，不抢 monitor/hot 的令牌；必须在请求前设置。
    os.environ.setdefault("WF_LANE", "nonhot")

    from src.antiban import AccountStore
    from src.config import load as load_cfg
    from src.session import Session

    cfg = load_cfg()
    store = AccountStore(cfg.path(cfg.get("storage.accounts_file")))
    host = _pick_host(store, args.uid)
    print(f"采集号：{host.uid} {host.nickname or ''} · 账号池：{args.path}", flush=True)
    sess = Session(cfg, {"uid": host.uid, "cookies": host.cookies,
                         "fingerprint": host.fingerprint})
    sess.rate_limit_rps = 1.0
    follows, complete = fetch_following(sess, host.uid, pages=args.pages)
    existing = load_pool(args.path)
    new_rows = merge_accounts(existing, follows, host.uid)
    print(f"关注列表抓到 {len(follows)} 个（翻到末尾={complete}）· 池里已有 {len(existing)} 个"
          f" · 新增 {len(new_rows)} 个", flush=True)
    if args.dry:
        for r in new_rows[:10]:
            print(f"  + {r['uid']} {r['name']}", flush=True)
        if len(new_rows) > 10:
            print(f"  … 其余 {len(new_rows) - 10} 个", flush=True)
        return 0
    n = append_accounts(args.path, new_rows, host.uid)
    print(f"已写入 {args.path}：新增 {n} 个，池子共 {len(load_pool(args.path))} 个", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
