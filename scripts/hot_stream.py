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

from src.account_kind import kind_of as _kind_of               # noqa: E402
from src.antiban import AccountStore                            # noqa: E402
from src.client import WeiboClient                              # noqa: E402
from src.cohort import shill_scan                               # noqa: E402
from src.mongo_store import (MongoStore, default_db, default_uri, parse_when,  # noqa: E402
                             text_pair)
from src.session import Session                                 # noqa: E402
from src import sentinel as SENT                                # noqa: E402
from src import fans as FS                                      # noqa: E402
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


def _fans(v):
    """粉丝数：取不到就返回 None。

    为什么不能用 _int：它把缺失变成 0，而 0 在下游会被算成「真的是 0 粉」，
    于是「没采到」被当成「发现一批零粉小号」——同一条 uid 抓 20 次就错 20 次。
    """
    if v is None or str(v).strip() == "":
        return None
    n = _int(v)
    return n if n > 0 else None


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
                "followers": _fans(u.get("followers_count")),
                "likes": _int(m.get("attitudes_count")),
                "reposts": _int(m.get("reposts_count")),
                "comments": _int(m.get("comments_count")),
                "when": w.timestamp() if w else 0.0,
                **text_pair(txt),
                "tags": TAG_RE.findall(txt),
            })
    return {"word": word, "posts": posts}


def _stats(posts: list[dict]) -> dict:
    if not posts:
        return {}
    n = len(posts)
    tags = collections.Counter(t for p in posts for t in (p.get("tags") or []))

    # 2026-11-30 修：`shill_scan` 直接吃原始帖会把「政务/融媒体发通稿」判成打榜。
    # 实测抽查 6 个 `shill_hit` 词全部是这一类：盐城晚报/中国普陀/义乌融媒/海曙发布
    # /环江发布/马山发布同标签栈齐发，`low_fan 0.0 零赞 0.9`。两个来源：
    #   ①粉丝字段缺失被当成 0（R7 缺失≠0）→ 只在「粉丝已知」的子集上算 low_fan；
    #   ②机构/媒体号本来就没赞、没粉 → 送进 shill 之前剔除（与 signals.gate 的
    #     skip_kinds 同口径，用同一个 `account_kind.kind_of`，R4）。
    known = [p for p in posts if p.get("followers") is not None]
    orgs = [p for p in known if _kind_of(p.get("name") or "") in ("gov", "media", "org")]
    cand = [p for p in known if _kind_of(p.get("name") or "") not in ("gov", "media", "org")]
    sh = shill_scan(cand) if len(cand) >= 3 else {}

    nk = len(known) or 1
    return {
        "n_posts": n,
        "n_known": len(known),
        "org_share": round(len(orgs) / nk, 3),
        "n_uids": len({p["uid"] for p in posts if p["uid"]}),
        "low_fan": round(sum(1 for p in known if (p.get("followers") or 0) < LOW_FAN) / nk, 3),
        "zero_like": round(sum(1 for p in posts if not p.get("likes")) / n, 3),
        "tags": [t for t, _ in tags.most_common(3)],
        "tag_share": round(tags.most_common(1)[0][1] / n, 3) if tags else 0.0,
        "shill_hit": bool(sh.get("hit")),
        "shill_accounts": sh.get("n_accounts") or 0,
        "shill_likes": sh.get("likes") or 0,
        "shill_tags": sh.get("tags") or [],
        "shill_names": sh.get("names") or [],
    }


