"""出一张「领域打法」卡（电商带货 / 影视控评 / 游戏营销）。

    python -m scripts.domain_card Viper跟观众告别 --write
    python -m scripts.domain_card --scan --days 3 --write 3    # 三域各挑一个够样本的词条
"""

from __future__ import annotations

import argparse
import datetime as dt
import os

from src.evidence import card as C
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
        card = C.Card("domain", word, v, f"近 {days:.0f} 天", body)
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


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("word", nargs="?", default="")
    ap.add_argument("--days", type=float, default=7.0)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--scan", action="store_true")
    ap.add_argument("--take", type=int, default=3)
    a = ap.parse_args(argv)
    db = _db()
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
