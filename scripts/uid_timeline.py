"""账号时间线：这个号在别的地方还干过什么。

为什么单独做这一个视图（2026-11-26 P1）：
- spam 判据的输入是「一个议题 7 天内的帖」，而库里 **93.9% 的号只出现在 1 个议题**，
  所以在单议题窗口里找「同一批号」必然找空（这是 spam 只剩彩礼反复报警的根因）。
- 真正像「被组织」的，是那 233 个跨 ≥3 议题的号（`半兽人浮莲紫` 9 议题、`献哥16` 3 议题）。
- 这张表不新建集合，只把 `posts` + `hot_posts` 按 uid 聚合一遍 —— 数据本来就有，
  缺的只是「按号的视角」，而不是又一层信号。

口径（与 `docs/rules.md` 一致）：
- 号的身份只由 uid 决定，改昵称不影响（R1）。
- `posts` 的 `topic` 是**采集标签**（搜索词），不是我们对内容的分类；`hot_posts` 的 `word`
  是当时的热搜词条。两者都只说明「我们在哪抓到它」，不是它属于哪个议题。
- 时间用 `at`（首次入库）与 `when`（发布时间）分列（R6），跨度的分母是「发布时刻的极差」。
"""

from __future__ import annotations

import argparse
import time
from collections import Counter, defaultdict

CST = 8 * 3600.0
MEDIA_RE = ("新闻", "日报", "晚报", "融媒", "发布", "广播", "电视台", "传媒", "网",
            "video", "Video", "视频", "直播", "观察", "周刊", "时报", "财经", "资讯",
            "视讯", "广电", "在线", "报", "台", "融", "政务", "检察", "警", "法院")


def _is_media(name: str) -> bool:
    n = name or ""
    return any(k in n for k in MEDIA_RE)


def _parse_when(w: str) -> float:
    if not w:
        return 0.0
    try:
        return time.mktime(time.strptime(w, "%a %b %d %H:%M:%S %z %Y")) - CST
    except Exception:                              # noqa: BLE001
        return 0.0


def collect(db, days: float = 7.0) -> dict:
    """把 posts 与 hot_posts 按 uid 聚成时间线。返回 {uid: {...}}。"""
    cut = time.time() - days * 86400
    agg: dict[str, dict] = {}

    def touch(uid: str, name: str, where: str, at: float, t_pub: float,
              text: str, likes: int) -> None:
        a = agg.get(uid)
        if a is None:
            a = agg[uid] = {"uid": uid, "name": name, "topics": set(), "words": set(),
                            "n": 0, "likes": 0, "t_min": 0.0, "t_max": 0.0,
                            "days": set(), "texts": []}
        if name and not a["name"]:
            a["name"] = name
        if where:
            (a["topics"] if where.startswith("t:") else a["words"]).add(where[2:])
        a["n"] += 1
        a["likes"] += max(0, likes)
        if t_pub:
            a["t_min"] = t_pub if not a["t_min"] else min(a["t_min"], t_pub)
            a["t_max"] = max(a["t_max"], t_pub)
            a["days"].add(time.strftime("%m-%d", time.gmtime(t_pub + CST)))
        if text and len(a["texts"]) < 200:
            a["texts"].append(text[:80])

    # `posts` 既没有 `at` 也没有 `day`（只有 `when` 发布时间），按时间过滤只能在 Python 里做。
    # 全库 1.7 万行，读一遍 0.2 秒，比猜字段名便宜。
    for r in db["posts"].find({}, {"uid": 1, "name": 1, "topic": 1, "text": 1,
                                   "when": 1, "likes": 1}):
        uid = str(r.get("uid") or "")
        if not uid:
            continue
        t_pub = _parse_when(r.get("when") or "")
        if t_pub and t_pub < cut:
            continue
        touch(uid, r.get("name") or "", "t:" + (r.get("topic") or ""),
              t_pub, t_pub, r.get("text") or "", int(r.get("likes") or 0))
    for r in db["hot_posts"].find({"ts": {"$gte": cut}},
                                  {"uid": 1, "name": 1, "word": 1, "text": 1,
                                   "ts": 1, "when": 1, "likes": 1}):
        uid = str(r.get("uid") or "")
        if not uid:
            continue
        ws = r.get("word") if isinstance(r.get("word"), list) else [r.get("word")]
        t_pub = _parse_when(r.get("when") or "") or float(r.get("ts") or 0)
        for w in (ws or []):
            if w:
                touch(uid, r.get("name") or "", "w:" + w, float(r.get("ts") or 0), t_pub,
                      r.get("text") or "", int(r.get("likes") or 0))
    return agg


