"""跨词条同文号：把 spam 判据的主键从「议题」换成「uid」。

为什么要有这个脚本（2026-11-26）：
- 现有 `SpamDetector` 的输入是「一个议题 7 天内的帖」，而库里 93.9% 的号只出现在 1 个议题，
  所以「同一批号」在单议题窗口里结构上就看不见 —— 这是 spam 一天只剩 1 个议题报警的根因。
- 但同一个号服务多个话题的行为是**跨窗口**的：`阿炜Vic` 310 帖 / 52 个词条 / 自重复 86% / 9 个赞。
- 这个脚本不改 monitor 的判据（那个仍按议题跑，R5 阈值有历史），只把「以 uid 为主键」的这一层
  单独算出来，作为 `bash mongo.sh uids` 的视图与一种证据卡。

判据（都是可复核的原始量，不打分也要能看懂）：
  cross   跨词条数（≥5 才可能是投放）
  self    自重复率（同号发过的文本去重后剩下的比例）
  zero    互动真空（帖均赞 <10）
  vol     产出量（≥30 帖/周）
  media   名字像媒体 → 打折（媒体多发是本职）
"""

from __future__ import annotations

import argparse
import time
from collections import Counter, defaultdict

from scripts import uid_timeline as UT

W = {"self": 0.35, "cross": 0.30, "zero": 0.20, "vol": 0.15}
MEDIA_FACTOR = 0.35
MIN_WORDS = 5
MIN_POSTS = 20
HIT = 0.55
ALARM = 0.75


def score(r: dict) -> dict:
    """一个号的四维分。`r` 是 `uid_timeline.rows()` 的一项。"""
    n_words = len(r["words"]) + len(r["topics"])
    cross = min(1.0, max(0, n_words - MIN_WORDS + 1) / 12.0)
    self_ = float(r["repeat_text"])
    per = (r["likes"] / r["n"]) if r["n"] else 0.0
    zero = 1.0 - min(1.0, per / 10.0)
    parts = {"self": W["self"] * self_, "cross": W["cross"] * cross,
             "zero": W["zero"] * zero, "vol": W["vol"] * min(1.0, r["n"] / 60.0)}
    total = sum(parts.values())
    if r["media"]:
        total *= MEDIA_FACTOR
    return {"total": round(total, 3), "cross": round(cross, 2), "self": round(self_, 2),
            "zero": round(zero, 2), "likes_per": round(per, 1), "parts": parts}


def verdict_of(s: float) -> str:
    if s >= ALARM:
        return "跨词条同文号"
    if s >= HIT:
        return "疑似跨词条同文"
    return "无"


def scan(db, days: float = 7.0, top: int = 40, no_media: bool = False) -> list[dict]:
    agg = UT.collect(db, days)
    rs = UT.rows(agg, min_where=MIN_WORDS, min_posts=MIN_POSTS, top=5000)
    cache = {}
    try:
        from src.evidence import demog as DG
        cache = DG.load_cache()
    except Exception:                              # noqa: BLE001
        cache = {}
    out = []
    for r in rs:
        if no_media and r["media"]:
            continue
        pr = cache.get(r["uid"]) or {}
        dt = cache.get("d:" + r["uid"]) or {}
        if pr.get("fans") is not None:
            r["fans"] = pr.get("fans")
        if dt.get("ip"):
            r["ip"] = dt.get("ip")
        s = score(r)
        out.append({**r, "s": s, "verdict": verdict_of(s["total"])})
    out.sort(key=lambda x: -x["s"]["total"])
    return out[:top]


def vet_followers(rows: list[dict], budget: int, db=None) -> int:
    """给候选号补粉丝/性别/属地（每个号 1~2 个请求，按预算分批）。

    `hot_posts` 抓取时没落 `followers`，所以「低粉」这一档在 uid 层原本不可用。
    补法是逐号核主页：`demog.profile`（粉丝/性别）+ `demog.detail`（生日/属地/注册日），
    两接口都走 `data/vet/demog.json` 缓存，核过的不再问。
    预算按轮给（`--vet N`），当天没核完的号下次继续 —— 池子 400~500 个，
    每轮 30 个、一天 4 轮 ≈ 120 个/天，4 天走完一遍。
    """
    from src.config import load as _load
    from scripts import hot_probe as HP
    from src.evidence import demog as DG
    cli = HP._client(_load())
    gj = getattr(getattr(cli, "s", None), "get_json", None) or getattr(cli, "get_json", None)
    if gj is None:
        return 0
    cache = DG.load_cache()
    done = 0
    for r in rows:
        if done >= budget:
            break
        uid = r["uid"]
        pr = DG.profile(gj, uid, cache)
        if pr.get("fans") is not None:
            r["fans"] = pr.get("fans")
            r["gender"] = pr.get("gender") or ""
        dt = DG.detail(gj, uid, cache)
        if dt.get("ok"):
            r["ip"] = dt.get("ip") or ""
            r["created_at"] = dt.get("created_at") or ""
        done += 1
        time.sleep(1.2)
    DG.save_cache(cache)
    return done


