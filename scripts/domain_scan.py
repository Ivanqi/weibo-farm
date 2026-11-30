"""三个水军活跃领域的日常扫描：电商带货 / 影视控评 / 游戏营销。

回答的问题不是「有没有水军」，而是**这一行里量是怎么做上去的**：
- 电商带货：同一套券文案被多少个号、在多少分钟内发出去（`generator` 骨架簇 + 1 分钟齐发）
- 影视控评：短评正文的同骨架率 + 参与号的粉丝档（控评分靠大量低权重号）
- 游戏营销：福利话术的同骨架率 + 媒体号占比（通稿分发 ≠ 投放）

数据源是 `monitor.hot_posts`（热搜词条下的帖）+ `monitor.posts`（议题线），
零额外请求 —— 这些帖已经采过了，这里只是换个切法看。

用法：
    python -m scripts.domain_scan                       # 近 3 天，三个域各看 3 个词条
    python -m scripts.domain_scan --days 7 --domains 电商带货
    python -m scripts.domain_scan --word 京东 --show 8

口径纪律（与 `scripts/ledger.py` 一致）：
- 齐发用 **1 分钟**窗口的号数，不用「10 分钟 ≥6 号」这种绝对门槛
  （实测热搜词 10 分钟桶 p50=15、95.4% 都过线，毫无区分度）。
- 同骨架用 `src.generator.skeleton`（数字/地名/话题去实体化后比 4-gram），
  不是原文 4-gram —— 同一套券模板「任选3组 / 任选4件」原文不同、骨架相同。
"""

from __future__ import annotations

import argparse
from collections import defaultdict

from src import account_kind as AK
from src import buckets as BK
from src import generator as GEN
from src import scamdomains as SD
from src.mongo_store import MongoStore, as_db, default_db, default_uri

DOMAINS = ("电商带货", "影视控评", "游戏营销")

# 少于这么多帖，任何「齐发/骨架」读数都是噪声（实测 1~2 条帖的词条占多数）
MIN_POSTS = 8


def _db():
    return as_db(MongoStore(default_uri(), default_db()))


def _when(s: str) -> float:
    """`when` 是微博的发布时间串（Fri Nov 20 08:51:58 +0800 2026），解析失败返回 0。

    齐发必须用**发布**时间：`ts` 是抓取时间，一批老帖被同一个快照抓进来时
    会全部落在同一分钟，看起来像「齐发」——这是 2026-11-28 之前踩过的坑。
    """
    import time as _t
    try:
        return _t.mktime(_t.strptime(s, "%a %b %d %H:%M:%S %z %Y"))
    except Exception:                                        # noqa: BLE001
        return 0.0


def _rows(db, days: float, limit: int = 30000) -> list:
    """取近 N 天的热搜帖（已发布的，按发布时间的窗口过滤）。

    `hot_posts` 的字段是 `word`（单个词条，字符串），不是 `words` 数组 ——
    2026-11-28 之前这里读 `words` 返回空，整张扫描表一条都没有。
    """
    import time
    cut = time.time() - days * 86400
    out, seen = [], set()
    for r in db["hot_posts"].find(
            {},
            {"_id": 0, "mid": 1, "uid": 1, "name": 1, "text": 1, "ts": 1,
             "word": 1, "when": 1, "likes": 1, "comments": 1, "reposts": 1}
    ).sort("ts", -1).limit(limit):
        m = str(r.get("mid") or "")
        if not m or m in seen:
            continue
        t = _when(r.get("when") or "") or float(r.get("ts") or 0)
        if t < cut:
            continue
        seen.add(m)
        r["word"] = str(r.get("word") or "")
        r["t"] = t
        out.append(r)
        if len(out) >= limit:
            break
    return out


def _post_rows(db, days: float, limit: int = 20000) -> list:
    """议题线（`posts`）也并进来：电商券文案主要出现在议题线，热搜词条层很少见。

    实测（近 3 天热搜 3 万行）：「电商带货」够 8 帖的词条一个都没有，
    而卫生巾议题下 11-23 11:06 五个带货号同发同一段京东促销 —— 那批帖在 `posts` 里。
    """
    import time
    cut = time.time() - days * 86400
    out = []
    for r in db["posts"].find(
            {"when_ts": {"$gte": cut}, "topic_rel": {"$ne": False}},
            {"_id": 0, "mid": 1, "uid": 1, "name": 1, "text": 1, "topic": 1,
             "when_ts": 1}).sort("when_ts", -1).limit(limit):
        r["word"] = str(r.get("topic") or "")
        r["t"] = float(r.get("when_ts") or 0)
        out.append(r)
    return out


