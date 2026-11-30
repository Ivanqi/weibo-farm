"""按**当前**判据重判存量帖的抽象度（`abstract_hit` / `abstract_lex` / `abstract_score`）。

## 为什么需要它

判据改了口径（2026-11-30 上第二道闸），历史行还留着旧判定，于是「库里 72 条」
和「现在跑一遍 130 条」同时存在。任何按 `abstract_hit` 做的统计都会把两个口径混在一起。
这个脚本让存量与判据对齐，一次只做一件事：**重判并回写**。

## 为什么走检测器而不是直接调模型

阈值的唯一实现在 `src/detectors.py::AbstractDetector._run`（点赞门槛、双通道、闸门都在里面，
R4）。在这里重写一遍，等于给同一件事造第二个实现 —— 上一轮已经因此错过一次
（`hit = bool(m.hit or m_hit)` 短路了点赞门槛，166 条脏数据）。

## 用法

    python -m scripts.rejudge_abstract --days 7          # 预演，只报数
    python -m scripts.rejudge_abstract --days 7 --write  # 回写

回写字段与 `monitor` 完全一致：`abstract_hit` / `abstract_lex` / `abstract_score` /
`abstract_kinds` / `abstract_at`。
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src import safe                                  # noqa: E402
from src.detectors import AbstractDetector            # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri  # noqa: E402

BATCH = 200


def _posts(db, days: float, limit: int, topic: str) -> list[dict]:
    q: dict = {"text": {"$exists": True, "$ne": ""}}
    if days > 0:
        q["when_ts"] = {"$gte": time.time() - days * 86400.0}
    if topic:
        q["topic"] = topic
    cur = db["posts"].find(q, {"text": 1, "likes": 1, "mid": 1, "uid": 1,
                               "pic_num": 1, "ocr_text": 1, "ocr_n": 1,
                               "when_ts": 1, "topic": 1}).sort("when_ts", -1)
    return list(cur.limit(limit))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=7.0, help="只看最近 N 天（0 = 不限）")
    ap.add_argument("--limit", type=int, default=20000)
    ap.add_argument("--topic", default="", help="只重判某个议题")
    ap.add_argument("--write", action="store_true", help="不写就只报数")
    a = ap.parse_args()

    store = MongoStore(default_uri(), default_db())
    db = store.db
    rows = _posts(db, a.days, a.limit, a.topic)
    if not rows:
        print("没有可选帖")
        return 0

    det = AbstractDetector()
    det._load()

    old_hit = sum(1 for r in rows if r.get("abstract_hit"))
    old_lex = sum(1 for r in rows if r.get("abstract_lex"))
    now = time.time()
    up = down = 0
    n_hit = n_lex = 0

    for i in range(0, len(rows), BATCH):
        part = rows[i:i + BATCH]
        res = det._run(part)
        # 检测器返回 list[Detection]（本模块只产一条），明细按帖序排在 scores 里
        dets = res if isinstance(res, list) else [res]
        scores = []
        for d in dets:
            scores.extend(((d.detail or {}).get("scores") or []))
        # 检测器会先过滤（过短 / 纯转发噪声），所以明细条数 <= 入参条数。
        # 按 mid 对齐，不用位置对齐 —— 位置对齐会让整批错位写脏数据。
        by_mid = {str(x.get("mid") or ""): x for x in scores}
        for p in part:
            s = by_mid.get(str(p.get("mid") or ""))
            if s is None:
                continue
            hit = bool(s.get("hit"))
            lex = bool(s.get("lex"))
            n_hit += hit
            n_lex += lex
            if hit and not p.get("abstract_hit"):
                up += 1
            elif p.get("abstract_hit") and not hit:
                down += 1
            if a.write:
                store.db["posts"].update_one(
                    {"_id": p["_id"]},
                    {"$set": {"abstract_hit": hit,
                              "abstract_lex": lex,
                              "abstract_score": round(float(s.get("prob") or 0.0), 4),
                              "abstract_kinds": list(s.get("kinds") or []),
                              "abstract_at": now}})
        print("  … %d/%d" % (min(i + BATCH, len(rows)), len(rows)), flush=True)

    print("\n重判 %d 条（%s）" % (len(rows), "已回写" if a.write else "预演，未写"))
    print("  旧口径 abstract_hit %d / abstract_lex %d" % (old_hit, old_lex))
    print("  新口径 abstract_hit %d / abstract_lex %d" % (n_hit, n_lex))
    print("  变化：新增命中 %d · 撤销命中 %d" % (up, down))
    skips = safe.report_lines()
    if skips:
        print("  跳过 %d 次（WF_SKIP_DEBUG=1 看明细）" % sum(
            1 for _ in skips))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