def rows(agg: dict, min_where: int = 3, min_posts: int = 3, top: int = 40) -> list[dict]:
    out = []
    for uid, a in agg.items():
        where = len(a["topics"]) + len(a["words"])
        if where < min_where or a["n"] < min_posts:
            continue
        span_h = ((a["t_max"] - a["t_min"]) / 3600.0) if a["t_min"] else 0.0
        out.append({
            "uid": uid, "name": a["name"], "n": a["n"], "likes": a["likes"],
            "topics": sorted(a["topics"]), "words": sorted(a["words"]),
            "n_where": where, "n_days": len(a["days"]),
            "span_h": span_h, "t_min": a["t_min"], "t_max": a["t_max"],
            "media": _is_media(a["name"]),
            "repeat_text": _self_repeat(a["texts"]),
        })
    out.sort(key=lambda r: (-r["n_where"], -r["n"], -r["likes"]))
    return out[:top]


def _self_repeat(texts: list[str]) -> float:
    """同号自己发过的重复文本占比 —— 「一稿多发」最便宜的证据。"""
    if len(texts) < 2:
        return 0.0
    c = Counter(texts)
    return 1.0 - len(c) / len(texts)


def explain(r: dict) -> str:
    w = []
    w.append("%s" % (r["name"] or r["uid"]))
    w.append("号 %s" % r["uid"])
    w.append("帖 %d" % r["n"])
    w.append("议题 %d / 词条 %d" % (len(r["topics"]), len(r["words"])))
    w.append("跨 %d 天" % r["n_days"])
    if r["span_h"] >= 24:
        w.append("跨度 %.1f 天" % (r["span_h"] / 24))
    if r["media"]:
        w.append("[媒体名]")
    if r["repeat_text"] >= 0.3:
        w.append("自重复 %.0f%%" % (r["repeat_text"] * 100))
    return " · ".join(w)


def main() -> int:
    from src.mongo_store import MongoStore, as_db, default_db, default_uri

    ap = argparse.ArgumentParser(description="账号时间线：一个号在哪些地方出现过")
    ap.add_argument("--days", type=float, default=7.0)
    ap.add_argument("--min-where", type=int, default=3, help="最少出现在几个议题/词条")
    ap.add_argument("--min-posts", type=int, default=3)
    ap.add_argument("-n", "--top", type=int, default=30)
    ap.add_argument("--no-media", action="store_true", help="只看非媒体名的号")
    ap.add_argument("--tsv", default="", help="导出 TSV 路径")
    ap.add_argument("--explain", action="store_true")
    args = ap.parse_args()

    db = as_db(MongoStore(default_uri(), default_db()))
    agg = collect(db, args.days)
    rs = rows(agg, args.min_where, args.min_posts, max(args.top, 200))
    if args.no_media:
        rs = [r for r in rs if not r["media"]]
    rs = rs[:args.top]
    if not rs:
        print("近 %.0f 天没有跨 ≥%d 个议题/词条的号" % (args.days, args.min_where))
        return 0
    print("近 %.0f 天 · %d 个号出现在 ≥%d 个议题/词条（共 %d 个号有数据）\n"
          % (args.days, len(rs), args.min_where, len(agg)))
    print("%-22s %6s %5s %5s %5s %6s %8s" % ("账号", "帖", "议题", "词条", "天", "自重复", "跨度"))
    print("-" * 72)
    for r in rs:
        print("%-22s %6d %5d %5d %5d %5.0f%% %8s" % (
            (r["name"] or r["uid"])[:20], r["n"], len(r["topics"]), len(r["words"]),
            r["n_days"], r["repeat_text"] * 100,
            ("%.1f天" % (r["span_h"] / 24)) if r["span_h"] >= 24 else ("%.0f时" % r["span_h"])))
        if args.explain:
            for t in r["topics"][:5]:
                print("      · 议题 %s" % t)
            for w in r["words"][:6]:
                print("      · 词条 %s" % w)
    if args.tsv:
        from pathlib import Path
        p = Path(args.tsv)
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("w", encoding="utf-8") as f:
            f.write("uid\tname\tn_posts\ttopics\twords\tn_days\tself_repeat\tspan_h\tmedia\n")
            for r in rs:
                f.write("%s\t%s\t%d\t%s\t%s\t%d\t%.2f\t%.1f\t%s\n" % (
                    r["uid"], r["name"], r["n"], "/".join(r["topics"]),
                    "/".join(r["words"]), r["n_days"], r["repeat_text"],
                    r["span_h"], int(r["media"])))
        print("\n→ %s" % p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
