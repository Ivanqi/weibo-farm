"""用当前代码重跑一条议题级判据，并把结果写回当天的集合。

用途：判据口径改了（比如 2026-11-27 给 spam 加「锚点」），历史行里没有新字段，
证据卡就只能读到旧结构。这个脚本按 monitor 的同一窗口重算一次，覆盖那一行，
不动别的行、不动 posts。

    python -m scripts.rejudge --day 20261127 --topic 留学生 --module spam --write
    python -m scripts.rejudge --day 20261127 --topic 留学生 --module spam       # 只看
"""
from __future__ import annotations

import argparse
import sys
import time

from src.config import load as load_cfg
from src.mongo_store import MongoStore, default_db, default_uri

LINE = {"abstract": "whistle"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", required=True, help="20261127")
    ap.add_argument("--topic", required=True)
    ap.add_argument("--module", default="spam")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()

    db = MongoStore(default_uri(), default_db())
    cfg = load_cfg()

    from src import detectors as DS
    det = DS.build([a.module])[0] if hasattr(DS, "build") else None
    if det is None:
        print("找不到判据", a.module)
        return 1

    wh = float(getattr(det, "window_h", 0) or 0)
    since = time.time() - wh * 3600 if wh > 0 else 0
    rows = db.posts_of(a.topic, limit=100000, since=since) if since else db.posts_of(a.topic, limit=100000)
    print(f"{a.topic} · {a.module} · 窗口 {wh:.0f}h → {len(rows)} 条帖")

    outs = det.check(rows, topic=a.topic)
    # 议题级判据可能返回多条（每帖一条）；取 topic 级那条（mid 为空/__topic__）
    got = None
    for o in outs:
        if not getattr(o, "mid", ""):
            got = o
            break
    got = got or outs[0]
    _code = getattr(got, "code", "") or ""
    if not _code and a.module == "spam":
        from src.det_spam import code_of as _code_of
        _code = _code_of(getattr(got, "verdict", ""))
    d = got.detail if isinstance(got.detail, dict) else {}
    print(f"结论 {got.verdict} · score {got.score} · hit {got.hit}")
    anc = d.get("anchor") or {}
    if anc.get("kind") == "text":
        print(f"锚点 text · {anc.get('name')}（uid {anc.get('uid')}）{anc.get('n_posts')} 条 · 相似度 {anc.get('overlap')}")
        print(f"  那段：{(anc.get('text') or '')[:60]}")
    elif anc.get("seed"):
        print(f"锚点 seed={anc.get('seed')} · {anc.get('n_uids')} 号")
        seed = db.posts.find_one({"mid": anc["seed"]}) or {}
        print(f"  原帖：{(seed.get('text') or '')[:60]}")
    else:
        print("锚点：无（这批号没有共同转发的原帖）")

    if not a.write:
        print("（未写库，加 --write 覆盖当天那一行）")
        return 0

    coll = db.client[LINE.get(a.module, a.module)][a.day]
    q = {"topic": a.topic, "module": a.module, "mid": ""}
    if not coll.find_one(q):
        q = {"topic": a.topic, "module": a.module}
    r = coll.update_many(
        q,
        {"$set": {"verdict": got.verdict, "score": got.score, "hit": bool(got.hit),
                    # 结构化判词：文本会改措辞，code 不改（R31）
                    "code": _code,
                  "detail": d, "at": time.time(),
                  "rejudged": time.strftime("%Y-%m-%d %H:%M:%S")}},
    )
    print(f"已覆盖 {r.modified_count} 行 → {coll.full_name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
