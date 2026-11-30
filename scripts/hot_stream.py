"""词条连续采样：给「上榜之后发生了什么」留下时间序列。

## 为什么需要它

`hot_watch` 每 5 分钟记一次榜面（60 个词 + 排名），但**不记内容**。
于是我们看到「某某词条第 3 位」，看不到「榜上那一刻，话题页里发生什么」。
而买榜这件事在榜单层面是黑盒（没有热度值、没有谁付钱），唯一能拿到证据的地方
是**上榜之后的内容工程**：一批没粉的号在几分钟内发同一套标签栈。

一次抓取抓不到不代表不存在 —— 打榜是流式的，几条帖子几秒内冒出来又沉下去。
所以要连续采样：每轮抓当下热榜前 N 个词的实时页，累积 `monitor.hot_posts`，
再按词条算打榜信号。

## 存什么

写 `monitor.hot_signal`（时序，metaField `meta.word`）：
`at / n_posts / n_uids / low_fan / zero_like / tags / tag_share /
 shill_hit / shill_accounts / shill_likes / shill_tags`

## 用法

    python -m scripts.hot_stream --top 12            # 抓一轮
    python -m scripts.hot_stream --top 12 --write    # 顺手落库
    python -m scripts.hot_stream --report            # 看最近几轮的累积

定时（每 5 分钟）交给 `scripts/daemons.sh` 之外的一条 cron，见 README。
"""
from __future__ import annotations

import argparse
import os
import collections
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("WF_LANE", "hot")   # 跨进程请求配额的车道

import yaml                                                      # noqa: E402

from src.antiban import AccountStore                            # noqa: E402
from src.client import WeiboClient                              # noqa: E402
from src.cohort import shill_scan                               # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri, parse_when  # noqa: E402
from src.session import Session                                 # noqa: E402
from src import safe

TAG_RE = re.compile(r"#([^#\s]{2,24})#")
LOW_FAN = 500


def _cfg() -> dict:
    return yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))


def _client(cfg: dict) -> WeiboClient:
    store = AccountStore(ROOT / "data" / "accounts.json")
    cands = [a for a in store.active() if getattr(a, "crawl", False)] + list(store.active())
    for st in cands:
        sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                             "fingerprint": st.fingerprint})
        sess.ensure_m_weibo()            # 少了这一步会拿到 "Sina Visitor System" 的 HTML
        c = WeiboClient(sess)
        try:
            if (c.api_config().get("data") or {}).get("login"):
                return c
        except Exception as e:
            safe.skip(__file__, e)
            continue
    raise SystemExit("没有可用登录态")


def _int(v) -> int:
    try:
        return int(float(str(v).replace(",", "")))
    except (TypeError, ValueError):
        return 0


def _body(m: dict) -> str:
    return re.sub(r"<[^>]+>", "", m.get("text") or "")


def _one_word(c: WeiboClient, word: str, pages: int) -> dict:
    posts, seen = [], set()
    for page in range(1, pages + 1):
        try:
            got = c.search(word, page=page, sort="realtime")
        except Exception as e:                                   # noqa: BLE001
            return {"word": word, "err": f"{type(e).__name__}: {e}", "posts": []}
        if not got:
            break
        for m in got:
            mid = str(m.get("id") or "")
            if not mid or mid in seen:
                continue
            seen.add(mid)
            u = m.get("user") or {}
            txt = _body(m)
            w = parse_when(m.get("created_at") or m.get("when") or "")
            posts.append({
                "mid": mid, "uid": str(u.get("id") or ""),
                "name": u.get("screen_name") or "",
                "followers": _int(u.get("followers_count")),
                "likes": _int(m.get("attitudes_count")),
                "reposts": _int(m.get("reposts_count")),
                "comments": _int(m.get("comments_count")),
                "when": w.timestamp() if w else 0.0,
                "text": txt,
                "tags": TAG_RE.findall(txt),
            })
    return {"word": word, "posts": posts}


def _stats(posts: list[dict]) -> dict:
    if not posts:
        return {}
    n = len(posts)
    tags = collections.Counter(t for p in posts for t in (p.get("tags") or []))
    sh = shill_scan(posts)
    return {
        "n_posts": n,
        "n_uids": len({p["uid"] for p in posts if p["uid"]}),
        "low_fan": round(sum(1 for p in posts if 0 < (p.get("followers") or 0) < LOW_FAN) / n, 3),
        "zero_like": round(sum(1 for p in posts if not p.get("likes")) / n, 3),
        "tags": [t for t, _ in tags.most_common(3)],
        "tag_share": round(tags.most_common(1)[0][1] / n, 3) if tags else 0.0,
        "shill_hit": bool(sh.get("hit")),
        "shill_accounts": sh.get("n_accounts") or 0,
        "shill_likes": sh.get("likes") or 0,
        "shill_tags": sh.get("tags") or [],
        "shill_names": sh.get("names") or [],
    }


