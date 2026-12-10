"""转化痕迹扫描：券/商品卡/买家自述（2026-12-10，用户②）。

    bash→"$PY" -m scripts.convert_scan --words 好价,代言,那威去世 --days 7

零请求，只读 `monitor.hot_posts` 与 `monitor.comments`。
输出刻意并列**商业词与事件词**：没有对照组的百分比读不出任何东西。
"""

from __future__ import annotations

import argparse
import time

from src import convert as CV
from src.mongo_store import MongoStore, default_db, default_uri


def _coll(db, name):
    return db.client["monitor"][name]


def _rows(db, word: str, days: float) -> tuple:
    cut = time.time() - days * 86400
    posts = list(_coll(db, "hot_posts").find(
        {"word": word, "ts": {"$gte": cut}},
        {"_id": 0, "mid": 1, "uid": 1, "text": 1, "when_ts": 1, "ts": 1}).limit(2000))
    mids = [str(p.get("mid") or "") for p in posts if p.get("mid")]
    comments = []
    for i in range(0, len(mids), 200):
        # 字段名是 `mid`（= 它所属的那条锚点帖），不是 `seed` ——
        # 2026-12-10 第一版写 `seed`，查出来 0 行，看起来像「没抓到评论」（R4 类事故）。
        comments.extend(_coll(db, "comments").find(
            {"mid": {"$in": mids[i:i + 200]}},
            {"_id": 0, "text": 1, "uid": 1}).limit(5000))
    return posts, comments


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--words", required=True)
    ap.add_argument("--days", type=float, default=7.0)
    ap.add_argument("--show", type=int, default=2)
    a = ap.parse_args()
    db = MongoStore(default_uri(), default_db())
    words = [w.strip() for w in a.words.split(",") if w.strip()]
    out = {}
    for w in words:
        posts, comments = _rows(db, w, a.days)
        m = CV.metrics(posts, comments)
        m["word"] = w
        out[w] = m
        print("\n=== %s ===" % w)
        print(CV.line(m))
        if a.show:
            for k, ex in (m.get("examples") or {}).items():
                for s in (ex or [])[:a.show]:
                    print("   [%s] %s" % (k, s.replace("\n", " ")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
