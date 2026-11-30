"""出一张「账号档案卡」（actor）。

    bash mongo.sh actor 1894260514 --days 30 --write
    bash mongo.sh actor --case 留学生          # 从最近的案卷里挑号逐个出

主语是 uid：跨议题、跨事件累积，回答「谁在推」。零额外请求（领域画像读缓存）。
"""

from __future__ import annotations

import argparse
import os
import sys
import time

from src import nums as NU
from src.evidence import card as C
from src.evidence import pipeline as PL
from src.evidence import demog as DG
from src.evidence.sources import actor as AC
from src.mongo_store import MongoStore, as_db, default_db, default_uri

os.environ.setdefault("WF_LANE", "other")


def build(db, uid: str, days: int = 30, write: bool = False) -> dict:
    a = AC.analyse(db, uid, days=days)
    peers = AC._peers(db, a) if a.get("n") else []
    body = AC.render(a, peers)
    if not write:
        return {"uid": uid, "body": body, "a": a}
    head = a.get("name") or "无名"
    c = PL.raw("actor", head, body,
               "%d 条帖 / %d 个议题" % (a.get("n") or 0, a.get("n_topics") or 0),
               "近 %d 天" % days)
    c.evidence_key = "actor:%s:%d" % (uid, days)
    c.write(db, [r["mid"] for r in (a.get("rows") or [])[:20]])
    return {"uid": uid, "body": body, "a": a, "path": str(c.path)}


def _uids_from_case(db, topic: str, days: int = 7, cap: int = 12) -> list[str]:
    """从当天 spam 行的锚点批次号里取号（没有锚点就退回该议题报警行的 batch_uids）。"""
    day = time.strftime("%Y%m%d")
    col = db.client["spam"][day]
    r = col.find_one({"topic": topic, "module": "spam"}, sort=[("score", -1)])
    det = (r or {}).get("detail") or {}
    anc = det.get("anchor") or {}
    uids = [str(u) for u in (anc.get("uids") or [])][:cap]
    if uids:
        return uids
    b = det.get("batch") or {}
    return [str(u) for u in (b.get("uids") or [])][:cap]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("uid", nargs="?", default="")
    ap.add_argument("--case", default="", help="从该议题的案卷锚点里取号")
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--show", action="store_true")
    a = ap.parse_args(argv)
    db = as_db(MongoStore(default_uri(), default_db()))

    uids = []
    if a.uid:
        uids = [a.uid.strip()]
    elif a.case:
        uids = _uids_from_case(db, a.case)
        print("从案卷取到 %d 个号：%s" % (len(uids), ", ".join(uids[:6])))
    if not uids:
        print("要给 uid，或用 --case <议题>")
        return 2

    for uid in uids:
        r = build(db, uid, a.days, a.write)
        if a.show or not a.write:
            print(r["body"])
            if not a.write:
                print("\n（未写库，加 --write 落盘）\n")
        else:
            print("→ %s" % r.get("path"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
