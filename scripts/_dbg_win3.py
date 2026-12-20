import datetime

from src.mongo_store import MongoStore, default_db, default_uri

st = MongoStore(default_uri(), default_db())
db = st.client["monitor"]
W = "医保惠民政策落地见效"
tz = datetime.timezone(datetime.timedelta(hours=8))
for coll in ("posts", "hot_posts"):
    docs = list(db[coll].find({"$or": [{"word": W}, {"topic": W}, {"seed": W}]}).limit(2000))
    ok = [d for d in docs if d.get("when_ts")]
    bad = [d for d in docs if not d.get("when_ts")]
    print(coll, "总", len(docs), "when_ts 有值", len(ok), "坏", len(bad))
    if ok:
        ts = sorted(d["when_ts"] for d in ok)
        print("   最早", datetime.datetime.fromtimestamp(ts[0], tz), "最晚", datetime.datetime.fromtimestamp(ts[-1], tz))
    if bad:
        print("   坏样例", [{k: d.get(k) for k in ("mid", "when", "when_ts", "src", "ts", "fetched_at")} for d in bad[:3]])
