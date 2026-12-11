"""热搜暴涨监控：跨议题抓「极短时间内的传播广度暴涨」。

## 和狗哨议题管道的区别

    狗哨管道：我们选搜索词 → 慢慢抓话题 → 看议题级趋势（天级）
    这个脚本：我们不选词 → 读**热榜** → 看分钟级排名暴涨（分钟级）

水军制造热度是以分钟计的，所以判断依据不是「有没有人在骂谁」，
而是**榜面在极短时间内怎么动**：

    新上榜就直接进前 20        → 外部推力（自然发酵一般是从 30+ 往上爬）
    N 分钟内排名上升 ≥10 位     → 加速上升
    前 10 名里出现「疑似话题」   → 需要人工看一眼

## 输出

把每次快照写进 `monitor.hot_items`（ts / word / rank），然后和上一次比：

    bash mongo.sh hot            # 看最新一次快照与涨幅榜
    python -m scripts.hot_watch  # 拍一张新快照 + 报涨幅

    python -m scripts.hot_watch --probe 3    # 对涨幅前 3 名再搜帖，看文本重复率
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("WF_LANE", "hot")   # 跨进程请求配额的车道

from src import hotlist                                  # noqa: E402
import src.mongo_store as MT                                    # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri   # noqa: E402

# 2026-11-26：热搜容器接口开始**按 IP/账号维度 403**（连 weibo.com 的 hot_band 也 403，
# 而 m.weibo.cn/api/config 正常）。默认从 5 分钟拉到 15 分钟，用环境变量可调。
import os as _os
from src import safe
MIN_GAP = int(_os.environ.get("HOT_MIN_GAP", 300))   # 两次快照最小间隔
# 实际落库的最小间隔：比 5 分钟略短，容忍 cron/daemon 的调度抖动。
# 作用是把「多个人/多个循环同时跑」产生的重复快照挡掉 ——
# 实测出现过 1.6 分钟一张的成对快照，那种间隔的排名差没有意义。
MIN_STORE_GAP = int(_os.environ.get("HOT_MIN_STORE_GAP", 240))
CRAWL_LOCK = ROOT / "data" / ".crawl.lock"
# 优雅退出标记：`touch data/.hot_stop` 后，daemon 会在下一轮开始前自行退出。
# 为什么要这个：`job_kill` 只杀 harness 的外壳，派生的 bash 循环会变成孤儿
# 继续每 5 分钟跑（实测多跑了两小时，产生成对的重复快照）。
STOP_FILE = ROOT / "data" / ".hot_stop"
RUN_LOG = ROOT / "data" / "hot_runs.log"


def _pid_log(tag: str, extra: str = "") -> None:
    """把每次运行记一行（pid + 父 pid）。

    为什么需要：出现过「快照成对、间隔 1.6 分钟」的情况，但 wmic 看不到
    harness 子进程的命令行，查不出是谁多跑了一份。记下 pid/ppid 之后，
    下次重复能直接对上是哪个父进程在循环。
    """
    try:
        import os as _os
        RUN_LOG.parent.mkdir(parents=True, exist_ok=True)
        with RUN_LOG.open("a", encoding="utf-8") as fh:
            fh.write("%s pid=%d ppid=%d %s %s" % (
                time.strftime("%m-%d %H:%M:%S"), _os.getpid(), _os.getppid(),
                tag, extra) + chr(10))
    except Exception as e:
        safe.skip(__file__, e)
        pass


def _monitor_running() -> bool:
    """监控正在抓取吗（跨进程锁）？

    monitor 一轮几十次请求、要 10~25 分钟；这期间插进来的热搜快照会和它
    抢同一个账号的限流配额，把两边都拖成 403。所以有锁就跳过这次。
    """
    try:
        if not CRAWL_LOCK.exists():
            return False
        txt = CRAWL_LOCK.read_text(encoding="utf-8").split()
        started = float(txt[1]) if len(txt) > 1 else 0.0
        # 锁超过 40 分钟视为残留（进程被杀了没清）
        return (time.time() - started) < 2400
    except Exception:                                    # noqa: BLE001
        return False


def _store(items: list[dict]) -> MongoStore:
    db = MongoStore(default_uri(), default_db())
    coll = db.db["hot_items"]
    coll.insert_many([{"ts": it["ts"], "word": it["word"], "rank": it["rank"],
                       "query": it["query"], "uid": it.get("uid", ""),
                       "board": it.get("board") or "realtimehot"} for it in items])
    return db


MAX_GAP = 900          # 和第二张快照间隔超过 15 分钟，就不做涨幅判断


def _prev(db: MongoStore, ts: float) -> tuple[dict[str, int], float]:
    """上一次快照的 {word: rank}，以及两次快照的间隔（秒）。"""
    coll = db.db["hot_items"]
    if not coll.find_one({}):
        return {}, 0.0
    pts = [t for t in sorted(coll.distinct("ts")) if t < ts - 30]
    if not pts:
        return {}, 0.0
    prev_ts = pts[-1]
    # 只跟主榜比：分类榜的排名和主榜不是一套序号，混在一起算「涨了 12 位」毫无意义。
    q_prev = {"ts": prev_ts, "board": {"$in": ["realtimehot", None]}}
    prev = {d["word"]: d["rank"] for d in coll.find(q_prev, {"word": 1, "rank": 1})}
    return prev, float(ts - prev_ts)


COL = "hot_posts"


def cluster_targets(items: list[dict], n: int, hours: int = 24) -> list[str]:
    """挑「正在被铺量的主体」名下的词条去搜帖。

    为什么要这么挑：`--collect N` 原来按涨幅挑词，涨幅榜每小时都在变，
    挑出来的词彼此无关，于是同一个号永远只会出现在一条词下面 ——
    而「账号协同」的证据恰恰是**同一批号出现在同一个主体的多条词条下**。
    改成优先挑「词条前缀在近 24 小时出现 ≥6 次」的词，就能顺着一个主体
    把它的词条一条条收下来，同一批粉丝号才会在不同词条里碰面。
    """
    from src.mongo_store import MongoStore as _MS, default_db as _dd, default_uri as _du

    db = _MS(_du(), _dd())
    cut = time.time() - hours * 3600
    words = {r["word"] for r in db.db["hot_items"].find(
        {"ts": {"$gte": cut}}, {"word": 1}) if r.get("word")}
    freq: dict[str, int] = defaultdict(int)
    head: dict[str, int] = defaultdict(int)
    for w in words:
        seen = set()
        for k in range(2, 5):
            for i in range(len(w) - k + 1):
                frag = w[i:i + k]
                if frag in seen:
                    continue
                seen.add(frag)
                freq[frag] += 1
                if i == 0:
                    head[frag] += 1
    # 主体 = 前缀出现 ≥6 次且多数词条以它开头（与 hot_buzz.py 同一套判据）
    subs = {f: c for f, c in freq.items() if c >= 6 and head[f] / c >= 0.6}

    def score(w: str) -> tuple[int, str]:
        best = max((subs.get(w[:k], 0) for k in range(2, 5)), default=0)
        return (-best, w)

    cand = [it["word"] for it in items if it.get("word")]
    cand.sort(key=score)
    out: list[str] = []
    per: dict[str, int] = defaultdict(int)
    for w in cand:
        if len(out) >= n:
            break
        frag = max((w[:k] for k in range(2, 5) if subs.get(w[:k], 0)),
                   key=lambda f: subs[f], default="")
        if frag and per[frag] >= 2:      # 同一主体一轮最多 2 条，保证覆盖面
            continue
        out.append(w)
        if frag:
            per[frag] += 1
    return out or cand[:n]


def collect(words: list[str], per_word: int = 15) -> int:
    """对热搜词搜帖并把**账号+帖子**存下来（这是图谱的边）。

    为什么必须存：`coordination()` 要的是「同一个号出现在多条帖下」，
    只拍榜单不存帖子的话，热搜这条线对图谱没有任何贡献。
    存到独立集合 `hot_posts`，不写 `posts` —— 免得污染议题统计。
    """
    from src.client import WeiboClient
    from src.mongo_store import (MongoStore, default_db, default_uri, plain_text,
                                 dedup_post_docs)

    sess, uid = hotlist._session()
    c = WeiboClient(sess)
    db = MongoStore(default_uri(), default_db())
    coll = db.db[COL]
    n = 0
    for w in words:
        try:
            rows = c.search(w, page=1)
        except Exception as e:                           # noqa: BLE001
            print("  收帖 %-20s 失败 %s" % (w[:20], type(e).__name__))
            continue
        docs = []
        for r in rows[:per_word]:
            u = r.get("user") or {}
            _pair = MT.text_pair(r.get("text"))       # 只走一处，顺带留住 raw
            t = _pair["text"]
            if len(t) < 8:
                continue
            docs.append({"ts": time.time(), "word": w,
                         "mid": str(r.get("mid") or ""),
                         "uid": str(u.get("id") or ""),
                         "name": u.get("screen_name") or "",
                         "followers": u.get("followers_count"),
                         "likes": int(r.get("attitudes_count") or 0),
                         **({"text_raw": _pair["text_raw"]} if "text_raw" in _pair else {}),
                         "reposts": int(r.get("reposts_count") or 0),
                         "comments": int(r.get("comments_count") or 0),
                         "when": r.get("created_at") or "", "text": t[:300],
                         # 2026-12-11：这两列原来只有 hot_stream 写，本条路径（拍榜时顺带
                         # 收帖）写出来的行既没有 src 也没有 tags —— 下游实体抽取只能从
                         # 正文再正则一遍，「这行是谁抓的」在库里查不出来（R2：空与缺失
                         # 要能区分）。正则与 hot_stream 保持一字不差，别各写一份。
                         "tags": re.findall(r"#([^#\s]{2,24})#", t),
                         "src": "snapshot_collect",
                         "by_uid": uid})
        keep: list[dict] = []
        if docs:
            # 同 mid + 30 分钟桶只写一次：实测 hot_posts 24h 35,389 行里唯一 mid 仅 18,207
            keep = dedup_post_docs(coll, docs)
            if keep:
                coll.insert_many(keep)
            n += len(keep)
        print("  收帖 %-20s +%d%s" % (w[:20], len(keep), "" if keep == docs else
                                      "（跳过重复 %d）" % (len(docs) - len(keep))))
        time.sleep(2.5)
    return n


def _probe(query: str, pages: int = 1) -> dict:
    """对一个热搜词搜帖，量「文本重复」和「账号集中」。"""
    from src.client import WeiboClient
    from src.mongo_store import plain_text

    sess, _ = hotlist._session()
    c = WeiboClient(sess)
    try:
        rows = c.search(query, page=1)
    except Exception as e:                               # noqa: BLE001
        return {"err": type(e).__name__}
    texts, uids, likes = [], [], []
    for r in rows:
        t = plain_text(r.get("text") or "")
        if len(t) < 8:
            continue
        texts.append(t)
        uids.append(str((r.get("user") or {}).get("id") or ""))
        likes.append(int(r.get("attitudes_count") or 0))
    if not texts:
        return {"n": 0}
    # 4-gram 近似重复率
    def grams(t: str) -> set:
        return {t[i:i + 4] for i in range(max(1, len(t) - 3))}

    gs = [grams(t) for t in texts]
    dup_pairs = 0
    for i in range(len(gs)):
        for j in range(i + 1, len(gs)):
            a, b = gs[i], gs[j]
            if a and b and len(a & b) / len(a | b) >= 0.45:
                dup_pairs += 1
    total_pairs = max(1, len(gs) * (len(gs) - 1) // 2)
    return {"n": len(texts), "uids": len(set(uids)),
            "dup_ratio": round(dup_pairs / total_pairs, 3),
            "likes_med": sorted(likes)[len(likes) // 2] if likes else 0}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=60)
    ap.add_argument("--force", action="store_true",
                    help="强制拍快照（忽略和上一张的最小间隔）")
    ap.add_argument("--collect-interval", type=int, default=900,
                    help="两次收帖的最小间隔（秒），避免每 5 分钟都搜一批")
    ap.add_argument("--collect", type=int, default=0,
                    help="对涨幅前 N 个词（没有涨幅时取榜单前 N）搜帖入库，给图谱攒边")
    ap.add_argument("--collect-cluster", type=int, default=1,
                    help="收帖时优先挑「被铺量的主体」名下的词条（1=开，0=按涨幅挑）")
    ap.add_argument("--boards", default="tech,life,sport,city",
                    help="顺带拍哪些分类榜（逗号分隔；传空串=只拍主榜）。"
                         "可用：tech/life/sport/city —— 秒级实测 ent/social/acg 无效")
    ap.add_argument("--board-limit", type=int, default=30, help="每个分类榜取前 N 条")
    ap.add_argument("--probe", type=int, default=0,
                    help="对涨幅前 N 名再搜帖，看文本重复率")
    a = ap.parse_args()

    # 拍快照只要 1 个 GET（0.003 qps），插进 monitor 的节奏里不会引发限流；
    # 为了它整轮让路，反而会在 hot_items 里留下 25 分钟的空洞 —— 暴涨正是
    # 发生在这种空洞里。所以快照照拍，只有 probe（要搜帖，3 次请求）才让路。
    if STOP_FILE.exists():
        print("看到 data/.hot_stop → 退出（不拍快照）")
        _pid_log("stop")
        return 0
    busy = _monitor_running()
    # 距离上一张太近就跳过（除非 --force）。防重复快照，也让「间隔」判据可信。
    try:
        from src.mongo_store import MongoStore as _MS, default_db as _dd, default_uri as _du
        _db0 = _MS(_du(), _dd())
        last0 = _db0.db["hot_items"].find_one({}, {"ts": 1}, sort=[("ts", -1)])
        if last0 and not a.force and time.time() - float(last0["ts"]) < MIN_STORE_GAP:
            print("距上一张快照不足 %d 分钟，跳过（--force 可强制）" % (MIN_STORE_GAP // 60))
            _pid_log("skip-gap")
            return 0
    except Exception as e:
        safe.skip(__file__, e)
        pass
    items = hotlist.fetch(limit=a.limit)
    if not items:
        print("没拿到热搜（接口变更或 cookie 过期）")
        return 1
    # 分类榜：主榜 88 条几乎全是时政/社会事件，科技/体育/同城的热词根本不在这儿。
    # 每张多 4 个请求（0.0044 qps），失败不影响主榜。
    if a.boards:
        try:
            bids = hotlist.fetch_boards(cates=[c for c in a.boards.split(",") if c],
                                        limit=a.board_limit,
                                        ts=items[0]["ts"])   # 与主榜同一张快照
            if bids:
                print("分类榜 %d 条：%s" % (
                    len(bids),
                    " · ".join("%s %d" % (hotlist.BOARDS.get(c, c),
                                          sum(1 for b in bids if b["board"] == c))
                               for c in {b["board"] for b in bids})))
                items = items + bids
        except Exception as e:                           # noqa: BLE001
            print("分类榜失败（不影响主榜）：%s: %s" % (type(e).__name__, e))
    _pid_log("snap", "items=%d" % len(items))
    try:
        from src import heartbeat as HB
        HB.beat("hot_watch", items_out=len(items))
    except Exception as e:
        safe.skip(__file__, e)
        pass
    db = _store(items)
    prev, gap = _prev(db, items[0]["ts"])

    print("热搜快照 %s · %d 条（上一张 %d 条，间隔 %.0f 分钟）"
          % (time.strftime("%H:%M:%S"), len(items), len(prev), gap / 60))
    if not prev:
        print("这是第一张快照，没有可比对象。5 分钟后再跑一次就能看到涨幅。")
        return 0
    if gap > MAX_GAP:
        # 隔夜的第一次快照：整张榜都换过了，此时「新上榜进前 20」会一次报 60 条，
        # 全是噪声。只记录、不判断。
        print("间隔超过 %d 分钟，榜面已整体更替 —— 本次只记录快照，不做涨幅判断。"
              % (MAX_GAP // 60))
        return 0

    movers = []
    # 只对主榜算涨幅：分类榜的排名是各自榜内的序号，拿它跟主榜的上一次排名比，
    # 「新上榜进前 20」会一次报满四个榜（实测 119 条里 40+ 条误报）。
    main_rows = [x for x in items
                 if (x.get("board") or "realtimehot") == "realtimehot"]
    for it in main_rows:
        w, r = it["word"], it["rank"]
        old = prev.get(w)
        if old is None:
            # 新上榜：直接进前 20 才算异常
            if r <= 20:
                movers.append((w, None, r, "新上榜进前 20", it["query"]))
        else:
            jump = old - r
            if jump >= 10:
                movers.append((w, old, r, "↑%d 位" % jump, it["query"]))
            elif jump <= -10:
                movers.append((w, old, r, "↓%d 位" % abs(jump), it["query"]))
    movers.sort(key=lambda x: (x[1] is not None, -(x[2])))
    print()
    if not movers:
        print("没有明显涨幅（榜面稳定）。")
        return 0
    print("%-40s %6s %6s  %s" % ("热搜词", "上次", "现在", "判断"))
    print("-" * 76)
    for w, old, now, why, q in movers[:15]:
        print("%-40s %6s %6d  %s" % (w[:38], old if old else "新", now, why))

    # 收帖：给「同一账号出现在多条帖下」攒边（图谱需要）
    if a.collect and not busy:
        # 节流：上一次收帖不足 interval 秒就跳过 —— daemon 每 5 分钟跑一次，
        # 不能让收帖也每 5 分钟来一批，那样一天 600+ 次搜索，必然限流。
        try:
            from src.mongo_store import MongoStore as _MS, default_db as _dd, default_uri as _du
            _db = _MS(_du(), _dd())
            last = _db.db[COL].find_one({}, {"ts": 1}, sort=[("ts", -1)])
            if last and time.time() - float(last["ts"]) < a.collect_interval:
                a.collect = 0
        except Exception as e:
            safe.skip(__file__, e)
            pass
    if a.collect and not busy:
        if a.collect_cluster:
            targets = cluster_targets(items, a.collect)
        else:
            targets = ([m[0] for m in movers[:a.collect]] if movers
                       else [it["word"] for it in items[:a.collect]])
        if targets:
            print()
            print("收帖 %d 个热搜词 → monitor.%s" % (len(targets), COL))
            collect(targets)

    if a.probe and busy:
        print()
        print("监控正在抓取（.crawl.lock）—— 跳过 probe（搜帖请求多），"
              "快照已拍，下一轮再 probe")
        return 0
    if a.probe:
        print()
        print("对涨幅前 %d 名搜帖，看文本重复率：" % a.probe)
        for w, old, now, why, q in movers[:a.probe]:
            r = _probe(q or w)
            if r.get("err"):
                print("  %-24s 搜索失败 %s" % (w[:24], r["err"]))
                continue
            print("  %-24s 帖%-3d 号%-3d 文本重复率%.0f%% 赞中位%s" % (
                w[:24], r.get("n", 0), r.get("uids", 0),
                100 * (r.get("dup_ratio") or 0), r.get("likes_med", "-")))
            time.sleep(3)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