def _hot_words(db, top: int, board_top: int = 3) -> list[str]:
    """用最新一张快照的排名当词表（不猜热门）。

    `top` 只切主榜，`board_top` 给每个分类榜留席位（默认各 3）。
    2026-11-30 改：原来 `rows[:top]` 把四个分类榜整体排在主榜后面，等于
    分类榜一条都取不到 —— 实测「恋与深空」近 3 天上榜 3 次、「剑网3」2 次，
    但 `hot_posts` 里 0 行，因为主榜前 12 里没有它们。分类榜的 rank 是**各榜
    内序号**，所以必须按榜分别切片，不能混在一起排。

    2026-11-30 补（第二次）：分类榜切片只救得了「挂在分类榜上」的词。挂在**主榜
    35~50 名**的游戏/影视/财经词条依然一条都取不到（实测恋与深空 24h 上榜 6 次
    最高 36 名、`hot_posts` 2 行；剑网3 最高 35 名、0 行）。所以加保底名额：
    主榜里命中「游戏营销/影视娱乐/金融/商业」的词条不看排名直接入选，名额从
    尾部挤掉等量词条 —— **总请求数不变**，这是关键（见 `_PRIORITY` 注释）。
    """
    last = db.client["monitor"]["hot_items"].find_one(sort=[("ts", -1)])
    if not last:
        return []
    ts = last["ts"]
    rows = list(db.client["monitor"]["hot_items"].find({"ts": ts}))
    by_board: dict[str, list[dict]] = {}
    for r in rows:
        by_board.setdefault((r.get("board") or "realtimehot"), []).append(r)
    out: list[str] = []
    for b, rs in by_board.items():
        rs.sort(key=lambda r: int(r.get("rank") or 999))
        out += [r["word"] for r in rs[:top if b == "realtimehot" else board_top]
                if r.get("word")]

    # 保底名额：主榜里带领域标记的词不看排名直接入选。名额从尾部等量挤掉，
    # 所以**每轮请求数不变**（加词不加成本，代价是尾部少抓 N 个词）。
    want = _priority_words(by_board.get("realtimehot") or [])
    room = min(len(want), max(0, top // 3))
    if room:
        tail = list(dict.fromkeys(out))
        tail = [w for w in tail if w not in want[:room]]
        out = want[:room] + tail[:len(tail) - room]
    out = list(dict.fromkeys(out))           # 同一个词可能同时挂在两个榜上

    # 按更新率分配额度（AoI 的最朴素一步，2026-12-01）：固定取前 N 会把额度平均分给
    # 活词和死词 —— 「A股」一天上千帖、「剑网3」十几条，前者每 500 秒才采一次，后者
    # 搜回来 0~2 条。这里把「按事件时间去重后一天不足 0.15 条」的词挤出去，空出的名额
    # 按率排序补回来（**总请求数不变**）。缺失率数据的词保留（R7：没采到≠死）。
    try:
        from src import pubrate as PR
        table = PR.rates(db, out)
        keep, dead = PR.alive(out, table)
        spare = len(out) - len(keep)
        if spare > 0:
            rest = [w for w, rs in by_board.items() for w in
                    [r["word"] for r in sorted(rs, key=lambda r: int(r.get("rank") or 999))]
                    if w and w not in keep]
            rest_table = PR.rates(db, rest[:40])
            fill = [w for w in PR.order(rest, rest_table) if (rest_table.get(w) or (0, 0))[0] >= 0.5]
            out = keep + fill[:spare]
            print("  额度重分配：踢掉 %d 个死词（例：%s）· 补回 %d 个 · %s" % (
                len(dead), "、".join(dead[:3]) or "-", len(fill[:spare]), PR.line(table, keep)))
    except Exception as e:                    # noqa: BLE001
        print("  额度重分配跳过（%s: %s）" % (type(e).__name__, e))
    # 出榜后继续跟（2026-12-03 用户定）：词条生命周期常只有几小时，一掉榜就再也
    # 采不到。今天实测 302 个词「近 24 小时没有新帖」被跳过，里面就有前一天的
    # 华为见非凡、VOGUE 叠穿 —— 不是没人说，是我们不看了。
    # 取「近 HOT_FOLLOW_H 小时还上过榜、但已不在当前词表」的词，按最后出现时间
    # 倒序补 HOT_FOLLOW_N 个；名额从尾部挤掉等量，**总请求数不变**。
    try:
        import datetime as _dt
        from os import environ as _env
        _fh = float(_env.get("HOT_FOLLOW_H", "6"))
        _fn = int(_env.get("HOT_FOLLOW_N", "6"))
        if _fh > 0 and _fn > 0:
            # hot_items.ts 是 **epoch 浮点**（实测 1796300065.219），不是 datetime：
            # 用 datetime 作边界时 count=0 且迭代 0 条，异常也不抛 → 分支静默什么都不做
            # （2026-12-03 就这样白跑一轮）。这里必须按数字比。
            _cut = float(ts) - _fh * 3600.0
            _seen: dict[str, float] = {}
            for _r in db.client["monitor"]["hot_items"].find(
                    {"ts": {"$gte": _cut}}, {"word": 1, "ts": 1}):
                _w = _r.get("word")
                if _w and _w not in out:
                    _seen[_w] = max(_seen.get(_w, 0.0), float(_r["ts"]))
            # 只补「确实还在被人说」的掉榜词：近 24 小时有 ≥2 帖、且不再上榜。
            # 纯名人在榜词（万项妈妈发文）常在一分钟内又回来，补它等于浪费名额。
            _follow = []
            for _w, _ in sorted(_seen.items(), key=lambda kv: -kv[1]):
                _n = db.client["monitor"]["hot_posts"].count_documents({"word": _w})
                if _n >= 2:
                    _follow.append(_w)
                if len(_follow) >= _fn:
                    break
            if not _seen:
                print("  出榜续跟：窗口内没有候选（hot_items 近 %g 小时 0 行）" % _fh)
            if _follow:
                out = out[:max(0, len(out) - len(_follow))] + _follow
                print("  出榜续跟：%s（近 %g 小时上过榜、已掉榜）" % (
                    "、".join(_follow[:4]), _fh))
    except Exception as e:                    # noqa: BLE001
        print("  出榜续跟跳过（%s: %s）" % (type(e).__name__, e))

    # 轮转补位（2026-12-10 用户批准「采集面铺满」）：上面几条都在**当前榜**里挑词，
    # 结果每天被反复抓的永远是最前面那几个 —— 实测 12 小时 879 个上榜词条，
    # 有帖的只有 40 个（4.5%）。这里按「最久没抓过」补一批：候选 = 当前榜上
    # 所有词（含主榜 20~50 名、各分类榜），按 hot_posts 里最后一次抓取时间升序，
    # 取最久没抓的 K 个顶掉队尾 K 个。**只换词、不加请求**。
    try:
        from os import environ as _env2
        _k = int(_env2.get("HOT_ROTATE", "0") or 0) or max(1, len(out) // 3)
        _bw = list(dict.fromkeys(r["word"] for rs in by_board.values()
                                 for r in rs if r.get("word")))
        _bw = [w for w in _bw if w and w not in out]
        if _bw and _k > 0:
            _seen_at: dict[str, float] = {}
            for _r in db.client["monitor"]["hot_posts"].aggregate([
                    {"$match": {"word": {"$in": _bw}}},
                    {"$group": {"_id": "$word", "t": {"$max": "$ts"}}}]):
                _seen_at[_r["_id"]] = float(_r.get("t") or 0.0)
            # 没抓过的词排最前（0.0），其次是最久没抓的
            _bw.sort(key=lambda w: _seen_at.get(w, 0.0))
            _add = _bw[:_k]
            _keep = out[:max(0, len(out) - len(_add))]
            out = _keep + _add
            _never = sum(1 for w in _add if w not in _seen_at)
            print("  轮转补位：%d 个（其中从没抓过 %d 个）· 例：%s" % (
                len(_add), _never, "、".join(_add[:3])))
    except Exception as e:                    # noqa: BLE001
        from src.safe import skip
        skip("hot_stream.rotate", e)
        print("  轮转补位跳过（%s: %s）" % (type(e).__name__, e))
    # 容量上限（2026-12-10）：轮转/保底/续跟都在往 out 里加词，实测一轮涨到 35 个，
    # 而 hot 车道 0.108 qps → 35 个请求 ≈ 324 秒 > 300 秒周期，于是一轮永远跑不完。
    # 硬截断到 28（≈260 秒），多出来的词下一轮靠轮转自然轮到。
    _max = int(os.environ.get("HOT_STREAM_MAX", "28"))
    out = list(dict.fromkeys(out))[:_max]
    return out


# 值得不看排名就盯的领域。「游戏营销/影视娱乐」是用户 11-30 点名的盲区；
# 「金融/商业」历史上出过量最多的整活与券帖（分域命中率 7.0% / 3.0%）。
_PRIORITY = ("游戏营销", "影视娱乐", "金融", "商业")


def _priority_words(rs: list[dict]) -> list[str]:
    """主榜里属于 `_PRIORITY` 的词条，按排名从前往后。只取前 2 个（成本约束）。"""
    from src.buckets import bucket_of
    out: list[str] = []
    for r in sorted(rs, key=lambda x: int(x.get("rank") or 999)):
        w = r.get("word") or ""
        if w and bucket_of(w, min_len=2) in _PRIORITY:
            out.append(w)
    return out[:2]


def main() -> int:
    ap = argparse.ArgumentParser(description="词条连续采样 + 打榜信号")
    ap.add_argument("--top", type=int, default=25, help="每轮抓热榜前 N 个词")
    ap.add_argument("--pages", type=int, default=2)
    ap.add_argument("--words", nargs="*", help="指定词（不读热榜）")
    ap.add_argument("--sentinel", type=int, default=None,
                    help="额外直搜 N 个领域哨点词（不看榜，见 src/sentinel.py）")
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
    # 哨点词：按半小时槽位轮转，与榜无关（成本 1 请求/词）
    sent = [] if args.sentinel is None else SENT.pick(args.sentinel, db=db)
    src_of = {w: "sentinel" for w in sent}
    if sent:
        words = list(dict.fromkeys(sent + list(words)))
    if not words:
        print("热榜里没有词（hot_watch 没在跑？）")
        return 1
    c = _client(_cfg())
    hits = 0
    for w in words:
        _src = src_of.get(w, "realtime_stream")
        r = _one_word(c, w, 1 if _src == "sentinel" else args.pages)
        if r.get("err"):
            print("  %-16s 失败 %s" % (w, r["err"][:60]))
            continue
        st = _stats(r["posts"])
        print("  %-16s[%s] 帖%-3d 已知粉%-3d 机构%-4s 低粉%-5s 零赞%-5s shill=%s(%d)" % (
            w, "S" if _src == "sentinel" else "H", st.get("n_posts", 0), st.get("n_known", 0),
            st.get("org_share"), st.get("low_fan"), st.get("zero_like"),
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
                     # 2026-12-13：`when` 只存了字符串，`when_ts` 一直是 None（近 62,629 行里
                     # 30,203 行没有），而 `attribution/claims/causal/coord` 全都读 `when_ts`
                     # → 按发布时刻分桶的地方整片空着。抓的那一刻就知道 epoch，直接写。
                     "when_ts": float(p["when"] or 0.0),
                     # 2026-12-10：tags 从来没写进 hot_posts，下游实体抽取只能从正文
                     # 再正则一遍。抓的时候就有，直接存。
                     "tags": p["tags"],
                     "src": "realtime_stream"}
                    for p in r["posts"]])
                _docs = FS.fill(_docs)
                if _docs:
                    from src.mongo_store import stamp_synth
                    db.client["monitor"]["hot_posts"].insert_many(stamp_synth(_docs))
                    # 粉丝数当**账号属性**存一份主数据：hot_posts 里 54% 的 0 是抓取缺失，
                    # 同一条 uid 只要有一次读到正数，之后所有缺失行都能补上。
                    for _d in _docs:
                        FS.remember(_d.get("uid") or "", _d.get("followers"))
                    FS.save()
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
