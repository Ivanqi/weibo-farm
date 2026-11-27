"""临时：验证 contrast 段在真实数据上的样子。跑完删。"""
import sys

from src.mongo_store import MongoStore, default_db, default_uri
from src.evidence.sources import contrast as CT

word = sys.argv[1] if len(sys.argv) > 1 else "彩礼"
db = MongoStore(default_uri(), default_db()).db

rows = [dict(r) for r in db["hot_posts"].find(
    {"word": word}, {"uid": 1, "name": 1, "ts": 1, "when_ts": 1, "text": 1,
                     "likes": 1, "comments": 1, "verified_type": 1}).limit(400)]
for r in rows:
    r["_t"] = r.get("ts") or r.get("when_ts")
if len(rows) < 6:
    rows = [dict(r) for r in db["posts"].find(
        {"topic": word}, {"uid": 1, "name": 1, "when_ts": 1, "text": 1,
                          "likes": 1, "comments": 1, "verified_type": 1}).limit(400)]
    for r in rows:
        r["_t"] = r.get("when_ts")

print("样本", len(rows), "→", word)
print(CT.section(word, rows))
