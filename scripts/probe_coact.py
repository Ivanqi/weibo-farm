"""验证 GraphDB.internal_coact 与 coordinated 证据接线。"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config import load
from src.graphdb import GraphDB
from src.early import EarlyDetector, FactBase, Post

cfg = load()
db = GraphDB(cfg.path("data/graph.kuzu"))
print(f"库 {db}")

# 1) 拿库里转发最多的帖子，取它的全部转发者当「一批号」
hot = db.hot_accounts(since=0, limit=400)
uids = [u for u, _ in hot]
print(f"\n库里 {len(uids)} 个有转发记录的号，取它们一起查内部共转")

t0 = time.time()
pairs = db.internal_coact(uids, min_shared=2, limit=10)
dt = (time.time() - t0) * 1000
print(f"internal_coact({len(uids)} 号) 耗时 {dt:.0f} ms，命中 {len(pairs)} 对")
for a, b, n in pairs[:8]:
    print(f"  {a} ↔ {b}  共同 {n} 条")

# 2) 同一批号分别用 co_actors 逐个查，比耗时
t0 = time.time()
single = []
for u in uids[:40]:
    single.extend(db.co_actors(u, min_shared=2, limit=5))
dt2 = (time.time() - t0) * 1000
print(f"\n逐个 co_actors(前 40 号) 耗时 {dt2:.0f} ms，拿到 {len(single)} 条（有大量重复）")
print(f"→ 批量版 {dt:.0f} ms vs 逐个版（40 号）{dt2:.0f} ms")

# 3) coord 真的会进证据吗
det = EarlyDetector(cfg, FactBase(cfg.path("data/facts.yaml")))
mk = lambda i, t, ts: Post(mid=f"x{i}", uid=f"u{i}", name=f"n{i}", verified_type=-1,
    text=t, raw_time="", ts=ts, reposts=1, comments=0, likes=0, has_video=False,
    source="", is_original=True, followers=100, query="t")
posts = [mk(1, "厉娜商务报价一百八十万，某品牌方透露的", 1762300000),
         mk(2, "厉娜商务报价十万，跟她团队对过", 1762310000)]
base = det.scan(posts, slug="t", claim="厉娜商务报价被曝180万", subject="厉娜")
withc = det.scan(posts, slug="t", claim="厉娜商务报价被曝180万", subject="厉娜",
                 coord="这批账号不是临时聚到一起的：@n1 与 @n2 共同转发 5 条")
print(f"\n无 coord: {base.stance} 证据 {len(base.evidence)} 条 → {[e.kind for e in base.evidence]}")
print(f"有 coord: {withc.stance} 证据 {len(withc.evidence)} 条 → {[e.kind for e in withc.evidence]}")
print(f"priority {base.priority:.2f} → {withc.priority:.2f}")
db.close()
