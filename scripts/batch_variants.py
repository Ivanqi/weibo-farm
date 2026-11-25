#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""批次判据的三套门槛并排跑，看「降门槛」到底多抓到什么。

背景：near-miss 台账（`scripts/near_miss.py`）在 7 天语料里给出 1 命中 + 13 near，
其中 9 条的形态是「2 个低粉号发同一份稿」——正好被现在的 `min_uids=3` 挡在门外。
问题不是噪声，而是**同一个现象的小规模版本**。所以要比三套规则：

    R3  现状：≥3 个低粉号同稿                （跨号同稿）
    R2g 全局降到 2：≥2 个低粉号同稿
    R2c 只在「连号也成立」时才降到 2：≥2 号同稿 **且** 连号覆盖 ≥10%

为什么第三种可能是对的：买号是号段买的、任务稿是一份发的。
两个号同稿可能是「同一个人换号转」，也可能是「转载同一篇」；
但如果这两个号还连号，那两件事同时用巧合解释就不成立了。

用法：
    python -u -m scripts.batch_variants --days 7
    python -u -m scripts.batch_variants --days 7 --show 20 --dump data/near_miss/variants.jsonl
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


def _evidence(rows: list[dict]) -> dict:
    """一次算出所有规则都要用的原始证据（避免重复做 5-gram 与连号扫描）。"""
    r = C.batch_signal(rows)
    segs = r.get("segments") or []
    return {
        "n_posts": r.get("n_posts"),
        "n_uids": r.get("n_uids"),
        "coverage": r.get("coverage") or 0.0,
        "n_seg": sum(s[2] for s in segs),
        "max_seg": max([s[2] for s in segs], default=0),
        "dup_accounts": r.get("dup_accounts") or 0,
        "dup_share": r.get("dup_share") or 0.0,
        "dup_groups": r.get("dup_groups") or [],
        "batch_names": r.get("batch_names") or [],
    }


def rules(e: dict) -> dict[str, bool]:
    n_posts = e["n_posts"] or 0
    seg_ok = n_posts >= C.MIN_POSTS and e["max_seg"] >= 3 and e["coverage"] >= C.MIN_COVERAGE
    dup3 = n_posts >= C.MIN_POSTS and e["dup_accounts"] >= 3 and e["dup_share"] >= 0.10
    dup2 = n_posts >= C.MIN_POSTS and e["dup_accounts"] >= 2 and e["dup_share"] >= 0.10
    return {
        "R3": bool(seg_ok or dup3),
        "R2g": bool(seg_ok or dup2),
        "R2c": bool(seg_ok or (dup2 and e["coverage"] >= 0.10)),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=7)
    ap.add_argument("--bucket", type=int, default=30)
    ap.add_argument("--show", type=int, default=15)
    ap.add_argument("--dump", default="")
    args = ap.parse_args()

    st = MongoStore(default_uri(), default_db())
    rows = st.posts_of("", limit=0) if False else list(
        st.db["posts"].find({"fetched_at": {"$gte": time.time() - args.days * 86400}}, {"_id": 0}))
    groups: dict[tuple[str, int], list[dict]] = collections.defaultdict(list)
    for p in rows:
        try:
            ts = float(p.get("fetched_at") or 0)
        except (TypeError, ValueError):
            continue
        if ts > 0:
            groups[(p.get("topic") or "?", int(ts // (args.bucket * 60)))].append(p)

    out: list[dict] = []
    for (topic, b), ps in sorted(groups.items()):
        if len(ps) < 5:
            continue
        e = _evidence(ps)
        r = rules(e)
        if not any(r.values()):
            continue
        out.append(dict(e, topic=topic, bucket_at=b * args.bucket * 60, **{
            "hit_" + k: v for k, v in r.items()}))

    n = {k: sum(1 for c in out if c["hit_" + k]) for k in ("R3", "R2g", "R2c")}
    print("窗口 %.0f 天 · 桶 %d · 命中：R3(≥3号同稿) %d · R2g(≥2号全局) %d · R2c(≥2号且连号≥10%%) %d" % (
        args.days, len(groups), n["R3"], n["R2g"], n["R2c"]))
    print("")
    only2 = [c for c in out if c["hit_R2g"] and not c["hit_R3"]]
    print("降门槛新增（R2g 比 R3 多出的 %d 条，其中连号也成立的有 %d 条）" % (
        len(only2), sum(1 for c in only2 if c["coverage"] >= 0.10)))
    for c in only2[: args.show]:
        g = (c["dup_groups"] or [{}])[0]
        print("  %-8s %s 帖%-3d 号%-3d 连号 %.1f%%(最长%d) 同稿 %d号/%.0f%% %s" % (
            c["topic"], time.strftime("%m-%d %H:%M", time.localtime(c["bucket_at"])),
            c["n_posts"], c["n_uids"], c["coverage"] * 100, c["max_seg"],
            c["dup_accounts"], c["dup_share"] * 100,
            "〔连号+同稿〕" if c["coverage"] >= 0.10 else "〔仅同稿〕"))
        if g.get("text"):
            print("      %s" % g["text"][:56])
            print("      %s" % "、".join(g.get("names") or []))

    if args.dump:
        p = Path(args.dump)
        if not p.is_absolute():
            p = ROOT / p
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("w", encoding="utf-8") as f:
            for c in out:
                f.write(json.dumps(c, ensure_ascii=False) + "\n")
        print("\n明细写入 %s（%d 条）" % (p, len(out)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
