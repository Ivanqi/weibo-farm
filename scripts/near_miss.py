#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""批次投放的 near-miss 台账：把「差一点就命中」的桶也列出来。

为什么需要它：现在 644 个 30 分钟桶只命中 1 个，我们只能证明「报出来的是真的」，
证明不了「该报的都报了」。没有 near-miss 样本，阈值只能靠猜 ——
上一轮的教训就是阈值在数据还少的时候定下来，然后 87% 的议题都被判成狗哨。

口径：
  命中    = batch_signal 的 hit（连号段覆盖率 ≥20%，或 ≥3 个低粉号同稿）
  near    = 没到门槛但「像」：覆盖率 ≥10% / 2 个低粉号同稿 / 同稿占比 ≥5%
  其余    = 安静

用法：
    python -u -m scripts.near_miss                # 近 7 天，按强度排序
    python -u -m scripts.near_miss --days 2 --limit 40
    python -u -m scripts.near_miss --dump data/near_miss/20261123.jsonl
    python -u -m scripts.near_miss 彩礼 --days 3   # 只看一个议题

输出每一行都给 mid 列表，方便直接回原文核验（`bash mongo.sh show <mid>`）。
"""
from __future__ import annotations

import argparse
import collections
import json
import time
from pathlib import Path

from src import cohort as C
from src.mongo_store import MongoStore, default_db, default_uri

ROOT = Path(__file__).resolve().parent.parent


def _rows(db, topic: str | None, days: float) -> list[dict]:
    q: dict = {}
    if topic:
        q["topic"] = topic
    if days:
        q["fetched_at"] = {"$gte": time.time() - days * 86400}
    cur = db["posts"].find(q, {"_id": 0})
    return list(cur)


def _short(rows: list[dict], n: int = 4) -> str:
    names = []
    for p in rows[:n]:
        fans = p.get("followers")
        names.append("%s(%s粉/赞%s)" % ((p.get("name") or "?")[:8],
                                        "-" if fans is None else fans,
                                        p.get("likes") or 0))
    return " · ".join(names)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("topic", nargs="?", default="", help="只统计一个议题")
    ap.add_argument("--days", type=float, default=7)
    ap.add_argument("--bucket", type=int, default=30)
    ap.add_argument("--min-posts", type=int, default=5, help="桶内至少几帖才看")
    ap.add_argument("--limit", type=int, default=30)
    ap.add_argument("--dump", default="", help="把明细写到 jsonl")
    ap.add_argument("--tsv", default="", help="写人工核验清单（每人一条，最后一列留空待填 1/0）")
    args = ap.parse_args()

    db = MongoStore(default_uri(), default_db()).db
    rows = _rows(db, args.topic or None, args.days)
    groups: dict[tuple[str, int], list[dict]] = collections.defaultdict(list)
    for p in rows:
        try:
            ts = float(p.get("fetched_at") or 0)
        except (TypeError, ValueError):
            continue
        if ts <= 0:
            continue
        groups[(p.get("topic") or "?", int(ts // (args.bucket * 60)))].append(p)

    cases: list[dict] = []
    for (topic, b), ps in sorted(groups.items()):
        if len(ps) < args.min_posts:
            continue
        r = C.batch_signal(ps)
        if not (r.get("hit") or r.get("near")):
            continue
        g = (r.get("dup_groups") or [{}])[0]
        cases.append({
            "topic": topic,
            "bucket_at": b * args.bucket * 60,
            "n_posts": r.get("n_posts"),
            "n_uids": r.get("n_uids"),
            "coverage": r.get("coverage"),
            "segments": r.get("segments"),
            "dup_accounts": r.get("dup_accounts"),
            "dup_share": r.get("dup_share"),
            "strength": r.get("strength"),
            "hit": bool(r.get("hit")),
            "hit_by": r.get("hit_by") or "",
            "kinds": r.get("kinds") or {},
            "batch_names": r.get("batch_names") or [],
            "dup_names": (g.get("names") or []),
            "dup_text": (g.get("text") or "")[:60],
            "mids": [str(p.get("mid") or "") for p in ps][:20],
            "sample": _short(ps),
        })

    cases.sort(key=lambda c: (-int(c["hit"]), -c["strength"]))
    hits = [c for c in cases if c["hit"]]
    near = [c for c in cases if not c["hit"]]

    print("窗口 %.0f 天 · 桶 %d · 命中 %d · near-miss %d（门槛：覆盖率 %.0f%% / ≥3 号同稿）" % (
        args.days, len(groups), len(hits), len(near), C.MIN_COVERAGE * 100))
    print("")
    for c in cases[: args.limit]:
        mark = "★命中" if c["hit"] else "·near"
        print("%s %-8s %s  帖%-3d 号%-3d 连号覆盖 %-5.1f%% 同稿 %d号/%.0f%% 强度 %.2f" % (
            mark, c["topic"], time.strftime("%m-%d %H:%M", time.localtime(c["bucket_at"])),
            c["n_posts"], c["n_uids"], (c["coverage"] or 0) * 100,
            c["dup_accounts"] or 0, (c["dup_share"] or 0) * 100, c["strength"] or 0))
        if c["segments"]:
            print("      连号段：%s" % "、".join("%d~%d(%d个)" % tuple(s) for s in c["segments"][:3]))
        if c["dup_text"]:
            print("      同稿：%s" % c["dup_text"])
            print("      账号：%s" % "、".join(c["dup_names"]))
        print("      mid ：%s" % ",".join(c["mids"][:6]))

    if args.tsv:
        p = Path(args.tsv)
        if not p.is_absolute():
            p = ROOT / p
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("w", encoding="utf-8") as f:
            cols = ["标记(1投放/0正常)", "议题", "时间桶", "帖", "号", "连号覆盖",
                    "同稿号", "同稿占比", "命中原", "样本账号", "同稿正文", "mid"]
            f.write("\t".join(cols) + "\n")
            for c in cases:
                f.write("\t".join([
                    "", c["topic"],
                    time.strftime("%m-%d %H:%M", time.localtime(c["bucket_at"])),
                    str(c["n_posts"]), str(c["n_uids"]),
                    "%.0f%%" % ((c["coverage"] or 0) * 100),
                    str(c["dup_accounts"] or 0),
                    "%.0f%%" % ((c["dup_share"] or 0) * 100),
                    c["hit_by"] or ("near" if not c["hit"] else ""),
                    c["sample"], c["dup_text"], c["mids"][0] if c["mids"] else "",
                ]) + "\n")
        print("\n核验清单写入 %s（%d 条，最后一列填 1/0）" % (p, len(cases)))
    if args.dump:
        p = Path(args.dump)
        if not p.is_absolute():
            p = ROOT / p
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("w", encoding="utf-8") as f:
            for c in cases:
                f.write(json.dumps(c, ensure_ascii=False) + "\n")
        print("\n明细写入 %s（%d 条）" % (p, len(cases)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
