"""造「要求 / 辩护 / 无」三分类的训练集（弱标注，评估另用人工 gold）。

为什么训练集可以弱标注、评估不能：
  训练集噪声只压低上限（模型最多学到规则的样子），而**结论数字必须来自人**。
  所以评估只用 `data/debate/gold/gold.jsonl`（141 条人工），训练用这里的 2 万句。

切分按 `word`（词条）而不是随机句：同一件事的句子十有八九同形，
随机切会让评估虚高（R30，极性/谣言线都踩过）。

用法：
  "$PY" -u -m scripts.build_debate_train --days 7 --out data/debate/train.jsonl
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import arguments as AR                              # noqa: E402
from src.mongo_store import MongoStore, as_db, default_db, default_uri  # noqa: E402

SEED = 20261211
NEG_PER_POS = 2.0


def _sents(text: str) -> list[str]:
    import re
    t = re.sub(r"<[^>]+>", " ", text or "")
    return [s.strip() for s in re.split(r"[。！？!?\n；;]+", t) if 8 <= len(s.strip()) <= 80]


def _collect(days: int, cap: int) -> list[tuple[str, str, str]]:
    """→ [(sentence, label, word)]，label ∈ {要求, 辩护, 无}。

    先**收全**再分类：第一版先分类再把见过的句子塞进 seen，第二轮取负例时全部
    命中 seen → 负例 0 条，训练集只剩正例（实测 569 句全正例）。
    """
    db = as_db(MongoStore(default_uri(), default_db()))
    since = time.time() - days * 86400
    allrows: list[tuple[str, str]] = []
    seen: set[str] = set()
    for coll, wfield in (("hot_posts", "word"), ("posts", "topic")):
        cur = db[coll].find({"ts": {"$gte": since}}, {"text": 1, wfield: 1}).limit(cap)
        for r in cur:
            w = str(r.get(wfield) or "")
            for s in _sents(str(r.get("text") or "")):
                if s in seen:
                    continue
                seen.add(s)
                allrows.append((s, w))
    pos: list[tuple[str, str, str]] = []
    negs: list[tuple[str, str, str]] = []
    for s, w in allrows:
        if (AR.RE_DEMAND.search(s) or AR.RE_COND_OBLIGE.search(s)) and AR.demand_ok(s):
            pos.append((s, "要求", w))
        elif AR.RE_DEFENSE.search(s):
            pos.append((s, "辩护", w))
        else:
            negs.append((s, "无", w))
    random.Random(SEED).shuffle(negs)
    need = min(len(negs), int(max(len(pos), 1) * NEG_PER_POS))
    return pos + negs[:need]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--cap", type=int, default=40000, help="每个集合最多扫几行")
    ap.add_argument("--out", default="data/debate/train.jsonl")
    a = ap.parse_args()
    rows = _collect(a.days, a.cap)
    p = ROOT / a.out
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        for s, lab, w in rows:
            f.write(json.dumps({"text": s, "label": lab, "word": w},
                               ensure_ascii=False) + "\n")
    from collections import Counter
    c = Counter(l for _s, l, _w in rows)
    print("写入 %d 句 → %s" % (len(rows), p))
    print("分布 " + " · ".join("%s %d" % kv for kv in c.most_common()))
    print("词条数 %d（切分用）" % len({w for _s, _l, w in rows}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
