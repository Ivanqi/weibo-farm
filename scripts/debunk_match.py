"""把官方辟谣条目和**热搜词条/说法**配对（2026-12-02）。

为什么换配对对象：官方辟谣汇总覆盖全站（哈尔滨洗浴、兰大招生、伪造警情），
而 `rumor` 线只盯 16 个采集议题 —— 两边种群不重合，实测 937 条谣言说法 0 命中。
热搜词条才是和辟谣汇总同种群的东西，所以配对对象换成它。

输出：哪些热搜说法被官方辟过谣、本说法多少帖、倍数多少（倍数大 = 辟谣没人看）。
"""

from __future__ import annotations

import argparse
import datetime
import sys

from src import claims as CL
from src import debunk as DB
from src.mongo_store import MongoStore, as_db, default_db, default_uri

CST = datetime.timezone(datetime.timedelta(hours=8))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=2.0)
    ap.add_argument("--min-shared", type=int, default=6)
    ap.add_argument("--min-posts", type=int, default=3)
    ap.add_argument("--top", type=int, default=20, help="最多列多少条命中")
    a = ap.parse_args()

    db = as_db(MongoStore(default_uri(), default_db()))
    items = list(db.client["monitor"][DB.COLL].find({}).limit(5000))
    print("辟谣条目 %d 条" % len(items))
    if not items:
        print("（先去跑 scripts.debunk_scan --write 才有条目）")
        return 0

    cut = (datetime.datetime.now(CST) - datetime.timedelta(days=a.days)).timestamp()
    rows = list(db["hot_posts"].find({"ts": {"$gte": cut}},
        {"text": 1, "uid": 1, "name": 1, "mid": 1, "when": 1, "word": 1,
         "likes": 1, "reposts": 1, "comments": 1}, limit=60000))
    clusters = [c for c in CL.cluster(rows, key_time="ts")
                if c["n_posts"] >= a.min_posts and c["n_uids"] >= 2]
    print("热搜说法簇 %d 个（≥%d 帖）" % (len(clusters), a.min_posts))

    hits = []
    for c in clusters:
        ms = DB.match(items, c["rep"], need=a.min_shared)
        if ms:
            hits.append((c, ms))
    hits.sort(key=lambda x: -x[0]["n_posts"])
    print("被官方辟谣对上的说法：%d 个" % len(hits))
    for c, ms in hits[:a.top]:
        it = ms[0]
        print("  · %s…" % c["rep"][:40])
        print("      本说法 %d 帖 / %d 号 || 官方辟谣：%s（%s）"
              % (c["n_posts"], c["n_uids"], str(it.get("text"))[:56], str(it.get("name"))[:10]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
