"""A/B 两条「词表之外」的发现线（与 scripts/discover.py 的 L1 发现层无关，后者是旧的热榜队列）。

A（默认）：`--days 7` —— 在 posts + hot_posts 里找「这段时间才开始被很多人说」的片段。
B：`--hot` —— 在 hot_items 的**词条名**里找「多个词条共用、但自己没成词条」的片段，
   这是「一件事被切成几个词条」的反向用法。

两条都只输出候选，不进采集、不出卡。先看能不能挖出东西，再谈接线。

用法：
    python -m scripts.discover_terms --days 7 --min-uids 3 --top 20
    python -m scripts.discover_terms --hot --hours 24 --top 20
"""
from __future__ import annotations

import argparse
import datetime as dt
from collections import defaultdict

from src import entities as E
from src.mongo_store import MongoStore, default_db, default_uri


def _ts(v) -> float:
    """把 posts.at（datetime）／hot_posts.ts（epoch）／字符串统一成 epoch。"""
    if isinstance(v, dt.datetime):
        d = v if v.tzinfo else v.replace(tzinfo=dt.timezone.utc)
        return d.timestamp()
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str) and v.strip():
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
            try:
                return dt.datetime.strptime(v[:19], fmt).replace(tzinfo=dt.timezone.utc).timestamp()
            except ValueError:
                continue
    return 0.0


def _db():
    return MongoStore(default_uri(), default_db()).client


def _lcs_len(a: str, b: str) -> int:
    """最长公共子串长度（滑窗碎片的相似度用它，比包含关系可靠）。"""
    best = 0
    prev = [0] * (len(b) + 1)
    for i in range(1, len(a) + 1):
        cur = [0] * (len(b) + 1)
        for j in range(1, len(b) + 1):
            if a[i - 1] == b[j - 1]:
                cur[j] = prev[j - 1] + 1
                if cur[j] > best:
                    best = cur[j]
        prev = cur
    return best


def _collapse(rows: list[dict]) -> list[dict]:
    """同一簇的滑窗碎片只留一个代表（2026-12-09 用户：「看得一头雾水」）。

    `海洋无` / `海洋无限`、`航MH3` / `马航MH`、`长马姆达` / `马姆达尼` 是同一次
    出现的几种切法，全部列出来等于让读者自己拼图。规则：两个片段的最长公共子串
    占较短者 60% 以上、且帖数相差不超过 20%，就当作同一簇，只留帖数多的那个
    （同帖数留更长的）。**不合并计数** —— 合并会把「海洋无限」虚报成三倍。
    """
    keep: list[dict] = []
    for r in sorted(rows, key=lambda x: (-x["n"], -len(x["term"]))):
        t = r["term"]
        dup = False
        for k in keep:
            u = k["term"]
            if r["n"] > k["n"] * 1.2:
                continue
            if _lcs_len(t, u) >= max(2, int(min(len(t), len(u)) * 0.6)):
                dup = True
                break
        if not dup:
            keep.append(r)
    return keep


def run_a(db, days: float, bg_days: float, top: int, min_uids: int) -> None:
    now = dt.datetime.now(dt.timezone.utc).timestamp()
    since = now - days * 86400
    bg_since = since - bg_days * 86400

    docs = []
    cut_dt = dt.datetime.utcfromtimestamp(bg_since)
    for d in db["monitor"]["posts"].find(
            {"at": {"$gte": cut_dt}}, {"text": 1, "uid": 1, "at": 1}):
        docs.append({"text": d.get("text") or "", "uid": d.get("uid") or "",
                     "ts": _ts(d.get("at"))})
    for d in db["monitor"]["hot_posts"].find(
            {"ts": {"$gte": bg_since}}, {"text": 1, "uid": 1, "ts": 1}):
        docs.append({"text": d.get("text") or "", "uid": d.get("uid") or "",
                     "ts": _ts(d.get("ts"))})
    print("扫到 %d 条文本（近 %.0f 天 + 背景 %.0f 天）" % (len(docs), days, bg_days))

    win = E.scan([d for d in docs if d["ts"] >= since], since=since)
    bg = E.scan([d for d in docs if bg_since <= d["ts"] < since], since=bg_since)
    rows = E.novel(win, bg, min_uids=min_uids, known=E._known())
    if not rows:
        print("没有候选（阈值太严：放宽 --min-uids 或减小 --days）")
        return
    print("\n%-12s %5s %5s %5s %6s  %-12s" % ("候选片段", "帖", "号", "背景", "新颖度", "首见"))
    for r in _collapse(rows)[:top]:
        print("%-12s %5d %5d %5d %6.2f  %-12s"
              % (r["term"], r["n"], r["uids"], r["bg"], r["novelty"], E.fmt_ts(r["first"])))
    print("\n读法：号多 + 新颖度接近 1 + 首见在这段时间 = 值得人工看一眼是什么。")
    print("它是「新词」，不是「新事件」—— 是不是一件事要人判。")


def run_b(db, hours: float, top: int, min_words: int) -> None:
    now = dt.datetime.now(dt.timezone.utc).timestamp()
    since = now - hours * 3600
    words: dict[str, int] = {}
    for d in db["monitor"]["hot_items"].find({"ts": {"$gte": since}}, {"word": 1, "ts": 1}):
        w = (d.get("word") or "").strip()
        if w:
            words[w] = words.get(w, 0) + 1
    print("近 %.0f 小时词条 %d 个" % (hours, len(words)))

    known = E._known()
    owner: dict[str, set[str]] = defaultdict(set)
    for w in words:
        if w in known:
            continue
        for g in E.grams(w):
            if g != w:
                owner[g].add(w)

    rows = [(g, ws) for g, ws in owner.items()
            if len(ws) >= min_words and g not in words and g not in known]
    rows.sort(key=lambda kv: (len(kv[1]), len(kv[0])), reverse=True)
    if not rows:
        print("没有「同时出现在多个词条里、自己却不是词条」的片段")
        return
    print("\n%-14s %4s  共用它的词条" % ("共用片段", "次"))
    for g, ws in rows[:top]:
        print("%-14s %4d  %s" % (g, len(ws), " / ".join(sorted(ws)[:4])))
    print("\n读法：一个片段被几个词条共用 = 这几条热搜在讲同一件事的不同侧面；")
    print("而它自己没成词条，说明一个事件被切碎了。")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=7.0)
    ap.add_argument("--bg-days", type=float, default=21.0)
    ap.add_argument("--min-uids", type=int, default=3)
    ap.add_argument("--hot", action="store_true", help="B：从词条名里找共用片段")
    ap.add_argument("--hours", type=float, default=24.0)
    ap.add_argument("--min-words", type=int, default=3)
    ap.add_argument("--top", type=int, default=20)
    a = ap.parse_args()
    db = _db()
    if a.hot:
        run_b(db, a.hours, a.top, a.min_words)
    else:
        run_a(db, a.days, a.bg_days, a.top, a.min_uids)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
