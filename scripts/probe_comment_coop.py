"""评论区协同探针：同一批号在短时间窗里刷同一句话吗？

为什么做这个：现在所有判据都只看「发帖」，评论区从没采过。而控评最常见的形态
恰恰在评论区 —— 同一批小号、同一分钟、同一句模板话。它也是唯一一条**不用核验
账号**（不碰 `profile/detail`、不吃 403）就能看到「一批号同时行动」的路子。

    python -m scripts.probe_comment_coop                  # 各议题转发最高的 4 帖
    python -m scripts.probe_comment_coop --topic 彩礼 --posts 5 --pages 2
    python -m scripts.probe_comment_coop --near "女孩称25岁被催婚"

判定（常量写死在下面，不藏）：
- 同句：去空白/标点/表情后完全相同，且 ≥ `MIN_CHARS` 字；
- 同窗：这几条评论的 `created_at` 极差 ≤ `WINDOW_S` 秒；
- 成团：≥ `MIN_UIDS` 个不同账号。
三条同时满足才算一组。只有「同句」没有「同窗」→ 口癖或模板，不是协同。
"""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import re
import time

from src.config import load
from src.mongo_store import MongoStore, default_db, default_uri, parse_when

MIN_CHARS = 8
MIN_UIDS = 2
WINDOW_S = 600
PAUSE = 1.2

# 评论正文里的表情是 HTML：`<img alt="心" title="心" src="...">`。
# 不剥标签，所有「只发表情」的评论归一化后都是同一串 `imgalt心title心src...`，
# 会被当成「同句」——2026-11-25 首次跑就踩到（3 组「同句」全是表情）。
_TAG = re.compile(r"<[^>]{0,200}>")
_PUNCT = re.compile(r"[\s\u3000,，。.!！?？~～、:：;；\"'“”‘’()（）\[\]【】<>《》\-—_/\\|+*#@]+")
_EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF]")


def norm(text: str) -> str:
    return _PUNCT.sub("", _EMOJI.sub("", _TAG.sub("", text or ""))).lower()


def _ts(v) -> float:
    if isinstance(v, (int, float)):
        return float(v)
    w = parse_when(str(v or ""))
    return w.timestamp() if w else 0.0


def _cst(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts, dt.timezone(dt.timedelta(hours=8))).strftime("%m-%d %H:%M:%S") if ts else "?"


def pick(db, topic: str | None, n: int, near: str | None) -> list[dict]:
    q: dict = {"mid": {"$exists": True}}
    if topic:
        q["topic"] = topic
    if near:
        q["text"] = {"$regex": re.escape(near)}
    rows = list(db["posts"].find(q, {"_id": 0, "mid": 1, "topic": 1, "text": 1,
                                     "reposts": 1, "likes": 1}))
    rows.sort(key=lambda r: (-(int(r.get("reposts") or 0)), -(int(r.get("likes") or 0))))
    return rows[:n]


def probe(client, posts: list[dict], pages: int) -> list[dict]:
    found = []
    for p in posts:
        items, max_id = [], None
        for _ in range(pages):
            try:
                # comments_web 返回的是 dict：{"ok":1, "data":[...], "max_id":...}
                # （早期写法按 tuple 解包 → `too many values to unpack`，2026-11-25 踩到）
                r = client.comments_web(p["mid"], max_id=max_id)
            except Exception as e:  # noqa: BLE001
                print("  评论抓取失败 %s: %s" % (p["mid"], e))
                break
            batch = (r or {}).get("data") or []
            max_id = (r or {}).get("max_id")
            items.extend(batch)
            if not max_id or not batch:
                break
            time.sleep(PAUSE)
        groups: dict[str, list[dict]] = collections.defaultdict(list)
        for c in items:
            t = norm(c.get("text", ""))
            if len(t) >= MIN_CHARS:
                groups[t].append(c)
        n_here = 0
        for key, cs in groups.items():
            uids = {str((c.get("user") or {}).get("id") or c.get("uid") or "") for c in cs}
            uids.discard("")
            if len(uids) < MIN_UIDS:
                continue
            ts = sorted(x for x in (_ts(c.get("created_at")) for c in cs) if x)
            span = (ts[-1] - ts[0]) if len(ts) >= 2 else 0
            found.append({"mid": p["mid"], "topic": p.get("topic"), "text": key[:60],
                          "n": len(cs), "n_uids": len(uids), "span_s": span,
                          "same_window": span <= WINDOW_S,
                          "names": [((c.get("user") or {}).get("screen_name") or c.get("name")) for c in cs][:4],
                          "first": _cst(ts[0]) if ts else "?"})
            n_here += 1
        print("  %-16s 帖 %s · 评论 %3d · 同句组 %2d" % (
            (p.get("topic") or "")[:16], p["mid"], len(items), n_here))
    found.sort(key=lambda g: (g["same_window"], g["n_uids"]), reverse=True)
    return found


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--topic")
    ap.add_argument("--near")
    ap.add_argument("--posts", type=int, default=4)
    ap.add_argument("--pages", type=int, default=2)
    a = ap.parse_args()
    cfg = load()
    store = MongoStore(default_uri(), default_db())
    db = store.db
    from src.client import WeiboClient
    from src.session import Session

    from src.antiban import AccountStore
    accs = [x for x in AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()
            if getattr(x, "crawl", True)]
    if not accs:
        print("没有可用采集号")
        return 2
    a0 = accs[0]
    sess = Session(cfg, {"uid": a0.uid, "cookies": a0.cookies,
                         "fingerprint": a0.fingerprint})
    sess.ensure_m_weibo()
    client = WeiboClient(sess)

    posts = pick(db, a.topic, a.posts, a.near)
    print("探针：%d 帖 × ≤%d 页评论（同句 ≥%d 字 / 同窗 ≤%d 秒 / ≥%d 号）" % (
        len(posts), a.pages, MIN_CHARS, WINDOW_S, MIN_UIDS))
    gs = probe(client, posts, a.pages)
    hit = [g for g in gs if g["same_window"]]
    print("\n同句组 %d 个 · 其中「同窗」%d 个" % (len(gs), len(hit)))
    for g in gs[:8]:
        print("%s %-16s %d 条/%d 号 跨 %4ds  %s  「%s」" % (
            "⚠同窗" if g["same_window"] else "  同句", (g["topic"] or "")[:16],
            g["n"], g["n_uids"], int(g["span_s"]), g["first"], g["text"][:36]))
    if not hit:
        print("\n读法：只有同句没有同窗 —— 口癖或模板，不是协同。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
