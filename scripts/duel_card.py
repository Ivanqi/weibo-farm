"""把「争夺点」打成一张独立报告（暂不接 buzz 卡，先看效果）。

  "$PY" -u -m scripts.duel_card --word 谷爱凌
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import duel as DU                                             # noqa: E402
from src.mongo_store import MongoStore, as_db, default_db, default_uri  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--word", required=True)
    ap.add_argument("--limit", type=int, default=800)
    a = ap.parse_args()
    db = as_db(MongoStore(default_uri(), default_db()))
    rows = DU.rows_from_comments(db, a.word, limit=a.limit)
    d = DU.analyze(rows, (a.word,))
    print("# 争夺点 · %s（评论 %d 条）" % (a.word, d["n_rows"]))
    print(DU.section(d["duels"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
