"""热搜词条的「集群」体检：谁在短时间内铺了大量词条，铺词条的帖子里都是些什么号。

为什么要按集群看：单个词条说明不了什么（任何真实事件都会上榜），
买热搜的形态是**一批同主体的词条同时挂在榜上**——「成毅演技」「成毅台词」
「成毅白龙挂腰腹力量」…… 每条排名都不高，但加起来几十条，
再由一批低粉号（粉丝号/数据号）在每条下面抢占首屏。

判定链：
1. 从近 N 小时的热搜快照里取所有词条
2. 找出在 ≥MIN_WORDS 个不同词条里都出现的 2~4 字片段 → 候选主体
3. 每个主体的「词条数 / 首现排名分布 / 榜上时长」→ 铺量强度
4. 该主体词条下抓到的帖子 → 低粉占比、粉丝号占比、零赞占比 → 谁在撑
5. 综合打分排序

用法：
    "$PY" -u -m scripts.hot_buzz                # 近 24 小时
    "$PY" -u -m scripts.hot_buzz --hours 72 --top 12
    "$PY" -u -m scripts.hot_buzz --tag 成毅     # 只看一个主体，打印到帖子级
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import sys

from src.mongo_store import MongoStore, default_db, default_uri

CST = dt.timezone(dt.timedelta(hours=8))
UTC = dt.timezone.utc

MIN_WORDS = 6          # 一个片段至少出现在这么多条词条里，才算「主体」
MIN_POSTS = 8          # 该主体的词条下至少要有这么多帖子才评分
LOW_FANS = 500         # 低于这个粉丝数算「低粉号」
MAX_SUB = 4            # 片段最长 4 字（中国明星名 2~3 字，节目/剧名 3~4 字）


def _num(v) -> int:
    """'1.4万' → 14000。微博的粉丝数/赞数是「1.4万」这种字符串。"""
    s = str(v or "0").strip()
    try:
        if s.endswith("万"):
            return int(float(s[:-1]) * 10000)
        if s.endswith("亿"):
            return int(float(s[:-1]) * 100000000)
        return int(float(s))
    except ValueError:
        return 0


def _ts(v) -> float:
    if hasattr(v, "timestamp"):
        if v.tzinfo is None:
            v = v.replace(tzinfo=UTC)
        return v.timestamp()
    return float(v or 0)


def load(db, hours: int) -> tuple[list[dict], dict]:
    """返回（词条快照行, {word: [post...]}），帖子按 mid 去重。"""
    cut = dt.datetime.now(UTC) - dt.timedelta(hours=hours)
    items = list(db.client["monitor"]["hot_items"].find(
        {"ts": {"$gte": cut.timestamp()}}, {"ts": 1, "word": 1, "rank": 1}))
    seen: dict[tuple, dict] = {}
    for r in db.client["monitor"]["hot_posts"].find(
            {"ts": {"$gte": cut.timestamp()}}):
        seen[(r["word"], r["mid"])] = r
    posts = collections.defaultdict(list)
    for (w, _m), r in seen.items():
        posts[w].append(r)
    return items, posts


def subjects(words: set[str]) -> dict[str, set[str]]:
    """从词条里挖出「被反复提到的 2~4 字片段」。

    不用艺人名单：名单要维护，而且会漏掉综艺、剧名、电竞赛事。
    纯靠「同一片段在多少条词条里出现」来发现——真实事件也会有（比如「金价」），
    所以后面还要用低粉占比、词条排名分布这些信号区分。
    """
    idx: dict[str, set[str]] = collections.defaultdict(set)
    for w in words:
        for n in range(2, MAX_SUB + 1):
            for i in range(len(w) - n + 1):
                frag = w[i:i + n]
                if frag.strip() == frag and not frag.isdigit():
                    idx[frag].add(w)
    # 只保留「主体型」片段：出现在 ≥MIN_WORDS 条词条里，且多数词条**以它开头**。
    # 不加这条，「个月」「分钟」「女友」这种高频普通词会霸榜 —— 它们散落在毫无关系的词条里，
    # 而「成毅」「巅峰挑战赛」这类主体总是被放在词条开头（微博的词条命名习惯）。
    out = {}
    for f, ws in idx.items():
        if len(ws) < MIN_WORDS:
            continue
        head = sum(1 for w in ws if w.startswith(f))
        if head / len(ws) >= 0.6:
            out[f] = ws
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="热搜词条集群体检")
    ap.add_argument("--hours", type=int, default=24)
    ap.add_argument("--top", type=int, default=15)
    ap.add_argument("--tag", default="", help="只看某个主体，打印到帖子级")
    args = ap.parse_args(argv)

    db = MongoStore(default_uri(), default_db())
    items, posts = load(db, args.hours)
    if not items:
        print("这段时间没有热搜快照")
        return 1

    byword: dict[str, list[tuple[float, int]]] = collections.defaultdict(list)
    for r in items:
        byword[r["word"]].append((_ts(r["ts"]), int(r["rank"])))
    print(f"窗口 {args.hours} 小时 · {len({r['ts'] for r in items})} 张快照 · "
          f"{len(byword)} 条词条 · {sum(len(v) for v in posts.values())} 条帖子")

    if args.tag:
        subs = {args.tag: {w for w in byword if args.tag in w}}
    else:
        subs = subjects(set(byword))
        # 去重：如果一个片段是另一个片段的子串且覆盖词条相同，只留长的
        # 子串去重：短片段被长片段包含、覆盖的词条又差不多 → 只留长的
        keep: list[tuple[str, set[str]]] = []
        for frag, ws in sorted(subs.items(), key=lambda kv: (-len(kv[0]), -len(kv[1]))):
            if any(frag in k and len(ws) <= len(kws) * 1.2 for k, kws in keep):
                continue
            keep.append((frag, ws))
        subs = dict(keep)

    rows = []
    for frag, ws in subs.items():
        ps = [p for w in ws for p in posts.get(w, [])]
        if len(ps) < MIN_POSTS:
            continue
        fans = sorted(_num(p.get("followers")) for p in ps)
        low = sum(1 for f in fans if f < LOW_FANS) / len(ps)
        zero = sum(1 for p in ps if _num(p.get("likes")) == 0) / len(ps)
        nm = [str(p.get("name") or "") for p in ps]
        fan_acct = sum(1 for x, f in zip(nm, [_num(p.get("followers")) for p in ps])
                       if f < 50000 and frag in x) / len(ps)
        firsts = [min(r for _, r in byword[w]) for w in ws]
        bests = [min(r for _, r in byword[w]) for w in ws]
        # 铺量分：词条多、首现名次普遍靠后（一条条慢慢铺）、低粉多、零赞多
        spread = min(1.0, len(ws) / 15.0)
        score = (0.30 * spread + 0.30 * low + 0.20 * zero + 0.20 * fan_acct)
        rows.append({
            "frag": frag, "n_words": len(ws), "n_posts": len(ps),
            "low": low, "zero": zero, "fan_acct": fan_acct,
            "median_fans": fans[len(fans) // 2],
            "first_med": sorted(firsts)[len(firsts) // 2],
            "best": min(bests), "score": score,
        })

    rows.sort(key=lambda r: -r["score"])
    print(f"\n{'主体':<12}{'词条':>4}{'帖':>4}{'低粉':>6}{'零赞':>6}{'粉丝号':>7}"
          f"{'粉中位':>8}{'首现中位':>8}{'最高':>5}{'分':>6}")
    for r in rows[:args.top]:
        print(f"{r['frag']:<12}{r['n_words']:4d}{r['n_posts']:4d}{r['low']:6.0%}"
              f"{r['zero']:6.0%}{r['fan_acct']:7.0%}{r['median_fans']:8d}"
              f"{r['first_med']:8.0f}{r['best']:5d}{r['score']:6.2f}")

    if args.tag and rows:
        print(f"\n[{args.tag}] 的词条与首屏账号：")
        for w in sorted(subs.get(args.tag, ()), key=lambda x: min(r for _, r in byword[x])):
            seq = sorted(byword[w])
            print(f"  {dt.datetime.fromtimestamp(seq[0][0], CST).strftime('%m-%d %H:%M')}"
                  f" 首现第{seq[0][1]:2d}名 · {len(seq):3d} 张 · {w}")
        for w in sorted(subs.get(args.tag, ())):
            ps = posts.get(w, [])
            if not ps:
                continue
            ps.sort(key=lambda p: -_num(p.get("likes")))
            print(f"\n  ── {w}（{len(ps)} 帖）")
            for p in ps[:6]:
                print(f"     {str(p.get('name'))[:14]:<16} 粉{str(p.get('followers')):>7}"
                      f" 赞{str(p.get('likes')):>5} · {(p.get('text') or '')[:40]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
