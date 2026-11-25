"""把早期按「一个检测模块一个库」建的旧库，迁进 `monitor` 一个库，并按新规则重分。

## 为什么迁

旧结构是 7 个库：

    attitude / early / irony / presup / rumor / spam / whistle
    每个库下按「检测日期」建集合：attitude.20261113、early.20261113、…

翻数据要记住哪个模块在哪个库，跨模块对同一条帖（比如「这条帖的预设和反讽分别是什么」）
得连 4 个库、4 个 cursor。而 `monitor` 库本来就放着 `posts` / `verdicts`。

## 迁成什么样

    monitor.early_20261113      全量明细（含「太短」「不是断言」这些没命中的）
    monitor.early               只放命中的 —— 告警视图

集合名用 `{模块}_{检测日}`，和 `MongoStore.add_detections()` 新写的口径一致。
`whistle` 旧库的集合名是议题（女司机 / 彩礼），按 `at_iso` 折成日期，
议题名留在文档的 `topic` 字段里。

## 一条不能省的规则

**只迁有 `hit` 字段的记录。** 老数据里有些文档连 `hit` 都没有（导入时字段没写全），
一律当未命中 —— 放行的话 `early` 集合里会混进几百条 `score=-1`，
又回到「库里 196 条只有 13 条有结论」那个状态。

    python -m scripts.migrate_legacy --dry-run     # 先看会做什么
    python -m scripts.migrate_legacy
    python -m scripts.migrate_legacy --drop-old    # 迁完删旧库
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

LEGACY_DBS = ("attitude", "early", "irony", "presup", "rumor", "spam", "whistle")
TIME_KEYS = ("at_iso", "fetched_iso", "when_iso")


def _day_of(doc: dict, fallback: str) -> str:
    """这条记录是哪天跑出来的。

    `at_iso` 是检测时间，优先。没有就退到 `fetched_iso`（抓取时间），
    再没有才用集合名（旧集合名本身就是日期）。
    """
    for k in TIME_KEYS:
        v = str(doc.get(k) or "")
        if len(v) >= 10 and v[4] == "-" and v[7] == "-":
            return v[:10].replace("-", "")
    return fallback


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--drop-old", action="store_true", help="迁完删掉旧库")
    ap.add_argument("--target-db", default="")
    args = ap.parse_args()

    from pymongo import MongoClient
    from src.mongo_store import default_db, default_uri

    client = MongoClient(args.target_db or default_uri(), serverSelectionTimeoutMS=5000)
    target = client[default_db()]
    have_dbs = set(client.list_database_names())

    plan: list[tuple[str, str, str, int, int]] = []      # (旧库, 旧集合, 新集合, 总数, 命中)
    for dbn in LEGACY_DBS:
        if dbn not in have_dbs:
            continue
        for coll_name in sorted(client[dbn].list_collection_names()):
            src = client[dbn][coll_name]
            docs = list(src.find({}, {"_id": 0}))
            if not docs:
                continue
            fallback = coll_name if coll_name.isdigit() else ""
            by_target: dict[str, int] = {}
            n_hit = 0
            for d in docs:
                day = _day_of(d, fallback) or "00000000"
                by_target[f"{dbn}_{day}"] = by_target.get(f"{dbn}_{day}", 0) + 1
                if d.get("hit"):
                    n_hit += 1
            for new_coll, n in by_target.items():
                plan.append((dbn, coll_name, new_coll, n, n_hit))

    if not plan:
        print("没有可迁的旧库。")
        return 0

    print(f"{'旧库':<10}{'旧集合':<14}{'新集合':<24}{'条数':>6}{'命中':>6}")
    print("-" * 62)
    for dbn, old, new, n, h in plan:
        print(f"{dbn:<10}{old:<14}{new:<24}{n:>6}{h:>6}")
    print()

    if args.dry_run:
        print("（--dry-run，什么都没写）")
        return 0

    for dbn, old, new, _n, _h in plan:
        docs = list(client[dbn][old].find({}, {"_id": 0}))
        n_all = n_hit = 0
        for d in docs:
            day = _day_of(d, old if old.isdigit() else "") or "00000000"
            if f"{dbn}_{day}" != new:
                continue
            d["_migrated_from"] = f"{dbn}.{old}"
            # 全量明细：一律进 {模块}_{日期}
            res = target[new].update_one({"_key": d.get("_key") or d.get("mid") or str(d.get("_id"))},
                                         {"$set": d}, upsert=True)
            if res.upserted_id is not None or res.modified_count:
                n_all += 1
            # 告警视图：只收 hit 的。没有 hit 字段的老记录一律当未命中，
            # 否则 early 集合里会混进几百条 score=-1。
            if d.get("hit"):
                target[dbn].update_one({"_key": d.get("_key") or d.get("mid") or str(d.get("_id"))},
                                       {"$set": d}, upsert=True)
                n_hit += 1
        print(f"  {dbn}.{old} → {new}: 明细 {n_all} · 命中 {n_hit}")

    print()
    print(f"{'模块':<10}{'命中':>6}{'明细':>10}")
    print("-" * 28)
    for m in LEGACY_DBS:
        h = target[m].count_documents({}) if m in target.list_collection_names() else 0
        det = sum(target[c].count_documents({})
                  for c in target.list_collection_names() if c.startswith(m + "_"))
        print(f"{m:<10}{h:>6}{det:>10}")

    if args.drop_old:
        for dbn in LEGACY_DBS:
            if dbn in set(client.list_database_names()):
                client.drop_database(dbn)
                print(f"  已删库 {dbn}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
