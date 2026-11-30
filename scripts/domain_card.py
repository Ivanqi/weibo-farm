"""出一张「领域打法」卡（电商带货 / 影视控评 / 游戏营销）。

    python -m scripts.domain_card Viper跟观众告别 --write
    python -m scripts.domain_card --scan --days 3 --write 3    # 三域各挑一个够样本的词条
"""

from __future__ import annotations

import argparse
import datetime as dt
import os

from src.evidence import card as C
from src.evidence import pipeline as PL
from src.evidence.sources import domain as DM
from src.mongo_store import MongoStore, as_db, default_db, default_uri

os.environ.setdefault("WF_LANE", "card")


def _db():
    return as_db(MongoStore(default_uri(), default_db()))


def _today() -> str:
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y%m%d")


def make(db, word: str, days: float = 7.0, write: bool = False) -> dict:
    c = DM.build(db, word, days=days)
    body = DM.render(c)
    v, why = DM.verdict(c)
    if write:
        card = PL.raw("domain", word, body, v, f"近 {days:.0f} 天")
        card.evidence_key = f"domain:{word}"     # 跨天比对用：同词条同域才算同一份证据
        path = card.write(db, [r["mid"] for r in c["rows"][:60]])
        print(f"卡片 → {path}")
    L = body.splitlines()
    print("\n".join(L[:8]))
    return c


def scan(db, days: float, take: int, write: bool = False) -> None:
    from scripts import domain_scan as DS
    res = DS.scan(db, days, DS.DOMAINS, 3)
    done = 0
    for r in res:
        if done >= take:
            break
        if not r.get("n") or r.get("verdict") == "样本不足":
            continue
        c = make(db, r["word"], days=days, write=write)
        done += 1
        print(f"— {r['domain']} · {r['word']} · 域判 {r['verdict']} / 卡判 {DM.verdict(c)[0]}")
    if not done:
        print("没有够样本的词条")


def auto(db, days: float, take: int, write: bool = False) -> None:
    """按「1 分钟内同骨架号数」而不是「帖数」挑：帖多的往往是自然讨论。"""
    from scripts import domain_scan as DS
    from src import generator as SK
    from src import scamdomains as SD
    cand: list[tuple] = []
    for dom in DS.DOMAINS:
        # 券词采集时 `word` 可能是搜索关键词本身（"券后"/"直播间 券"），
        # 那不是「一个热搜词条」，出成卡就是噪声 —— 只留有 #话题# 或够长的真词条。
        from scripts import scavenge_domains as SV
        _kw = set(SV.KEYWORDS.get(dom) or ())
        words = [w for w in (db["hot_posts"].distinct("word", {"dom": dom}) or [])
                 if w and w not in _kw and len(w) >= 4 and " " not in w]
        for w in words:
            rows = list(db["hot_posts"].find(
                {"word": w, "dom": dom},
                {"mid": 1, "uid": 1, "text": 1, "name": 1, "likes": 1, "when": 1,
                 "when_ts": 1, "t": 1, "ts": 1}).limit(400))
            if len(rows) < 8:
                continue
            for r in rows:
                r["skeleton"] = SK.skeleton(r.get("text") or "")
            buckets: dict[int, set] = {}
            for r in rows:
                tt = r.get("when_ts") or r.get("t") or r.get("ts") or 0
                if isinstance(tt, str):
                    continue
                if tt:
                    buckets.setdefault(int(float(tt) // 60), set()).add(str(r.get("uid")))
            peak = max([len(v) for v in buckets.values()] or [0])
            cand.append((peak, len(rows), dom, w))
    cand.sort(reverse=True)
    done, seen = 0, set()
    for peak, n, dom, w in cand:
        if done >= take or peak < 3:
            break
        if (dom, w) in seen:
            continue
        seen.add((dom, w))
        c = make(db, w, days=days, write=write)
        done += 1
        print("— %s · %s · 同分钟最多 %d 号 · 卡判 %s" % (dom, w, peak, DM.verdict(c)[0]))
    if not done:
        print("三域里没有「1 分钟内 ≥3 个号」的词条，不出卡")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("word", nargs="?", default="")
    ap.add_argument("--days", type=float, default=7.0)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--scan", action="store_true")
    ap.add_argument("--take", type=int, default=3)
    ap.add_argument("--auto", type=int, default=0,
                    help="自动挑 N 个「最像投放」的域词条出卡（零请求，全读库）")
    a = ap.parse_args(argv)
    db = _db()
    if a.auto:
        # 定时链路用它：三域各挑「齐发最集中」的一个词条。
        # 零请求（domain.build 只读 hot_posts/posts），所以可以放心放进 cards 的循环。
        auto(db, a.days, a.auto, a.write)
        return 0
    if a.scan:
        scan(db, a.days, a.take, a.write)
        return 0
    if not a.word:
        print("需要一个词条，或 --scan")
        return 2
    make(db, a.word, days=a.days, write=a.write)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
