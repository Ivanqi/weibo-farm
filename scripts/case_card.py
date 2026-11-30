"""出案卷：只对「疑似投放」那一档出卡。

用法：
    bash mongo.sh case 卫生巾            # 先看会出什么（不落盘）
    bash mongo.sh case 卫生巾 --write    # 落卡
    bash mongo.sh case --from-ledger     # 按今天每日账里「疑似投放」的事件逐个出卡

链路：`scripts/ledger.py` 给档位 → 这里只接「疑似投放」→ 出 `case-<词条>.md`。
理由：案卷是重活（要点名到 uid、要核主页），不能对每个事件都做；而且
「自然扩散」的事件根本不需要案卷——那只会制造噪音。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.evidence.card import Card
from src.evidence import pipeline as PL                       # noqa: E402
from src.evidence.sources import case as CS              # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri   # noqa: E402
from src import safe


def _db():
    return MongoStore(default_uri(), default_db()).db


def _fetch_comments(ev: dict, pages: int = 1) -> dict:
    """给锚点原帖抓首页评论。复用 comment_probe.probe_one（它负责落库与统计）。

    评论区是方法论里「小号主战场」那一层；案卷原来只有发帖层，
    读者问「有没有人接话」时没有任何读数，所以这里按需补一次（成本：1~2 个请求）。
    """
    mid = str((ev.get("anchor") or {}).get("seed") or ev.get("anchor_mid") or "")
    if not mid:
        return {}
    try:
        from scripts import comment_probe as CP2
        db = CP2._db()
        cli = CP2._client()
        if cli is None:
            return {}
        return CP2.probe_one(db, cli, {"mid": mid, "comments": 0, "likes": 0,
                                       "words": []}, pages=pages, prof=0)
    except Exception as e:                                  # noqa: BLE001
        print("  ! 抓评论失败 %s: %s" % (type(e).__name__, e))
        return {}


def _verify_people(ev: dict, cap: int = 40) -> dict:
    """把这一批出现的所有 uid 逐个核验（性别/年龄/属地/注册日）。

    案卷原来只读缓存，读者看到的分布其实取决于「缓存里恰好有谁」。
    这里改成逐个核：一批十几二十个号，成本 1.2 秒/号。
    """
    uids = []
    for key in ("burst", "clusters"):
        v = ev.get(key)
        items = [v] if isinstance(v, dict) else (v or [])
        for it in items:
            for r in (it.get("rows") or []):
                if r.get("uid"):
                    uids.append(str(r["uid"]))
    uids = list(dict.fromkeys(uids))
    if not uids:
        return {}
    try:
        from src.config import load as _load
        from scripts import hot_probe as HP
        from src.evidence import people as PP
        cli = HP._client(_load())
        gj = getattr(getattr(cli, "s", None), "get_json", None) or cli.get_json
        return PP.verify(gj, uids, cap=cap)
    except Exception as e:                                  # noqa: BLE001
        print("  ! 核验画像失败 %s: %s" % (type(e).__name__, e))
        return {}


def build(db, word: str, days: int = 7, write: bool = False, comments: int = 0,
          prof: int = 40) -> int:
    ev = CS.pick(db, word, days=days)
    lvl, txt = CS.verdict(ev)
    print("  %-24s 簇 %d · 档位 %s" % (word[:24], len(ev.get("clusters") or []), lvl))
    if lvl == "none":
        print("    → 不出案卷：%s" % txt)
        return 0
    rows = []
    try:
        for coll, key in (("hot_posts", "word"), ("posts", "topic")):
            rows += list(db[coll].find({key: word}).limit(400))
    except Exception as e:
        safe.skip(__file__, e)
        pass
    if prof > 0:
        _pp = _verify_people(ev, cap=prof)
        if _pp:
            ev["people"] = _pp
            print("    核验 %d / %d 个号" % (_pp.get("n") or 0, _pp.get("n_total") or 0))
    if comments > 0:
        _cm = _fetch_comments(ev, pages=comments)
        if _cm is not None:
            ev["comments"] = _cm or {"n": 0}
            print("    评论 %d 条 / %d 个账号" % (_cm.get("n") or 0, _cm.get("n_uids") or 0))
    body = CS.render(ev, txt, rows_for_contrast=rows)
    if not write:
        print("    （未落盘，加 --write 出卡）")
        return 0
    card = PL.raw("case", word, body, "链条", "近 %d 天" % days)
    p = card.write(db, [], extra="%s|case" % word)
    print("    → %s" % p)
    return 1


def from_ledger(db, day: str, write: bool) -> int:
    """从每日账里挑「疑似投放」的事件。账是纯计算，直接调 ledger。"""
    sys.path.insert(0, str(ROOT / "scripts"))
    from scripts import ledger as LG

    rows = LG.rows_for_day(db, day) if hasattr(LG, "rows_for_day") else []
    if not rows:
        print("每日账没有可用的行（先跑：bash mongo.sh ledger --top 16）")
        return 0
    n = 0
    for r in rows:
        if r.get("verdict") != "疑似投放":
            continue
        n += build(db, r["word"], write=write, prof=prof)
    print("共出案卷 %d 张" % n)
    return n


def main() -> int:
    ap = argparse.ArgumentParser(description="案卷：疑似投放那一档的链条")
    ap.add_argument("word", nargs="?", default="", help="词条名")
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--prof", type=int, default=40,
                    help="核验多少个批次号的主页（默认 40，覆盖一批 30 个号够用）")
    ap.add_argument("--comments", type=int, default=0,
                    help="给锚点原帖当场抓几页评论（0=只读已有缓存）")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--from-ledger", dest="from_ledger", action="store_true")
    ap.add_argument("--day", default="")
    a = ap.parse_args()

    db = _db()
    day = a.day or __import__("time").strftime("%Y%m%d")
    if a.from_ledger:
        return 0 if from_ledger(db, day, a.write) >= 0 else 1
    if not a.word:
        ap.error("要给词条名，或用 --from-ledger")
    build(db, a.word, days=a.days, write=a.write, comments=a.comments, prof=a.prof)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