def _by_domain(rows: list) -> dict:
    """按帖正文的动作词分域（一条帖只落一个域）。"""
    box = defaultdict(list)
    for r in rows:
        d = SD.domain_of(r.get("text") or "")
        if d:
            box[d].append(r)
    return box


def _by_word(rows: list, top: int) -> list:
    n = defaultdict(int)
    for r in rows:
        if r.get("word"):
            n[r["word"]] += 1
    return sorted(n.items(), key=lambda kv: -kv[1])[:top]


def _burst(rows: list) -> tuple:
    """1 分钟窗口里号数最多的一分钟 → (号数, 该分钟起点)。"""
    box = defaultdict(set)
    for r in rows:
        if r.get("t"):
            box[int(r["t"] // 60)].add(str(r.get("uid") or ""))
    if not box:
        return 0, 0
    k = max(box, key=lambda x: len(box[x]))
    return len(box[k]), k * 60


def _gen(rows: list, min_uids: int = 3) -> dict:
    """骨架聚类：簇数 / 最大簇号数 / 簇内媒体名占比。"""
    cs = GEN.cluster(rows, min_uids=min_uids, key_text="text", key_time="t")
    if not cs:
        return {"n": 0, "top_uids": 0, "top_posts": 0, "top_media": 0.0, "top_sk": ""}
    top = max(cs, key=lambda c: c["n_uids"])
    names = [str(x.get("name") or "") for x in top["posts"]]
    return {"n": len(cs), "top_uids": top["n_uids"], "top_posts": top["n_posts"],
            "top_media": round(AK.shares(names).get("media", 0.0), 3),
            "top_sk": (top.get("sk") or "")[:40]}


def _kind_mix(rows: list) -> dict:
    return AK.shares([str(r.get("name") or "") for r in rows])


def _verdict(sig: dict, gen: dict, kind: dict) -> str:
    """三档：机构分发 / 疑似投放 / 自然讨论。只给档名，不写结论句。"""
    media = kind.get("media", 0.0)
    if gen.get("top_media", 0) >= 0.6 or media >= 0.6:
        return "机构分发"
    if sig.get("burst", 0) >= 6 and gen.get("top_uids", 0) >= 3:
        return "疑似投放"
    if gen.get("top_uids", 0) >= 3 and sig.get("counter_share", 1) < 0.1:
        return "疑似投放"
    return "自然讨论"


def scan(db, days: float, domains=DOMAINS, top_words: int = 3) -> list:
    rows = _rows(db, days) + _post_rows(db, days)
    box = _by_domain(rows)
    out = []
    for d in domains:
        rs = box.get(d) or []
        if rs:
            sig = SD.signals(rs, d)
            sig["burst"], _t0 = _burst(rs)
            gen = _gen(rs)
            kind = _kind_mix(rs)
            out.append({"domain": d, "word": "（域汇总）", "n": len(rs), "sig": sig,
                        "gen": gen, "kind": kind, "verdict": _verdict(sig, gen, kind),
                        "playbook": SD.playbook(d)})
        if not rs:
            out.append({"domain": d, "n": 0, "word": "", "verdict": "无样本"})
            continue
        for w, _cnt in _by_word(rs, top_words):
            sub = [r for r in rs if r.get("word") == w]
            if len(sub) < MIN_POSTS:
                out.append({"domain": d, "word": w, "n": len(sub), "sig": {},
                            "gen": {}, "kind": {}, "verdict": "样本不足",
                            "playbook": SD.playbook(d)})
                continue
            sig = SD.signals(sub, d)
            sig["burst"], _t0 = _burst(sub)
            gen = _gen(sub)
            kind = _kind_mix(sub)
            out.append({
                "domain": d, "word": w, "n": len(sub), "sig": sig, "gen": gen,
                "kind": kind, "verdict": _verdict(sig, gen, kind),
                "playbook": SD.playbook(d),
            })
    return out


def show(rows: list) -> None:
    print(f"{'领域':<8}{'词条':<26}{'帖':>5}{'动作词':>7}{'反证':>6}{'齐发':>5}"
          f"{'骨架簇':>6}{'最大簇':>6}{'媒体':>6}  判定")
    for r in rows:
        if not r.get("n"):
            print(f"{r['domain']:<8}{'（无样本）':<26}")
            continue
        if r.get("verdict") == "样本不足":
            print(f"{r['domain']:<8}{(r['word'] or '')[:24]:<26}{r['n']:>5}"
                  f"{'':>7}{'':>6}{'':>5}{'':>6}{'':>6}{'':>6}  样本不足（<{MIN_POSTS} 帖)") 
            continue
        s, g, k = r["sig"], r["gen"], r["kind"]
        print(f"{r['domain']:<8}{(r['word'] or '')[:24]:<26}{r['n']:>5}"
              f"{s['marker_share']:>7.0%}{s['counter_share']:>6.0%}{s['burst']:>5}"
              f"{g['n']:>6}{g['top_uids']:>6}{k.get('media', 0):>6.0%}  {r['verdict']}")
        if g.get("top_sk"):
            print(f"{'':<8}最大簇骨架：{g['top_sk']}")
    for d in DOMAINS:
        pb = SD.playbook(d)
        if pb:
            print(f"\n{d} 该看什么：{' / '.join(pb)}")


def alarm_table(db, hours: float = 72.0, min_posts: int = 8) -> None:
    """域内报警表：单元 = 影视/游戏的话题词、电商的关键词。

    每条给出 齐发峰值号 / 最大骨架簇号 / 簇内媒体占比 / 判定 —— 用的是
    `src.scamdomains.alarm()`（纯函数），所以阈值改了可以离线回放。
    """
    import re as _re
    import time as _t
    from collections import Counter, defaultdict

    from src import generator as SK
    from src import scamdomains as SD

    cut = _t.time() - hours * 3600
    RE_T = _re.compile(r"#([^#]{2,24})#")
    rows = list(db["hot_posts"].find(
        {"dom": {"$in": list(SD.PLAYBOOK)}, "ts": {"$gte": cut}},
        {"word": 1, "text": 1, "uid": 1, "name": 1, "when_ts": 1, "dom": 1}).limit(6000))
    acc: dict[tuple, list] = defaultdict(list)
    for r in rows:
        d = r.get("dom") or ""
        unit = (r.get("word") or "") if d == "电商带货" else ""
        if not unit:
            m = RE_T.search(r.get("text") or "")
            unit = m.group(1) if m else ""
        if unit and len(unit) >= 4:
            acc[(d, unit)].append(r)

    print("%-8s%-24s%5s%6s%6s%8s  %s" % ("域", "单元", "帖", "峰值", "骨架", "媒体", "判定"))
    hit = 0
    for (d, unit), rs in sorted(acc.items(), key=lambda kv: -len(kv[1])):
        if len(rs) < min_posts:
            continue
        b: dict[int, set] = {}
        for r in rs:
            tt = r.get("when_ts") or 0
            if isinstance(tt, (int, float)) and tt:
                b.setdefault(int(tt // 60), set()).add(str(r.get("uid")))
        peak = max([len(v) for v in b.values()] or [0])
        sk: dict[str, set] = {}
        for r in rs:
            sk.setdefault(SK.skeleton((r.get("text") or "")[:300]), set()).add(str(r.get("uid")))
        skel = max([len(v) for v in sk.values()] or [0])
        media = sum(1 for r in rs if _is_media_name(r.get("name") or "")) / len(rs)
        ok, why = SD.alarm(peak, skel, media, len(rs))
        hit += 1 if ok else 0
        print("%-8s%-24s%5d%6d%6d%7.0f%%  %s%s" % (
            d, unit[:22], len(rs), peak, skel, media * 100,
            "⚠ " if ok else "", why))
    print()
    print("合计 %d 个单元，报警 %d 个" % (len(acc), hit))


def _is_media_name(name: str) -> bool:
    from src import account_kind as AK
    return AK.kind_of(name) in ("media", "gov", "org")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=3.0)
    ap.add_argument("--domains", default=",".join(DOMAINS))
    ap.add_argument("--top-words", type=int, default=3)
    ap.add_argument("--show", type=int, default=0, help="只列该域前 N 个词条（0=默认 3）")
    ap.add_argument("--alarm", action="store_true", help="域内报警表（齐发+同骨架+非媒体）")
    ap.add_argument("--hours", type=float, default=72.0)
    a = ap.parse_args(argv)
    if a.alarm:
        alarm_table(_db(), hours=a.hours)
        return 0
    ds = tuple(x.strip() for x in a.domains.split(",") if x.strip())
    res = scan(_db(), a.days, ds, a.top_words or 3)
    show(res)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
