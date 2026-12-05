"""事件级 vs 词条级：同一批数据换个单位，判据过闸率差多少（只读，对照用）。

动机：一条事件会被切成几十个词条（厉娜 34 个、黄仁勋 31 个），
每个词条单独跑六信号样本都太薄；合并成事件后统计力应该更强。
这个脚本只**对照**，不改任何判定。
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import eventfamily as EF                      # noqa: E402
from src import signals as SG                          # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri  # noqa: E402


def _rows(db, words: list[str], days: float) -> list[dict]:
    cut = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)).timestamp()
    cur = db["hot_posts"].find({"word": {"$in": words}, "ts": {"$gte": cut}})
    seen, out = set(), []
    for r in cur:
        m = str(r.get("mid") or "")
        if not m or m in seen:
            continue
        seen.add(m)
        out.append(r)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=7.0)
    ap.add_argument("--top", type=int, default=25)
    ap.add_argument("--min-posts", type=int, default=8)
    a = ap.parse_args()
    st = MongoStore(default_uri(), default_db())
    db = st.client["monitor"]
    fams = EF.mine(db, a.days, 4)
    order = sorted(fams.items(), key=lambda kv: -len(kv[1]))[: a.top]
    print("%-14s %5s %6s %6s   %-22s %-22s" %
          ("事件族", "词条", "帖", "号", "事件级总闸", "词条级（单独跑）"))
    print("-" * 96)
    n_fam_pass = n_word_pass = n_word = 0
    for key, wrows in order:
        words = [r["word"] for r in wrows]
        rows = _rows(db, words, a.days)
        if len(rows) < a.min_posts:
            continue
        sig = SG.signals(rows)
        ok, why = SG.gate(sig)
        n_fam_pass += 1 if ok else 0
        # 词条级：每个词单独算（不够 8 帖的不计）
        wp = 0
        for w in words:
            sub = [r for r in rows if r.get("word") == w]
            if len(sub) < a.min_posts:
                continue
            n_word += 1
            sok, _ = SG.gate(SG.signals(sub))
            wp += 1 if sok else 0
        n_word_pass += wp
        print("%-14s %5d %6d %6d   %-22s %d/%d 个词条过闸" %
              (key[:14], len(words), len(rows), len({r.get("uid") for r in rows}),
               ("过闸 " + (why or "")[:16]) if ok else "未过闸", wp, len(words)))
    print("\n事件级过闸 %d 个；词条级过闸 %d / %d 个词条（≥%d 帖的）"
          % (n_fam_pass, n_word_pass, n_word, a.min_posts))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
