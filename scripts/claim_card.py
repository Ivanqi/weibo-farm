#!/usr/bin/env python
"""说法卡（claim card）：从一个说法出发，回答「谁在推、用哪些号、推什么」。

## 和其它三种卡的差别（这张要能替代前两张的证据部分）

| 卡 | 主键 | 边从哪来 | 能回答 |
|---|---|---|---|
| subject | 议题（采集标签） | 无 | 议题级别判据 |
| buzz | 热搜词 | 现抓 1~2 页转发 | 这一屏的人长什么样 |
| matrix | 同文簇 | 无 | 这段字被哪些号发过 |
| **claim** | **说法（4-gram 合并）** | **落库的转发边** | **谁先发、谁放大、分几层、谁被触达** |

转发边落 `monitor.diffusion_edges`（`seed_mid / uid / at / text`），幂等 upsert。
链抓不全会写在卡上（「没抓到底，首发时刻可能不是真首发」）——不完整必须可见。

## 用法

```bash
bash mongo.sh claim --word 男子杀妻抛尸后伪装好女婿10年 --seeds 3 --pages 12
bash mongo.sh claim --days 1 --seeds 2 --min-uids 8 --write
```
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _client():
    from src.config import load
    from scripts import hot_probe as HP
    cli = HP._client(load())
    gj = getattr(getattr(cli, "s", None), "get_json", None) or cli.get_json
    return cli, gj


def load_posts(db, days: float, word: str | None) -> list[dict]:
    q: dict = {"ts": {"$gte": time.time() - days * 86400}}
    if word:
        q["word"] = word
    from src.mongo_store import parse_when
    cur = db["hot_posts"].find(q, {"uid": 1, "name": 1, "word": 1, "ts": 1, "text": 1,
                                   "mid": 1, "likes": 1, "comments": 1, "reposts": 1,
                                   "followers": 1, "when": 1, "_id": 0})
    out, seen = [], set()
    for r in cur:
        k = (str(r.get("uid")), str(r.get("text"))[:60])
        if k in seen:
            continue
        seen.add(k)
        # `ts` 是**抓到的时间**，`when` 才是发布时间。扩散分层必须按发布时间算，
        # 否则「原帖发布 19:45 / 转发 20:39」会被算成负延迟而整层消失（2026-11-26 踩到）。
        try:
            dt = parse_when(str(r.get("when") or ""))
            r["t_pub"] = dt.timestamp() if dt else (r.get("ts") or 0.0)
        except Exception:                                   # noqa: BLE001
            r["t_pub"] = r.get("ts") or 0.0
        out.append(r)
    return out


def build_card(db, claim: dict, args, gj) -> dict:
    """抓链 + 存边 + 汇总。返回喂给 render 的 dict。"""
    from src import diffusion as DF
    from src.evidence import demog as DG
    from src.evidence import demand as DM
    from src.evidence import reach as RE
    posts = claim["posts"]
    # 说法首次出现 = 发布时间最早的**原帖**，不是最早被抓到的
    origin = min([p.get("t_pub") or p.get("ts") or 0 for p in posts]) or 0.0

    # ── 取种子帖：转发最多的 K 条（转发数缺失时按点赞）
    # 种子从**同一批词条**里挑，而不是只从同文簇里挑：
    # 一个说法在热搜上往往是「媒体发同文 → 明星/大V 转发带流量」，大节点和同文帖
    # 不是同一批账号（2026-11-26 实测：同文簇里 42 条帖最大转发只有 1，而该词条下
    # 肖战那条 1829 转）。只从簇里挑种子，等于专挑没转发的那几条去算扩散。
    if args.seed_scope == "word":
        words = set(claim.get("words") or [])
        pool = [p for p in (args._all_posts or []) if p.get("word") in words] if words else posts
        posts = pool or posts
    def _n(p):
        return ((p.get("reposts") or 0) * 10 + (p.get("comments") or 0) * 3
                + (p.get("likes") or 0))
    seeds = sorted(posts, key=_n, reverse=True)[:max(1, args.seeds)]

    seed_pub = {str(p.get("mid")): (p.get("t_pub") or p.get("ts") or 0.0) for p in seeds}
    _totals: list[dict] = []
    edges: list[dict] = []
    pages = 0
    complete = True
    for p in seeds:
        mid = str(p.get("mid") or "")
        if not mid:
            continue
        ch = DF.fetch_chain(gj, mid, max_pages=args.pages)
        DF.save(db, mid, ch, claim=claim["cid"])
        pages += ch["pages"]
        complete = complete and ch["complete"]
        _totals.append(ch)
        for e in ch["edges"]:
            e["seed_mid"] = mid
            e["delay_s"] = (e.get("at") or 0) - seed_pub.get(mid, 0)
        edges += ch["edges"]
        print("  链 %s：%d 条边 / %d 页%s"
              % (mid, len(ch["edges"]), ch["pages"], "" if ch["complete"] else "（未到底）"))

    # 同一条边可能被多个种子帖覆盖（同一个人转了多条），按 (uid, at) 去重
    seen, uniq = set(), []
    for e in edges:
        k = (e["uid"], e["at"])
        if k in seen:
            continue
        seen.add(k)
        uniq.append(e)
    uniq.sort(key=lambda e: e.get("at") or 0)
    # 每条边相对**它自己那条原帖**的发布时刻算延迟：多个种子帖的发布时间不同，
    # 用集群最早时间当基准会把「半夜顶帖」算成「16 小时后才转」（2026-11-26 踩到）
    st = DF.stats(uniq, origin, delay_key="delay_s")

    # ── 第二条证据线：`post_stats` 的增量曲线（不依赖转发边，链抓不全也能算）
    # 它答的不是「谁」，而是「几点几分从没人理变成被推」。
    try:
        orig_stats = DF.origin_from_stats(db, str(seeds[0].get("mid"))) if seeds else {}
    except Exception:                                        # noqa: BLE001
        orig_stats = {}
    out = {"claim": claim, "diff": st, "pages": pages, "complete": complete,
           "orig_stats": orig_stats,
           "total": max([len(uniq)] + [x.get("total") or 0 for x in _totals]),
           "blocked_at": min([x.get("blocked_at") or 0 for x in _totals] or [0]),
           "origin": origin, "at": time.time()}

    # ── 转发者画像（主页 detail：性别/年龄/属地），只取前 N 个，省配额
    if args.demog and uniq:
        uids = [e["uid"] for e in uniq[:args.demog]]
        cache: dict = {}
        try:
            det = DG.harvest_details(gj, uids, cap=args.demog, cache=cache, throttle=1.2)
            # profiles 决定性别与粉丝档，details 决定年龄与属地；只给 details
            # 会让 summarize 返回 n=0、整段画像消失（2026-11-26 踩到）
            prof = [{"ok": True, "uid": e["uid"], "fans": e.get("fans"),
                     "gender": (e.get("gender") or "")[:1]} for e in uniq[:len(det)]]
            sm = DG.summarize(prof, det)
            sm["lines"] = DG.lines(sm, "转发者")
            out["demog"] = sm
        except Exception as e:                              # noqa: BLE001
            print("  画像失败 %s: %s" % (type(e).__name__, e))

    # ── 评论区（互动者画像）
    if args.comments and seeds:
        try:
            # `demand()` 没传 is_commerce 会**直接返回 {}**（模块设计如此：词汇表由调用方注入）。
            # 第一版漏传，卡上「评论样本 0」不是接口没数据，是我们没问（2026-11-26 修）。
            from src.evidence import actors as AC
            _isc = lambda p: any(w in (p.get("text") or "") for w in AC.COMMERCE)
            dem = DM.demand(_client()[0], seeds[:args.comments], pages=1,
                            top=args.comments, is_commerce=_isc)
            out["demand"] = dem
            if args.demog:
                cm = [c["uid"] for c in (dem.get("commenters") or [])][:max(4, args.demog // 3)]
                det = DG.harvest_details(gj, cm, cap=len(cm), cache={}, throttle=1.2)
                sp = [{"ok": True, "uid": c.get("uid"), "fans": c.get("fans"),
                       "gender": (c.get("gender") or "")[:1]}
                      for c in (dem.get("commenters") or [])][:len(det)]
                sc = DG.summarize(sp, det)
                out.setdefault("demog", {})["comment_lines"] = DG.lines(sc, "评论者")
        except Exception as e:                              # noqa: BLE001
            print("  评论失败 %s: %s" % (type(e).__name__, e))

    # ── 三层触达
    try:
        out["reach"] = RE.reach(
            [{"uid": str(p.get("uid") or ""), "fans": p.get("followers"),
              "t": p.get("t_pub") or p.get("ts")}
             for p in posts],
            [{"uid": e["uid"], "fans": e.get("fans"), "t": e.get("at")} for e in uniq],
            [{"uid": str(c.get("uid")), "fans": c.get("fans"), "t": c.get("t")}
             for c in ((out.get("demand") or {}).get("commenters") or [])])
    except Exception as e:                                  # noqa: BLE001
        print("  触达层失败 %s: %s" % (type(e).__name__, e))
    return out


RE_TITLE_JUNK = re.compile(
    r"^(?:北京时间?\s*)?[0-9０-９]{2,4}\s*[-年./月]\s*[0-9０-９]{1,2}"
    r"(?:\s*[-月./日]\s*[0-9０-９]{1,2})?(?:\s*日)?\s*(?:[0-9０-９]{1,2}\s*[时:：]\s*[0-9０-９]{1,2}\s*分?)?[，,。\s]*")


def _title(rep: str) -> str:
    """卡名要能一眼看出「在推什么」。

    通稿类说法的 rep 开头常是「北京时间2026年11月25日8时18分…」，直接取前 20 字
    会得到一串时间戳（2026-11-26 修）。先剥掉开头的时间戳，再取前 20 字。
    """
    t = RE_TITLE_JUNK.sub("", (rep or "").strip())
    return (t or rep or "")[:20]


def main() -> int:
    ap = argparse.ArgumentParser(description="说法卡：谁在推、用哪些号、推什么")
    ap.add_argument("--days", type=float, default=1.0)
    ap.add_argument("--word", help="只看某个热搜词")
    ap.add_argument("--claim", help="直接给说法 cid（从已有卡/边表里取）")
    ap.add_argument("--seeds", type=int, default=2, help="抓几条原帖的转发链")
    ap.add_argument("--pages", type=int, default=10, help="每条链最多抓几页（20 条/页）")
    ap.add_argument("--min-uids", type=int, default=6, help="说法至少几个账号才算数")
    ap.add_argument("--demog", type=int, default=0, help="核几个转发者的主页（0=不核）")
    ap.add_argument("--comments", type=int, default=0, help="抓几条帖的评论（0=不抓）")
    ap.add_argument("--non-media", type=float, default=1.0, help="只挑媒体名占比低于此值的说法")
    ap.add_argument("--seed-scope", choices=("word", "claim"), default="word",
                    help="转发链从哪批帖里挑种子：word=同词条全部帖（默认，能抓到大节点）")
    ap.add_argument("--write", action="store_true", help="出卡落盘")
    a = ap.parse_args()

    from src.mongo_store import MongoStore, default_uri
    db = MongoStore(default_uri(), "monitor").client["monitor"]
    posts = load_posts(db, a.days, a.word)
    a._all_posts = posts
    print("hot_posts 近 %g 天 · %d 行（已去重）" % (a.days, len(posts)))

    from src import claims as CL
    cl = CL.cluster(posts, key_time="t_pub")
    print("说法簇 %d 个（≥%d 字）" % (len(cl), CL.MIN_CHARS))
    cand = [c for c in cl if c["n_uids"] >= a.min_uids]
    if a.claim:
        cand = [c for c in cand if c["cid"] == a.claim]
    if not cand:
        print("没有满足条件的说法（试试 --min-uids 3）")
        return 0

    from src.evidence.sources import matrix as MX      # 复用媒体名判定
    picked = []
    for c in cand:
        names = [str(p.get("name") or "") for p in c["posts"]]
        share = sum(1 for n in names if any(k in n for k in ("新闻", "日报", "融媒",
                                                             "发布", "Video", "视频"))) / max(1, len(names))
        if share < a.non_media:
            c["media_share"] = round(share, 3)
            picked.append(c)
        if len(picked) >= 3:
            break
    if not picked:
        picked = cand[:3]

    print("\n候选说法：")
    for c in picked:
        print("  %s  帖%3d · 号%3d · 变体%2d · 媒体名%.0f%%  %s"
              % (c["cid"], c["n_posts"], c["n_uids"], c["variants"],
                 (c.get("media_share") or 0) * 100, c["rep"][:40]))

    top = picked[0]
    print("\n== 出卡：%s ==" % top["cid"])
    cli, gj = _client()
    data = build_card(db, top, a, gj)

    from src.evidence import Card
    from src.evidence.sources import claim as CC
    vd, level = CC.verdict(data)
    # 判据分档要跟「结构」走：低粉为主但无重复转发 → lowfan（事件型素人扩散），
    # 只有出现重复转发/机构矩阵才升到 matrix。用 matrix 描述神舟这种国家级事件的
    # 素人转发，读者第一反应就是「这不是水军」——那是我们自己把标签贴错了。
    rep = (data["diff"] or {}).get("repeat_share") or 0
    small = (data["diff"] or {}).get("small_share") or 0
    rep = (data["diff"] or {}).get("repeat_share") or 0
    if level == "中":
        key = "burst"
    elif level == "强" and small >= 0.6:
        key = "lowfan"
    else:
        key = "none"
    card = Card("claim", _title(top["rep"]), verdict=key,
                scale="%d 帖 / %d 号 / 转发边 %d" % (top["n_posts"], top["n_uids"],
                                                  (data["diff"] or {}).get("n") or 0),
                body=CC.render(data),
                metrics={"claim": top["cid"], "edges": (data["diff"] or {}).get("n") or 0})
    card.evidence_key = "claim:%s" % top["cid"]
    mids = [str(p.get("mid")) for p in top["posts"][:6] if p.get("mid")]
    if a.write:
        p = card.write(db=db, mids=mids)
        print("  → %s" % p)
    else:
        print(CC.render(data)[:2500])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
