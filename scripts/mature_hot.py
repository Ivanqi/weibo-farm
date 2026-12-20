"""给热搜抽象帖回填「成熟度」：过 12~24 小时再看它涨没涨。

为什么需要这一步：热搜帖抓下来时 p90 只有 4 个赞、53% 是 0 赞，而 `abstract_hot`
是在「刚发布」那一刻判的。0 赞有两种完全不同的含义——
「没人看」（没价值）和「还没到时候」（发布龄中位 0.7 小时）。
用 `abstract_mature` 把这两类分开：判形态时先不看赞，过一晚再回填真实互动。

判据（两个条件满足之一即算成熟）：
- 发布龄 ≥ 24 小时（该涨的都涨完了）
- 赞 ≥ `MIN_LIKES(100)`（已经明确出圈，早就是成熟素材了）

用法：
    bash mongo.sh mature                    # 回填一批（默认 12 小时以上、80 条）
    bash mongo.sh mature --min-age-h 24 --limit 200
    bash mongo.sh mature --report           # 只看分布，不发请求
"""
from __future__ import annotations

import argparse
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from src.endpoints import E

from src.mongo_store import MongoStore, default_db, default_uri   # noqa: E402

COLL = "hot_posts"
MIN_LIKES = 100          # 与 src/abstract.py 的口径一致
SLEEP = 1.2              # 主页/正文接口的硬节流，别调小


def _db():
    return MongoStore(default_uri(), default_db()).db


def _get_json():
    """借用 hot_probe 的客户端（采集号，H5 端 cookie）。"""
    from src.config import load as load_cfg
    from scripts import hot_probe as HP
    cli = HP._client(load_cfg())
    return getattr(getattr(cli, "s", None), "get_json", None) or cli.get_json


def pending(db, min_age_h: float, limit: int) -> list[dict]:
    """待回填的帖（按 mid 去重：一条帖可能挂在好几个热搜词下）。"""
    cut = time.time() - min_age_h * 3600
    q = {"abstract_at": {"$exists": True},
         "abstract_mature": {"$ne": True},
         "ts": {"$lte": cut}}
    seen: set[str] = set()
    out = []
    for d in db[COLL].find(q).sort("ts", 1):
        mid = str(d.get("mid") or "")
        if not mid or mid in seen:
            continue
        seen.add(mid)
        out.append(d)
        if len(out) >= limit:
            break
    return out


def fetch(get_json, mid: str) -> dict:
    """取一条帖的当前互动数（`statuses/show` 把字段放在顶层）。"""
    d = get_json(f'{E.base.m}/api/statuses/show?id={mid}') or {}
    u = d.get("data") if isinstance(d.get("data"), dict) else d
    if not isinstance(u, dict):
        return {}
    return {"likes": int(u.get("attentions_count") or 0),
            "reposts": int(u.get("reposts_count") or 0),
            "comments": int(u.get("comments_count") or 0)}


def run(db, get_json, min_age_h: float, limit: int) -> dict:
    rows = pending(db, min_age_h, limit)
    stat = Counter()
    now = time.time()
    for d in rows:
        mid = str(d.get("mid"))
        try:
            cur = fetch(get_json, mid)
        except Exception as e:                      # 单条失败不挡整批
            stat["失败"] += 1
            print(f"  × {mid} {str(e)[:60]}")
            continue
        if not cur:
            stat["抓不到"] += 1
            continue
        age_h = max(0.0, (now - float(d.get("ts") or now)) / 3600.0)
        mature = age_h >= 24 or cur["likes"] >= MIN_LIKES
        upd = {"likes": cur["likes"], "reposts": cur["reposts"],
               "comments": cur["comments"], "mature_at": now,
               "abstract_mature": bool(mature), "abstract_age_h": round(age_h, 1)}
        db[COLL].update_many({"mid": mid}, {"$set": upd})
        stat["成熟" if mature else "未成年"] += 1
        if cur["likes"] >= MIN_LIKES:
            stat["过了100赞"] += 1
        time.sleep(SLEEP)
    return dict(stat)


def report(db) -> None:
    """成熟度分布：判了抽象的帖里，多少已经过 100 赞、多少还是凉的。

    注意基线是 `abstract_at` 存在（=判过形态，无论命中与否），不是 `abstract_hot`。
    第一版只统计 `abstract_hot: True`，回填了 60 条却显示「已回填 0 条」——
    因为那 60 条大多是判为非抽象的帖。
    """
    base = {"abstract_at": {"$exists": True}}
    total = db[COLL].count_documents(base)
    hit = db[COLL].count_documents({**base, "abstract_hot": True})
    matured = db[COLL].count_documents({**base, "abstract_mature": True})
    hot100 = db[COLL].count_documents({**base, "abstract_hot": True,
                                       "likes": {"$gte": MIN_LIKES}})
    # 判为非抽象、后来却涨起来的：可能是判据漏了（比命中更重要的一条线）
    miss = db[COLL].count_documents({**base, "abstract_hot": {"$ne": True},
                                     "likes": {"$gte": MIN_LIKES}})
    print(f"判过形态 {total} 条（其中判抽象 {hit}）· 已回填成熟度 {matured} 条")
    print(f"判抽象的里赞≥{MIN_LIKES}：{hot100} 条 · 判非抽象却赞≥{MIN_LIKES}：{miss} 条（疑似漏判）")
    pipe = [{"$match": {**base, "abstract_mature": True}},
            {"$group": {"_id": "$abstract_domain", "n": {"$sum": 1},
                        "hit": {"$sum": {"$cond": [{"$gte": ["$likes", MIN_LIKES]}, 1, 0]}},
                        "likes_med": {"$avg": "$likes"}}}]
    rows = sorted(db[COLL].aggregate(pipe), key=lambda r: -r["n"])
    if rows:
        print(f"\n{'域':<8}{'已回填':>7}{'过100赞':>8}{'均赞':>7}")
        for r in rows:
            print(f"{(r['_id'] or '-'):<8}{r['n']:>7}{r['hit']:>8}{r['likes_med']:>7.1f}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="热搜抽象帖的成熟度回填")
    ap.add_argument("--min-age-h", type=float, default=12.0)
    ap.add_argument("--limit", type=int, default=80)
    ap.add_argument("--report", action="store_true", help="只看分布，不发请求")
    args = ap.parse_args(argv)

    db = _db()
    if args.report:
        report(db)
        return 0
    get_json = _get_json()
    st = run(db, get_json, args.min_age_h, args.limit)
    print(f"回填完成：{st}")
    report(db)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
