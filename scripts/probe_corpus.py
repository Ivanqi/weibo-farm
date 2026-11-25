"""探测：1000 条自然样本从哪来，传播量分布长什么样。
只拉榜单 + 搜索，不碰转发链（那是下一步的事）。"""
import json, statistics, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import boards
from src.antiban import AccountStore
from src.client import WeiboClient
from src.config import load
from src.rumor import RumorTracker
from src.session import Session

cfg = load()
st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies, "fingerprint": st.fingerprint})
sess.ensure_m_weibo()
client = WeiboClient(sess)
tr = RumorTracker(cfg, client)

bs = boards.fetch(client, limit=0)
print(f"榜单 {len(bs)} 条")
for t in bs[:1]:
    print(f"  样例 {t.name} / {t.board} / heat={t.heat}")

# 取上升榜 + 文娱榜 + 实时榜前若干，去重
seen, topics = set(), []
for b in ("rising", "entertainment", "realtime"):
    for t in bs:
        if t.board == b and t.name not in seen and not t.skip_reason():
            seen.add(t.name); topics.append(t)
print(f"\n可用话题 {len(topics)}")
print("  上升", sum(1 for t in topics if t.board=="rising"),
      "文娱", sum(1 for t in topics if t.board=="entertainment"),
      "实时", sum(1 for t in topics if t.board=="realtime"))

# 前 20 个话题各搜 50 条，看 reposts 分布
posts = []
for i, t in enumerate(topics[:20], 1):
    try:
        got = tr.collect([t.name], pages=2)
    except Exception as e:
        print(f"  [{i}] {t.name[:20]} 失败 {e}"); continue
    posts.extend(got)
    print(f"  [{i}] {t.name[:24]:<24} {len(got):>3} 条  "
          f"转发均 {statistics.mean([p.reposts for p in got] or [0]):.1f}")

# 去重
by = {}
for p in posts:
    by[p.mid] = p
posts = list(by.values())
rp = sorted([p.reposts for p in posts], reverse=True)
print(f"\n样本 {len(posts)} 条（去重后）")
print(f"  转发 0: {sum(1 for x in rp if x==0)}  "
      f"1-9: {sum(1 for x in rp if 1<=x<10)}  "
      f"10-99: {sum(1 for x in rp if 10<=x<100)}  "
      f"100-999: {sum(1 for x in rp if 100<=x<1000)}  "
      f">=1000: {sum(1 for x in rp if x>=1000)}")
if rp:
    print(f"  p50 {statistics.median(rp):.0f}  p90 {rp[int(len(rp)*0.1)]}  max {rp[0]}")
    print(f"  top10 {rp[:10]}")
Path("data/corpus_probe.json").write_text(
    json.dumps([{"mid": p.mid, "uid": p.uid, "name": p.name, "text": p.text[:120],
                 "ts": p.ts, "reposts": p.reposts, "comments": p.comments,
                 "likes": p.likes, "query": p.query} for p in posts],
               ensure_ascii=False, indent=1), encoding="utf-8")
print(f"\n→ data/corpus_probe.json")
