"""说法/词条「续传」预测的可行性快检（只读，零请求）。

问题：给定某一时刻已经出现的帖量，能不能预测「接下来 12 小时还会不会涨」。
这个检查只回答一件事 —— **有没有可用的信号**，不训练模型。

口径（与既有教训一致，见 docs/rules.md R27）：
- 时间轴一律用 `when_ts`（发布时间），不用 `ts`（抓取时间）；
- 只看「已有 ≥8 帖」的词条，否则噪声主导；
- 预测窗 12 小时，标签 = 未来 12 小时新增 ≥ 过去 3 小时新增（即「还在涨」）。
"""
import sys
import collections
import datetime as dt

sys.path.insert(0, ".")
from src.mongo_store import MongoStore, default_db, default_uri  # noqa: E402
from src import times as T  # noqa: E402

WINDOW_H = 12.0
LOOKBACK_H = 3.0
MIN_POSTS = 8

st = MongoStore(default_uri(), default_db())
hp = st.client["monitor"]["hot_posts"]

cut = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=10)).timestamp()
rows = list(hp.find({"ts": {"$gte": cut}}, {"word": 1, "when": 1, "when_ts": 1, "ts": 1}))
print("样本行", len(rows))

by_word = collections.defaultdict(list)
for r in rows:
    t = T.pub_ts(r) or r.get("ts")
    if not t or not r.get("word"):
        continue
    by_word[r["word"]].append(float(t))

samples = []
for w, ts in by_word.items():
    ts.sort()
    if len(ts) < MIN_POSTS:
        continue
    # 以每条帖的时刻做一个「决策点」，避免只在一个时间点抽样
    for i in range(0, len(ts), max(1, len(ts) // 5)):
        now = ts[i]
        past = [t for t in ts if t <= now and t > now - LOOKBACK_H * 3600]
        fut = [t for t in ts if now < t <= now + WINDOW_H * 3600]
        if len(past) < 3:
            continue
        samples.append({"word": w, "now": now, "past": len(past), "fut": len(fut),
                        "alive": len(fut) >= len(past)})

print("可用决策点", len(samples))
if not samples:
    raise SystemExit(0)

pos = sum(1 for s in samples if s["alive"])
print("基线（只说『会继续涨』）: %.1f%%" % (100.0 * pos / len(samples)))

# 规则一：过去 3 小时帖量越多越可能续传？
for thr in (5, 10, 20, 40):
    sel = [s for s in samples if s["past"] >= thr]
    if len(sel) < 30:
        continue
    hit = sum(1 for s in sel if s["alive"])
    print("  规则『过去3h ≥%d 帖』: n=%d 命中 %.1f%%" % (thr, len(sel), 100.0 * hit / len(sel)))

# 规则二：加速度（最近 1 小时 vs 前 2 小时）
print("\n加速度规则（最近1h帖量 / 前2h平均每小时）:")
for lo in (0.5, 1.0, 2.0):
    sel = []
    for s in samples:
        ts = [t for t in by_word[s["word"]] if t <= s["now"]]
        h1 = sum(1 for t in ts if t > s["now"] - 3600)
        h2 = sum(1 for t in ts if s["now"] - 3 * 3600 < t <= s["now"] - 3600) / 2.0
        if h2 and h1 / h2 >= lo:
            sel.append(s)
    if len(sel) < 30:
        continue
    hit = sum(1 for x in sel if x["alive"])
    print("  规则『加速 ≥%.1fx』: n=%d 命中 %.1f%%" % (lo, len(sel), 100.0 * hit / len(sel)))
