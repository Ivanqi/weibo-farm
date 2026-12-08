"""把历史数据里的 HTML 表情标签回填成纯文本（2026-12-07）。

背景：微博评论/正文里的表情是 `<img alt="[二哈]" ...>`，`plain_text()` 2026-12-07
才改成「把 alt 文本留下」。新数据是干净的，**老数据还带着标签**——同一议题
昨天的卡是脏的、今天的是干净的，跨天比较会失真。

为什么单独一个脚本而不是 update_many：Mongo 不支持正则替换，只能逐条读出来改。
所以必须幂等 + 可续跑（中断后重跑只处理还没改的）。

用法：
    python -m scripts.backfill_text --coll comments --limit 3000 --dry
    python -m scripts.backfill_text --coll comments --limit 0      # 全量
    python -m scripts.backfill_text --all                          # comments + posts

判据：只有 `plain_text(原文) != 原文` 才写，避免无意义写放大。
"""
from __future__ import annotations

import argparse
import sys
import time

from src.mongo_store import MongoStore, default_db, default_uri, plain_text

QUERY = {"text": {"$regex": "<img"}}
BATCH = 500


def run(coll, limit: int = 0, dry: bool = False, quiet: bool = False) -> dict:
    st = MongoStore(default_uri(), default_db())
    c = st.client[default_db()][coll]
    total = c.count_documents(QUERY)
    if not quiet:
        print("%-9s 带 <img> 的文档 %d 条%s" % (coll, total, "（dry-run，不写）" if dry else ""))
    seen = fixed = failed = 0
    t0 = time.time()
    cur = c.find(QUERY, {"text": 1}).batch_size(BATCH)
    for doc in cur:
        if limit and seen >= limit:
            break
        seen += 1
        old = doc.get("text") or ""
        new = plain_text(old)
        if new == old:
            continue
        if not dry:
            try:
                c.update_one({"_id": doc["_id"]}, {"$set": {"text": new}})
            except Exception as e:                                    # noqa: BLE001
                failed += 1
                print("  写入失败 %s：%r" % (doc["_id"], e), file=sys.stderr)
                continue
        fixed += 1
        if not quiet and fixed % 500 == 0:
            print("  已处理 %d · 已改 %d · %.0f 秒" % (seen, fixed, time.time() - t0))
    left = c.count_documents(QUERY)
    if not quiet:
        print("%-9s 扫描 %d · 改写 %d · 失败 %d · 剩余 %d · %.0f 秒"
              % (coll, seen, fixed, failed, left, time.time() - t0))
    return {"coll": coll, "seen": seen, "fixed": fixed, "failed": failed, "left": left}


def in_place(coll, limit: int = 0, dry: bool = False, yes: bool = False) -> dict:
    _yes = yes
    """就地重清洗：`text` 里有标签就按**当前** `plain_text` 重算，`text_rev` 自增。

    为什么需要它（2026-12-07）：`plain_text` 从正则换成 HTMLParser 后，历史上
    没留下 `text_raw` 的行（3,934 条评论）无法用「从 raw 重算」的方式修复；
    只能就地重洗。**这类改写不可回滚**，所以：
    1. 只改「确实含标签」的行（幂等，第二次跑改写 0 条）；
    2. 每条自增 `text_rev`，让「有 raw 可回滚（rev=1）」与「不可回滚（rev>=2）」
       永远是两个可区分的等价类；
    3. `--dry` 只报数不写；**不 dry 不 `--yes` 一律拒绝执行**，先打 5 条 diff 样本。
       幂等只保证「重复跑不更坏」，不保证「第一次就对」——安全阀是抽样给人看。
    """
    from src.mongo_store import plain_text

    c = MongoStore(default_uri(), default_db()).client[default_db()][coll]
    q = {"text": {"$regex": "<[a-zA-Z/]"}}
    n_scan = n_fix = 0
    blocked = (not dry) and (not _yes)
    shown = 0
    for d in c.find(q, {"text": 1, "text_rev": 1}).limit(limit or 0):
        n_scan += 1
        new = plain_text(d.get("text") or "")
        if new == (d.get("text") or ""):
            continue
        n_fix += 1
        if blocked and shown < 5:      # 先给人看 5 条 diff，再决定
            shown += 1
            print("  改前 %r" % (d.get("text") or "")[:70])
            print("  改后 %r" % new[:70])
        if not blocked:
            c.update_one({"_id": d["_id"]},
                         {"$set": {"text": new},
                          "$inc": {"text_rev": 1}})
    if blocked:
        print("%s：%d 条待改（未执行）。先看上面的样本，确认后加 --yes" % (coll, n_fix))
    return {"coll": coll, "scan": n_scan, "fix": n_fix, "dry": dry, "blocked": blocked}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="回填历史数据里的 HTML 表情标签")
    ap.add_argument("--coll", default="comments", help="集合名（默认 comments）")
    ap.add_argument("--all", action="store_true", help="comments + posts 一起跑")
    ap.add_argument("--limit", type=int, default=0, help="本次最多扫描多少条（0=全部）")
    ap.add_argument("--dry", action="store_true", help="只统计不写")
    ap.add_argument("--in-place", action="store_true",
                    help="就地重清洗（按当前 plain_text 重算 text，text_rev 自增；幂等）")
    ap.add_argument("--yes", action="store_true",
                    help="确认就地改写（不带它只出 diff 样本并拒绝执行）")
    args = ap.parse_args(argv)

    colls = ["comments", "posts"] if args.all else [args.coll]
    if args.in_place:
        for _c in colls:
            r = in_place(_c, args.limit, args.dry, args.yes)
            print("%-10s 就地扫描 %d · 改写 %d%s" % (_c, r["scan"], r["fix"], "（dry）" if r["dry"] else ""))
        return 0
    out = [run(c, limit=args.limit, dry=args.dry) for c in colls]
    bad = [o for o in out if o["failed"]]
    if bad:
        print("⚠ 有写入失败：%r" % (bad,), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
