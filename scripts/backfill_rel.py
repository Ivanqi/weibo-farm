"""给已有帖补 `topic_rel`（这条帖到底属不属于这个议题）。

为什么需要回填：新入库的帖在 `add_posts()` 里已经打上 `topic_rel`，
但历史数据没有这个字段。`posts_of()` 用 `{"topic_rel": {"$ne": False}}` 过滤，
所以「没判过」的帖仍然算进分母 —— 不跑一次回填，C 这一步等于没生效。

实测（2026-11-28，topic=留学生 1,728 条）：正文含关键词的只有 707 条（41%）。
剩下 59% 是转发链把父帖正文一起带进来的，属于「用哪个词抓到的 ≠ 讲什么」。

用法：
    python -m scripts.backfill_rel --days 30            # 只看不写
    python -m scripts.backfill_rel --days 30 --write
    python -m scripts.backfill_rel --topic 留学生 --write
"""

from __future__ import annotations

import argparse
import time

from src import relevance as REL
from src.mongo_store import MongoStore, default_db, default_uri


def _seed_texts(db, rows) -> dict[str, str]:
    """转发行的相关性由**父帖**决定，不能拿它自己那两句「这很恐怖」去判。

    实测（女权主义，400 条里 273 条被判跑题）：其中 256 条是 `src=repost`，
    正文是转发者自己写的短评（「🍎」「21187【】我心情：」）—— 按正文判必然跑题，
    但它们转的原帖可能正相关。所以这里把 seed 的原帖正文捞出来当判据。
    """
    seeds = [r.get("seed") for r in rows if r.get("src") in ("repost", "deep_repost")
             and r.get("seed")]
    seeds = list(dict.fromkeys(seeds))
    out: dict[str, str] = {}
    for i in range(0, len(seeds), 500):
        chunk = seeds[i:i + 500]
        for coll in ("posts", "hot_posts"):
            for d in db.client["monitor"][coll].find({"mid": {"$in": chunk}},
                                                     {"mid": 1, "text": 1, "_id": 0}):
                out.setdefault(str(d["mid"]), d.get("text") or "")
    return out


def is_event(topic: str) -> bool:
    """事件线议题（`事件·爆炸`）的关键词是内部代号，正文里永远不会出现。
    拿它去判相关性，会让整条线 100% 判成跑题（实测 11 个事件议题全是 0.0%）。"""
    return str(topic).startswith("事件")


def topics(db) -> list[str]:
    out = []
    for t in db.posts.distinct("topic"):
        if t and not str(t).startswith("__"):
            out.append(str(t))
    return sorted(out)


def main() -> int:
    ap = argparse.ArgumentParser(description="回填 posts.topic_rel（议题相关性）")
    ap.add_argument("--days", type=float, default=30.0)
    ap.add_argument("--topic", default="")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--show", type=int, default=3, help="每议题打印几条被判跑题的样本")
    a = ap.parse_args()

    # 关键词表在 monitor 里（一处实现，别在这儿抄一份）
    from scripts.monitor import keywords_of

    db = MongoStore(default_uri(), default_db())
    since = time.time() - a.days * 86400
    tps = [a.topic] if a.topic else topics(db)

    print(f"{'议题':<10}{'总':>7}{'相关':>7}{'跑题':>7}{'相关率':>8}  {'关键词'}")
    tot_all = rel_all = 0
    for t in tps:
        kws = keywords_of(t)
        rows = list(db.posts.find({"topic": t, "fetched_at": {"$gte": since}},
                                  {"mid": 1, "text": 1, "tags": 1, "src": 1,
                                   "seed": 1, "_id": 0}))
        if not rows:
            continue
        if is_event(t):
            print(f"{t:<10}{len(rows):>7}{len(rows):>7}{0:>7}{100.0:>7.1f}%  事件线，不按关键词判")
            if a.write:
                db.posts.update_many({"topic": t, "fetched_at": {"$gte": since}},
                                     {"$set": {"topic_rel": True,
                                               "rel_why": "事件线：由事件规则入的库，不按关键词判"}})
            tot_all += len(rows)
            rel_all += len(rows)
            continue
        _seeds = _seed_texts(db, rows)
        ok_mids, bad_mids = [], []
        for r in rows:
            ok, _why = REL.score(r.get("text") or "", kws, r.get("tags"),
                                 _seeds.get(str(r.get("seed") or ""), ""))
            (ok_mids if ok else bad_mids).append(r.get("mid"))
        n, hit = len(rows), len(ok_mids)
        tot_all += n
        rel_all += hit
        share = hit / n * 100 if n else 0.0
        flag = "" if share >= 80 else ("  ← 分母脏" if share < 60 else "")
        print(f"{t:<10}{n:>7}{hit:>7}{len(bad_mids):>7}{share:>7.1f}%  {'、'.join(kws[:3])}{flag}")

        if a.show and bad_mids:
            for r in rows:
                if r.get("mid") in set(bad_mids[:80]):
                    txt = (r.get("text") or "").replace("\n", " ")[:42]
                    print(f"      · 跑题样本 {r.get('mid')}  {txt}")
                    a.show -= 1
                    if a.show <= 0:
                        break

        if a.write:
            if ok_mids:
                db.posts.update_many({"mid": {"$in": ok_mids}},
                                     {"$set": {"topic_rel": True,
                                               "rel_why": "正文或话题标签命中关键词"}})
            if bad_mids:
                db.posts.update_many({"mid": {"$in": bad_mids}},
                                     {"$set": {"topic_rel": False,
                                               "rel_why": "正文/标签/父帖都没有这些词：" +
                                                          "、".join(kws[:4])}})
            print(f"      已写入 {len(ok_mids)} 相关 / {len(bad_mids)} 跑题")

    if tot_all:
        print(f"\n合计 {tot_all} 条 · 相关 {rel_all}（{rel_all / tot_all * 100:.1f}%）"
              f" · 跑题 {tot_all - rel_all}")
    print("（未加 --write，什么都没改）" if not a.write else "完成")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