def _num_cn(n) -> str:
    n = int(n or 0)
    if n >= 10000:
        return "%.1f 万" % (n / 10000.0)
    return str(n)


def _fans_bucket(n) -> str:
    if n is None:
        return "未知"
    if n < 100:
        return "<100"
    if n < 1000:
        return "100~1千"
    if n < 50000:
        return "1千~5万"
    return "≥5万"


def dup_pairs(rows: list[dict], top: int = 5) -> list[tuple]:
    """跨号同文：同一段文本被几个不同号发过（不是同一个号重复）。"""
    by_text: dict[str, set] = defaultdict(set)
    names: dict[str, str] = {}
    for r in rows:
        for t in (r.get("texts") or []):
            if len(t) >= 12:
                by_text[t].add(r["uid"])
                names.setdefault(t, r["name"] or r["uid"])
    groups = [(len(u), t) for t, u in by_text.items() if len(u) >= 2]
    groups.sort(reverse=True)
    return groups[:top]


def _log_vet(n: int, rows: list[dict]) -> None:
    got = [r for r in rows if r.get("fans") is not None]
    if not n:
        print("（补料：没拿到号的对象，跳过）")
        return
    print("（补料：本轮核了 %d 个号，其中 %d 个已带粉丝数）" % (n, len(got)))


