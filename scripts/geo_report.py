#!/usr/bin/env python
"""属地 × 议题对照：账号自报 IP 属地在这个议题里怎么分布。

用途
----
这是证据卡里「最容易被读者自己复现」的一项：点开任意一个主页，右上角就写着
「IP属地：X」。所以它不需要我们解释判据，读者自己就能核对。

口径（必须写在输出里）
----------------------
* 属地来自 `profile/detail` 的 `ip_location`，是**当前**自报的 IP 属地，
  不是注册地，也不是发文时的 IP；
* 只统计「核过属地」的号，分母写出来（`n_geo`），未核验的不进分母；
* 单一议题里某属地占比高，可能只是这个议题本身的方言/地域属性
  （例如「彩礼」在河南/山东的讨论本来就多），所以要和**其他议题**比。

用法
----
    "$PY" -u -m scripts.geo_report                 # 全议题
    "$PY" -u -m scripts.geo_report --topic 彩礼
    "$PY" -u -m scripts.geo_report --days 7 --top 6
"""
from __future__ import annotations

import argparse
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import vetting as V                                  # noqa: E402
from src.mongo_store import MongoStore, as_db, default_db, default_uri  # noqa: E402


def geo_of(cache: dict) -> dict[str, dict]:
    """uid -> {ip, reg_day, age_months}（只取缓存，不发请求）。"""
    out = {}
    for uid, v in (cache or {}).items():
        if v.get("ip") or v.get("reg_day"):
            out[str(uid)] = {"ip": v.get("ip"), "reg_day": v.get("reg_day"),
                             "age_months": v.get("age_months"),
                             "name": v.get("name") or ""}
    return out


def by_topic(db, geo: dict[str, dict], days: float, topic: str = "") -> list[dict]:
    since = time.time() - days * 86400
    q: dict = {"fetched_at": {"$gte": since}}
    if topic:
        q["topic"] = topic
    rows = list(as_db(db)["posts"].find(q, {"_id": 0, "topic": 1, "uid": 1}))
    per: dict[str, dict] = {}
    for r in rows:
        uid = str(r.get("uid") or "")
        t = r.get("topic") or ""
        d = per.setdefault(t, {"topic": t, "uids": set(), "geo": Counter(),
                               "reg": Counter()})
        d["uids"].add(uid)
        g = geo.get(uid)
        if not g:
            continue
        if g.get("ip"):
            d["geo"][g["ip"]] += 1
        if g.get("reg_day"):
            d["reg"][g["reg_day"][:4]] += 1     # 只看注册年份
    out = []
    for t, d in per.items():
        n_geo = sum(d["geo"].values())
        top = d["geo"].most_common(3)
        out.append({"topic": t, "n_uids": len(d["uids"]), "n_geo": n_geo,
                    "top": top, "share": round(top[0][1] / n_geo, 2) if top else 0,
                    "reg_years": d["reg"].most_common(3)})
    out.sort(key=lambda x: -x["n_uids"])
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="属地 × 议题对照（只用已核验过的号）")
    ap.add_argument("--days", type=float, default=7.0)
    ap.add_argument("--topic", default="")
    ap.add_argument("--top", type=int, default=4)
    a = ap.parse_args(argv)

    db = MongoStore(default_uri(), default_db()).db
    geo = geo_of(V.load_cache())
    print("已核验属地/注册日：%d 个号（来源 data/vet/users.json 缓存，不发请求）\n" % len(geo))
    if not geo:
        print("缓存是空的：先跑 scripts.vet_dups 或 scripts.vet_regdays 核一批号")
        return 0

    rows = by_topic(db, geo, a.days, a.topic)
    print("%-10s %6s %6s  %-26s %-18s" % ("议题", "账号", "有属地", "属地 top（占比）", "注册年份 top"))
    print("-" * 78)
    for r in rows[:14]:
        top = "、".join("%s %d" % (k, v) for k, v in r["top"][:a.top]) or "-"
        yrs = "、".join("%s %d" % (k, v) for k, v in r["reg_years"][:2]) or "-"
        print("%-10s %6d %6d  %-26s %-18s" % (r["topic"], r["n_uids"], r["n_geo"], top, yrs))
    print("")
    print("口径：属地是账号**当前**自报的 IP 属地，不是注册地；分母只算已核验的号。")
    print("     某属地占比高可能只是议题本身的地域属性，要和别的议题比才有意义。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
