import datetime

from src.mongo_store import MongoStore, default_db, default_uri

st = MongoStore(default_uri(), default_db())
db = st.client["monitor"]
W = "医保惠民政策落地见效"
print("collections:", [c for c in db.list_collection_names() if "hot" in c or "item" in c])

# 榜单快照里这个词出现过几次
n = 0
rows = []
for d in db["hot_items"].find({"word": W}).sort("at", 1):
    rows.append(d)
    n += 1
print("hot_items 命中", n)
for d in rows[-6:]:
    print({k: d.get(k) for k in ("at", "ts", "word", "rank", "hot")})

# 今天总快照数
today0 = datetime.datetime(2026, 12, 13, tzinfo=datetime.timezone(datetime.timedelta(hours=8)))
cut = today0.timestamp()
print("今日快照批次数:", len(db["hot_items"].distinct("ts", {"ts": {"$gte": cut}})))
print("今日 15:40~16:00 的批次:", sorted(
    set(round(t) for t in db["hot_items"].distinct("ts", {"ts": {"$gte": cut + 15 * 3600, "$lt": cut + 16 * 3600}})))[:8])

# hot_posts 里这个词的帖时间范围
ps = list(db["hot_posts"].find({"word": W}, {"when_ts": 1, "mid": 1}).limit(5000))
ts = sorted(p.get("when_ts") or 0 for p in ps)
print("hot_posts 帖", len(ps), "最早", datetime.datetime.fromtimestamp(ts[0], today0.tzinfo) if ts else None,
      "最晚", datetime.datetime.fromtimestamp(ts[-1], today0.tzinfo) if ts else None)
