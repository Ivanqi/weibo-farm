"""给议题原帖深挖转发链——协同判据缺的原料。

## 为什么不是「把热榜帖并进议题」

我先按「热榜帖 → 议题」做的这一版，实测**一条都匹配不上**：
近 24 小时 168 个不同词条，对照 16 议题的 43 个关键词，命中 **0 个**。
热榜是「陈吉宁被查」「上京东买鞠婧祎同款荣耀700」这类事件词，议题是「彩礼 / 月经 / 留学生」
这类长期话题——两者几乎不相交。所以热榜帖并进议题窗口这条路不成立（数据说话）。

## 那就挖深的

`det_spam` 的协同判据（共转簇 / 跨帖号 / 批次号段）要求「同一条帖下面有一批号」。现在的语料
是「每议题每轮 2 页搜索结果 + 每条种子 2 页转发链」，原帖池中位只有 23 条、p90 90 条。
真正缺的是**同一批号在同一个议题下出现的密度**——那就把已经抓到的高转发原帖再往下挖两页。

## 做法

1. 从 `posts` 里挑该议题近 N 小时「转发数最高且还没深挖过」的原帖（默认每议题 3 条）；
2. 抓它的 `repostTimeline` 第 2~`--pages` 页（第 1 页 monitor 已经抓过）；
3. 转发者自评 ≥2 字的入库（`src="deep_repost"`、`seed=<原帖 mid>`），纯转发不占窗口。

预算：每轮 ≤`--n` 条帖 × (`--pages`-1) 页，默认 8 条 × 2 页 = 16 请求，独占 `hot` 车道零头。

```bash
"$PY" -m scripts.hot_threads --n 8 --pages 3 --hours 12        # 跑一轮
"$PY" -m scripts.hot_threads --n 3 --dry                        # 只看会挖哪些
```
"""
from __future__ import annotations

import argparse
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from src.endpoints import E

os.environ.setdefault("WF_LANE", "hot")

from src.config import load                   # noqa: E402
from src.mongo_store import MongoStore, as_db, default_db, default_uri  # noqa: E402

REPOST_API = (E.base.m + '/api/statuses/repostTimeline')
MIN_REPOSTS = int(os.environ.get("THREADS_MIN_REPOSTS", "15"))


def _fans(u: dict):
    if not isinstance(u, dict):
        return None
    for k in ("followers_count", "followers_count_str"):
        if u.get(k) not in (None, ""):
            try:
                from src.vetting import _int
                return _int(u.get(k))
            except Exception:                      # noqa: BLE001
                return None
    return None


def _ts(v) -> float:
    if isinstance(v, (int, float)):
        return float(v)
    try:
        from src.mongo_store import parse_when
        t = parse_when(str(v or ""))
        return t.timestamp() if t else 0.0
    except Exception:                              # noqa: BLE001
        return 0.0


def reposts_raw(get_json, mid: str, pages: int, start: int = 2) -> list[dict]:
    """抓转发链第 start..pages 页，保留正文与 mid。"""
    out = []
    for page in range(max(1, start), max(1, pages) + 1):
        try:
            r = get_json("%s?id=%s&page=%d" % (REPOST_API, mid, page)) or {}
        except Exception:                          # noqa: BLE001
            break
        data = r.get("data") or []
        # repostTimeline 是两层包装：{"ok":1,"data":{"data":[...],"total_number":N}}
        if isinstance(data, dict):
            data = data.get("data") or []
        if not data:
            break
        for d in data:
            u = d.get("user") or {}
            out.append({
                "mid": str(d.get("mid") or d.get("id") or ""),
                "uid": str(u.get("id") or ""),
                "name": u.get("screen_name") or "",
                "fans": _fans(u),
                "text": d.get("text") or "",
                "t": _ts(d.get("created_at")),
            })
    return out


def rows_of(items: list[dict], topic: str, seed: str) -> list[dict]:
    out, now = [], time.time()
    for it in items:
        uid = str(it.get("uid") or "")
        text = (it.get("text") or "").strip()
        if not uid or len(text) < 2:      # 纯转发（没写字）对协同判据没用，还占窗口
            continue
        out.append({
            "mid": it.get("mid") or "%s.%s" % (seed, uid),
            "uid": uid,
            "name": it.get("name") or "",
            "text": text,
            "topic": topic,
            "seed": seed,
            "src": "deep_repost",
            "fetched_at": now,
            "when": time.strftime("%a %b %d %H:%M:%S +0800 %Y",
                                  time.localtime(float(it.get("t") or now))),
            "followers": it.get("fans"),
        })
    return out


def pick(db, n: int, hours: float, per_topic: int = 3) -> list[dict]:
    """挑「转发多、还没深挖过」的原帖。"""
    d = as_db(db)
    since = time.time() - hours * 3600
    done = {str(r.get("seed")) for r in
            d["posts"].find({"src": "deep_repost"}, {"_id": 0, "seed": 1}).limit(50000)}
    rows, by_topic = [], {}
    # 原帖 = 没有 seed 或 seed 是自己（`add_posts` 里 seed 默认写空串，
    # 不能只判 `$exists: False` —— 那样一条都查不到）。
    # 转发数优先，没有转发数就按赞排（搜索卡片不一定带 reposts_count）。
    cur = d["posts"].find(
        {"fetched_at": {"$gte": since},
         "$or": [{"seed": {"$in": ["", None]}}, {"seed": {"$exists": False}}]},
        {"_id": 0, "mid": 1, "topic": 1, "reposts": 1, "likes": 1, "uid": 1}
    ).sort([("reposts", -1), ("likes", -1)]).limit(3000)
    for r in cur:
        mid = str(r.get("mid") or "")
        if not mid or mid in done:
            continue
        t = r.get("topic") or ""
        if by_topic.get(t, 0) >= per_topic:
            continue
        by_topic[t] = by_topic.get(t, 0) + 1
        rows.append(r)
        if len(rows) >= n:
            break
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="议题原帖深挖转发链")
    ap.add_argument("--n", type=int, default=8)
    ap.add_argument("--pages", type=int, default=3, help="挖到第几页（第 1 页 monitor 已抓）")
    ap.add_argument("--hours", type=float, default=12.0)
    ap.add_argument("--per-topic", type=int, default=3)
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args(argv)

    import scripts.hot_probe as HP
    store = MongoStore(default_uri(), default_db())
    db = store.db
    plan = pick(db, a.n, a.hours, a.per_topic)
    print("待深挖原帖 %d 条（转发 ≥%d）" % (len(plan), MIN_REPOSTS))
    if a.dry or not plan:
        for r in plan:
            print("  %-10s %s 转发 %s" % (r.get("topic"), r.get("mid"), r.get("reposts")))
        return 0

    cli = HP._client(load())
    n_row = n_ok = 0
    for r in plan:
        mid, topic = str(r["mid"]), r.get("topic") or ""
        try:
            items = reposts_raw(cli.s.get_json, mid, a.pages, start=2)
        except Exception as e:                    # noqa: BLE001
            print("  %s 失败 %s: %s" % (mid, type(e).__name__, e))
            continue
        rows = rows_of(items, topic, mid)
        if rows:
            n_row += store.add_posts(rows, topic=topic) or 0
        n_ok += 1
        print("  %-10s %s 挖到 %d 条 · 入库 %d" % (topic, mid, len(items), len(rows)))
    print("完成 · 帖 %d · 入库行 %d" % (n_ok, n_row))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
