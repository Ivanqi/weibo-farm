import json

from src.mongo_store import MongoStore, default_db, default_uri

st = MongoStore(default_uri(), default_db())
db = st.client["monitor"]
W = "医保惠民政策落地见效"
docs = list(db["hot_posts"].find({"word": W}).limit(20))
print("n", len(docs))
for d in docs[:6]:
    print({k: d.get(k) for k in ("mid", "word", "when", "when_ts", "when_iso", "ts", "ts_iso", "src", "synthetic")})