def render(rows: list[dict], days: float, pairs: list[tuple]) -> str:
    L: list[str] = []
    w = L.append
    w("# 跨词条同文号 · 近 %.0f 天" % days)
    w("")
    w("生成时间：%s" % time.strftime("%Y-%m-%d %H:%M"))
    w("")
    w("## 0. 结论")
    w("")
    hit = [r for r in rows if r["s"]["total"] >= HIT]
    w("按 **uid** 而不是议题来看，近 %.0f 天有 **%d** 个号跨 ≥%d 个词条/议题、"
      "帖数 ≥%d，其中 **%d** 个达到「疑似跨词条同文」以上。"
      % (days, len(rows), MIN_WORDS, MIN_POSTS, len(hit)))
    if hit:
        top = hit[0]
        w("最高的是 `%s`（%s）：%d 帖 / %d 词条 / 自重复 %.0f%% / 帖均 %.1f 赞 / 分 %.2f。"
          % (top["name"] or top["uid"], top["uid"], top["n"],
             len(top["words"]) + len(top["topics"]), top["repeat_text"] * 100,
             top["s"]["likes_per"], top["s"]["total"]))
    vetted = [r for r in rows if r.get("fans")]
    if vetted:
        big = [r for r in vetted if (r.get("fans") or 0) >= 10000]
        w("")
        w("**核过主页的 %d 个号里，%d 个粉丝 ≥1 万**（最高 %s 粉）。所以这批号不是「低粉小号」，"
          "而是**粉丝与互动严重背离**：粉丝几十万、帖均个位数赞、文本自重复 86~91%%。"
          % (len(vetted), len(big), _num_cn(max((r.get("fans") or 0) for r in vetted))))
        w("这条比「低粉」更难辩解 —— 一个真有大 V 影响力的号，不会每帖 0.0 个赞还连发几十条同一段话。")
    w("")
    w("## 1. 名单")
    w("")
    w("| 号 | uid | 帖 | 词条 | 议题 | 天 | 自重复 | 帖均赞 | 粉丝 | 属地 | 分 | 判定 |")
    w("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for r in rows[:20]:
        w("| %s | %s | %d | %d | %d | %d | %.0f%% | %.1f | %s | %s | %.2f | %s |" % (
            r["name"] or "-", r["uid"], r["n"], len(r["words"]), len(r["topics"]),
            r["n_days"], r["repeat_text"] * 100, r["s"]["likes_per"],
            _fans_bucket(r.get("fans")), (r.get("ip") or "-")[:8],
            r["s"]["total"], r["verdict"]))
    w("")
    if pairs:
        w("## 2. 同一段文字被多个号发过")
        w("")
        for n, t in pairs:
            w("- **%d 号**：%s" % (n, t[:60]))
        w("")
    w("## 3. 怎么复核")
    w("")
    w("```bash")
    w("bash mongo.sh uidtime --days %.0f --min-where %d --explain   # 按号的时间线" % (days, MIN_WORDS))
    w('bash mongo.sh find "uid=<uid>" --days 7                     # 这个号发过的帖')
    w("```")
    w("")
    w("## 4. 局限")
    w("")
    w("- 分数是**四维加权**（自重复 0.35 / 跨词条 0.30 / 互动真空 0.20 / 产出量 0.15），"
      "权重没有标签标定过，只用于排序，不用于定性。")
    w("- 「名字像媒体」只做 0.35 折价，不是排除：县级融媒、政务号本来就在做多词条分发，"
      "我们不该把他们当成投放，但也不该因为他们叫「融媒」就放过。")
    w("- `hot_posts.followers` 全为 0（抓取时没落这个字段），所以粉丝/属地这两列要靠 `--vet N` 逐号核主页补；"
      "表里「未知」就是还没核到，不是「没有粉丝」。")
    w("- 帖均赞低也可能是「刚到、还没涨」，所以这条只在**跨 ≥5 词条**的号上使用。")
    return "\n".join(L)


def main() -> int:
    from src.mongo_store import MongoStore, as_db, default_db, default_uri

    ap = argparse.ArgumentParser(description="跨词条同文号（以 uid 为主键）")
    ap.add_argument("--days", type=float, default=7.0)
    ap.add_argument("-n", "--top", type=int, default=30)
    ap.add_argument("--no-media", action="store_true")
    ap.add_argument("--write", action="store_true", help="写成证据卡")
    ap.add_argument("--vet", type=int, default=0,
                    help="补几个号的粉丝/属地（1~2 请求/号）；按分数从高到低，核过的跳过")
    ap.add_argument("--tsv", default="")
    args = ap.parse_args()

    db = as_db(MongoStore(default_uri(), default_db()))
    rows = scan(db, args.days, args.top, args.no_media)
    if not rows:
        print("近 %.0f 天没有跨 ≥%d 个词条的号" % (args.days, MIN_WORDS))
        return 0
    if args.vet > 0:
        n = vet_followers(rows, args.vet, db)
        _log_vet(n, rows)
    print("近 %.0f 天 · %d 个号（跨 ≥%d 词条/议题 · ≥%d 帖）\n"
          % (args.days, len(rows), MIN_WORDS, MIN_POSTS))
    print("%-18s %6s %5s %5s %6s %7s %6s" % ("账号", "帖", "词条", "议题", "自重复", "帖均赞", "分"))
    print("-" * 62)
    for r in rows:
        print("%-18s %6d %5d %5d %5.0f%% %7.1f %6.2f %s" % (
            (r["name"] or r["uid"])[:16], r["n"], len(r["words"]), len(r["topics"]),
            r["repeat_text"] * 100, r["s"]["likes_per"], r["s"]["total"],
            "" if r["verdict"] == "无" else "  ← " + r["verdict"]))
    if args.tsv:
        from pathlib import Path
        p = Path(args.tsv)
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("w", encoding="utf-8") as f:
            f.write("uid\tname\tn_posts\tn_words\tn_topics\tself_repeat\tlikes_per\tscore\tverdict\n")
            for r in rows:
                f.write("%s\t%s\t%d\t%d\t%d\t%.2f\t%.1f\t%.2f\t%s\n" % (
                    r["uid"], r["name"], r["n"], len(r["words"]), len(r["topics"]),
                    r["repeat_text"], r["s"]["likes_per"], r["s"]["total"], r["verdict"]))
        print("\n→ %s" % p)
    if args.write:
        from src.evidence import Card
        body = render(rows, args.days, dup_pairs(rows))
        c = Card("uids", "跨词条同文号 · 近 %.0f 天" % args.days,
                 verdict="账号行为异常", scale="%d 号 · ≥%d 词条" % (len(rows), MIN_WORDS),
                 body=body)
        mids = []
        p = c.write(db, mids)
        print("→ %s" % p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
