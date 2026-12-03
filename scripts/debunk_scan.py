"""把「辟谣汇总帖」拆成条目，落 `monitor.debunk_items`（2026-12-02）。

数据来源全是已有的：`hot_posts` 里带 `#联合辟谣#`/`#今日辟谣#` 的官方日汇总。
搜索接口只给前 150 字，所以对截断的那些用 `statuses/extend` 补全文（1 请求/条，
按文案去重后一天通常十几条 —— 同一段汇总会被十几个政务号各发一遍）。
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import re
import sys

from src import debunk as DB
from src import links as LK
from src import nums as NU
from src import safe
from src.mongo_store import MongoStore, as_db, default_db, default_uri

CST = datetime.timezone(datetime.timedelta(hours=8))
RE_TAIL = re.compile(r"…+\s*全文|\.\.\.\s*全文")


def _key(text: str) -> str:
    return hashlib.sha1(DB.plain(text)[:120].encode("utf-8")).hexdigest()[:16]


def _roundups(db, days: float, limit: int) -> list[dict]:
    cut = (datetime.datetime.now(CST) - datetime.timedelta(days=days)).timestamp()
    q = {"ts": {"$gte": cut}, "text": {"$regex": "联合辟谣|今日辟谣|网络辟谣标签|辟谣标签"}}
    rows = list(db["hot_posts"].find(q, {"text": 1, "name": 1, "mid": 1, "when": 1,
                                         "when_ts": 1, "uid": 1}, limit=limit))
    seen, out = set(), []
    for r in rows:
        k = _key(r.get("text") or "")
        if k in seen:                    # 同一段汇总被 N 个政务号各发一遍，只解析一次
            continue
        seen.add(k)
        r["_key"] = k
        out.append(r)
    return out, len(rows)


KEYWORDS = ("今日辟谣", "联合辟谣", "辟谣")


def _search_roundups(db, pages: int) -> int:
    """按关键词直搜汇总帖，写进 `hot_posts`（src="debunk"），返回新增条数。

    为什么不用「等它上热搜」：地方辟谣号发的汇总几乎永远上不了主榜，
    但我们只需要它的文本当条目源，不需要它在榜上。
    """
    from src.config import load as _load
    from scripts import hot_probe as HP
    cli = HP._client(_load())
    coll = db["hot_posts"]
    n_new = 0
    for kw in KEYWORDS:
        for pg in range(1, pages + 1):
            try:
                items = cli.search(kw, page=pg) or []
            except Exception as e:                    # noqa: BLE001
                safe.skip(__file__, e)
                break
            for it in items:
                txt = str(it.get("text") or "")
                if not DB.is_roundup(txt):
                    continue
                mid = str(it.get("mid") or it.get("id") or "")
                if not mid:
                    continue
                if coll.find_one({"mid": mid}, {"_id": 1}):
                    continue
                doc = {"mid": mid, "text": txt, "name": (it.get("user") or {}).get("screen_name", ""),
                       "uid": str((it.get("user") or {}).get("id", "")), "word": kw,
                       "src": "debunk", "ts": datetime.datetime.now(CST).timestamp(),
                       "when": it.get("created_at", ""), "when_ts": 0.0,
                       "likes": NU.to_int(it.get("attitudes_count"), 0),
                       "reposts": NU.to_int(it.get("reposts_count"), 0),
                       "comments": NU.to_int(it.get("comments_count"), 0)}
                coll.insert_one(doc)
                n_new += 1
    return n_new


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=3.0)
    ap.add_argument("--limit", type=int, default=300)
    ap.add_argument("--fetch", type=int, default=0, help="补全文的最大条数（-1=全补，0=不补）")
    ap.add_argument("--search", type=int, default=0,
                    help="额外用关键词搜几页汇总帖（今日辟谣/联合辟谣/辟谣），1 页约 10 条")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--show", type=int, default=6)
    a = ap.parse_args()

    db = as_db(MongoStore(default_uri(), default_db()))
    rows, n_raw = _roundups(db, a.days, a.limit)
    if a.search:
        n_new = _search_roundups(db, a.search)
        print("定向搜索补采汇总帖：新增 %d 条" % n_new)
        rows, n_raw = _roundups(db, a.days, a.limit + n_new)
    print("辟谣汇总帖：原始 %d 条 · 文案去重后 %d 条（近 %.0f 天）" % (n_raw, len(rows), a.days))

    gj = None
    if a.fetch:
        from src.config import load as _load
        from scripts import hot_probe as HP
        cli = HP._client(_load())
        gj = getattr(cli.s, "get_json", None) or cli.get_json

    coll = db.client["monitor"][DB.COLL]
    if a.write:
        coll.delete_many({})          # 每天重算：条目是派生物，留着旧版会让同一句重复计数
    total_items, n_fetch, n_zero = 0, 0, 0
    for r in rows:
        txt = DB.plain(r.get("text") or "")
        _cap_left = (a.fetch < 0) or (a.fetch > n_fetch)
        if gj and _cap_left and RE_TAIL.search(txt):
            info = LK.fetch(gj, str(r.get("mid")))
            n_fetch += 1
            long_txt = LK.fetch.__doc__ and ""
            # LK.fetch 只返回商品信息，长文正文要自己拿
            try:
                d = gj(LK.EXTEND_URL % r.get("mid")) or {}
                data = d.get("data") if isinstance(d.get("data"), dict) else {}
                long_txt = data.get("longTextContent") or ""
            except Exception as e:                        # noqa: BLE001
                safe.skip(__file__, e)
            if long_txt:
                txt = DB.plain(long_txt)
        p = DB.parse({**r, "text": txt})
        if not p["n_items"]:
            n_zero += 1
            continue
        total_items += p["n_items"]
        if a.write:
            docs = [{"_id": "%s:%d" % (r["_key"], i), "text": it, "mid": p["mid"],
                     "name": p["name"], "when_ts": p["when_ts"], "day": str(r.get("day") or ""),
                     "at": datetime.datetime.now(CST).isoformat(timespec="seconds")}
                    for i, it in enumerate(p["items"])]
            for d0 in docs:
                coll.replace_one({"_id": d0["_id"]}, d0, upsert=True)
    print("补全文 %d 条 · 拆出条目 %d 条 · 空条目帖 %d 条%s"
          % (n_fetch, total_items, n_zero, "（已写库）" if a.write else ""))
    if a.show:
        cur = coll.find({}).sort("when_ts", -1).limit(a.show)
        for it in cur:
            print("  · [%s] %s" % (it.get("name", "")[:10], str(it.get("text") or "")[:70]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