def _hot_words(db, top: int) -> list[str]:
    """用最新一张快照的排名当词表（不猜热门）。"""
    last = db.client["monitor"]["hot_items"].find_one(sort=[("ts", -1)])
    if not last:
        return []
    ts = last["ts"]
    # 主榜优先：分类榜的 rank 是各榜内序号，混排会让「第 1 名」变成四个榜的第 1 名。
    rows = list(db.client["monitor"]["hot_items"].find({"ts": ts}))
    rows.sort(key=lambda r: (0 if (r.get("board") or "realtimehot") == "realtimehot" else 1,
                             int(r.get("rank") or 999)))
    rows = rows[:top]
    return [r["word"] for r in rows if r.get("word")]


def main() -> int:
    ap = argparse.ArgumentParser(description="词条连续采样 + 打榜信号")
    ap.add_argument("--top", type=int, default=12, help="每轮抓热榜前 N 个词")
    ap.add_argument("--pages", type=int, default=2)
    ap.add_argument("--words", nargs="*", help="指定词（不读热榜）")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--report", action="store_true")
    args = ap.parse_args()

    db = MongoStore(default_uri(), default_db())
    if args.report:
        coll = db.client["monitor"]["hot_signal"]
        rows = list(coll.find({}, {"_id": 0}).sort("at", -1).limit(20))
        for r in rows:
            w = r.get("meta", {}).get("word")
            print("%s · %-18s 帖%-3s 低粉%-5s 零赞%-5s 标签%s shill=%s(%s)" % (
                time.strftime("%m-%d %H:%M", time.localtime(r["at"])), w,
                r.get("n_posts"), r.get("low_fan"), r.get("zero_like"),
                (r.get("tags") or [""])[0], r.get("shill_hit"), r.get("shill_accounts")))
        return 0

    words = args.words or _hot_words(db, args.top)
    if not words:
        print("热榜里没有词（hot_watch 没在跑？）")
        return 1
    c = _client(_cfg())
    hits = 0
    for w in words:
        r = _one_word(c, w, args.pages)
        if r.get("err"):
            print("  %-16s 失败 %s" % (w, r["err"][:60]))
            continue
        st = _stats(r["posts"])
        print("  %-16s 帖%-3d 低粉%-5s 零赞%-5s shill=%s(%d)" % (
            w, st.get("n_posts", 0), st.get("low_fan"), st.get("zero_like"),
            st.get("shill_hit"), st.get("shill_accounts", 0)))
        if st.get("shill_hit"):
            hits += 1
            print("     ↑ 打榜信号：%d 个号 %d 分钟内同一标签栈 %s · 赞合计 %s" % (
                st["shill_accounts"], 5, "→".join(st.get("shill_tags") or []),
                st.get("shill_likes")))
        if args.write:
            now = time.time()
            doc_posts = {"word": w, "ts": now, "src": "realtime_stream",
                         "posts": r["posts"]}
            try:
                from src.mongo_store import dedup_post_docs as _dedup
                _docs = _dedup(db.client["monitor"]["hot_posts"], [
                    {"ts": now, "word": w, "mid": p["mid"], "uid": p["uid"],
                     "name": p["name"], "followers": p["followers"],
                     "likes": p["likes"], "reposts": p["reposts"],
                     "comments": p["comments"],
                     "when": time.strftime("%a %b %d %H:%M:%S %z %Y", time.localtime(p["when"]))
                     if p["when"] else "", "text": p["text"],
                     "src": "realtime_stream"}
                    for p in r["posts"]])
                if _docs:
                    db.client["monitor"]["hot_posts"].insert_many(_docs)
            except Exception as e:                               # noqa: BLE001
                print("     （写 hot_posts 失败：%s）" % str(e)[:60])
            try:
                db.add_opinion_like("hot_signal", w, now, st) if hasattr(db, "add_opinion_like") else None
                db.client["monitor"]["hot_signal"].insert_one(
                    {"at": now, "meta": {"word": w}, **st})
            except Exception as e:                               # noqa: BLE001
                print("     （写 hot_signal 失败：%s）" % str(e)[:60])
        time.sleep(2.5)          # 0.4 qps 口径
    print("本轮 %d 词 · 打榜命中 %d" % (len(words), hits))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
