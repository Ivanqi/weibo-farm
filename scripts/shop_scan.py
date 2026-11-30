"""把电商域的帖按「商品卡 id」重新分组（B 步骤）。

⚠ 2026-11-29 判定：**不投产**。实测 56 帖只解析出 2 个商品卡（3.6%），
且每个商品只有 1 帖，组不出「一批」。原因不是解析写错（`<a href>` 里的 id 已修好），
而是券帖多数是纯文本，本身没有商品卡对象。结论写进了 `docs/collection.md`
「电商域商品主键：判停」。留着这个脚本只是为了「哪天换数据源」或「查个案」用，
**不要接进 cards_watch，也不要按它出卡**。

用法：
    python -m scripts.shop_scan --days 3 --resolve 60 --show 12
    python -m scripts.shop_scan --days 3 --resolve 200 --write   # 把 shop 写回 hot_posts

两件事：
1. `--resolve N`：对最近 N 条还没有 `shop` 字段的电商帖，抓长文抠商品卡（每帖 1 请求）。
2. 分组：同一商品 id 被多少个号、在多少分钟内发过；用 `src.scamdomains.alarm()` 判。

为什么值得做：电商域的关键词（好价/百亿补贴/领券）只是采集入口，一个词下 500 条帖
各说各的商品，没有共同主体；商品卡 id 才是「标的」。有了它，
「同一商品被 8 个号在 5 分钟内发」这种句子第一次可算。
"""

from __future__ import annotations

import argparse
import os
import time
from collections import defaultdict

from src import links as LK
from src import scamdomains as SD
from src import generator as SK
from src.mongo_store import MongoStore, as_db, default_db, default_uri

os.environ.setdefault("WF_LANE", "card")

DOM = "电商带货"
SLEEP = 1.2


def _db():
    return as_db(MongoStore(default_uri(), default_db()))


def _cli():
    from src.config import load
    from scripts import hot_probe as HP
    c = HP._client(load())
    gj = getattr(getattr(c, "s", None), "get_json", None) or getattr(c, "get_json", None)
    return gj


def resolve(db, gj, days: float, budget: int, write: bool = False) -> int:
    """给还没有 shop 字段的电商帖补商品卡 id。"""
    cut = time.time() - days * 86400
    q = {"dom": DOM, "ts": {"$gte": cut},
         "$or": [{"shop": {"$in": ["", None]}}, {"shop": {"$exists": False}}]}
    todo = list(db["hot_posts"].find(q, {"mid": 1}).limit(budget))
    n = 0
    for r in todo:
        mid = r.get("mid")
        if not mid:
            continue
        got = LK.fetch(gj, mid)
        n += 1
        if write:
                db["hot_posts"].update_one({"_id": r["_id"]},
                                       {"$set": {"shop": got["shop"],
                                                 "shop_item": got["item"],
                                                 "shop_at": time.time()}})
        time.sleep(SLEEP)
    return n


def _media(name: str) -> bool:
    from src import account_kind as AK
    return AK.kind_of(name) in ("media", "gov", "org")


def report(db, days: float = 3.0, show: int = 12) -> None:
    cut = time.time() - days * 86400
    rows = list(db["hot_posts"].find(
        {"dom": DOM, "ts": {"$gte": cut}, "shop": {"$nin": ["", None]}},
        {"shop": 1, "uid": 1, "name": 1, "text": 1, "when_ts": 1, "likes": 1}).limit(8000))
    g: dict[str, list] = defaultdict(list)
    for r in rows:
        g[r["shop"]].append(r)
    print("带商品卡的帖 %d 条 · 涉及商品 %d 个" % (len(rows), len(g)))
    if not g:
        print("还没有解析过商品卡：先跑 --resolve N")
        return
    print("%-16s%5s%5s%6s%6s%8s  %s" % ("商品卡", "帖", "号", "峰值", "骨架", "媒体", "判定"))
    for shop, rs in sorted(g.items(), key=lambda kv: -len(kv[1]))[:show]:
        b: dict[int, set] = {}
        for r in rs:
            tt = r.get("when_ts") or 0
            if isinstance(tt, (int, float)) and tt:
                b.setdefault(int(tt // 60), set()).add(str(r.get("uid")))
        peak = max([len(v) for v in b.values()] or [0])
        sk: dict[str, set] = {}
        for r in rs:
            sk.setdefault(SK.skeleton((r.get("text") or "")[:300]), set()).add(str(r.get("uid")))
        skel = max([len(v) for v in sk.values()] or [0])
        media = sum(1 for r in rs if _media(r.get("name") or "")) / len(rs)
        ok, why = SD.alarm(peak, skel, media, len(rs))
        print("%-16s%5d%5d%6d%6d%7.0f%%  %s%s" % (
            shop[:14], len(rs), len({r.get("uid") for r in rs}), peak, skel,
            media * 100, "⚠ " if ok else "", why))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=3.0)
    ap.add_argument("--resolve", type=int, default=0, help="解析多少条帖的长文（每帖 1 请求）")
    ap.add_argument("--show", type=int, default=12)
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args(argv)
    db = _db()
    if a.resolve:
        n = resolve(db, _cli(), a.days, a.resolve, write=a.write)
        print("解析 %d 条%s" % (n, "（已写回 shop 字段）" if a.write else "（未写回，加 --write）"))
    report(db, a.days, a.show)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
