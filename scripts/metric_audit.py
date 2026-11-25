"""连号度量审计：旧度量（≥2 段、无最小分母）vs 新度量（≥3 段、唯一号 ≥8）。

背景（2026-11-25）：
`uid_clusters()` 原来返回「≥2 的段」，`cluster_coverage()` 直接拿它算占比 ——
于是 **一个只有 2 个唯一号的桶，覆盖率恒为 1.00**。议题线不咬人（20 个号的桶里
一对相邻号只值 0.10），但热词桶经常只有 2~8 个号，那个 1.00 会直接判「命中」。

这个脚本只做**只读重算**，不写库：把同一批桶分别按两套度量算一遍，
报出（a）有多少桶会翻转、（b）库里现有的 batch 结论哪些站不住。

    python -m scripts.metric_audit --days 7
    python -m scripts.metric_audit --hot --days 1
"""

from __future__ import annotations

import argparse
import collections
import time
from typing import Iterable

from src import cohort as C
from src.mongo_store import MongoStore, default_db, default_uri

BUCKET_S = 1800
MIN_POSTS = 8


def _old_cov(uids: list[int]) -> float:
    """旧口径：段长 ≥2、不看分母。"""
    segs = C.uid_clusters(uids, C.UID_GAP, 2)
    total = len({int(u) for u in uids if u})
    if not total:
        return 0.0
    return sum(len(g) for g in segs) / total


def _new_cov(uids: list[int]) -> float:
    cov, _ = C.cluster_coverage(uids)
    return cov


def _buckets(rows: Iterable[dict], key: str) -> dict[tuple, list[dict]]:
    out: dict[tuple, list[dict]] = collections.defaultdict(list)
    for r in rows:
        t = float(r.get("fetched_at") or 0)
        if t <= 0:
            continue
        out[(r.get(key) or "?", int(t // BUCKET_S))].append(r)
    return {k: v for k, v in out.items() if len(v) >= MIN_POSTS}


def audit_topic(db, days: float) -> dict:
    since = time.time() - days * 86400
    rows = list(db["posts"].find(
        {"fetched_at": {"$gte": since}},
        {"_id": 0, "uid": 1, "topic": 1, "fetched_at": 1}))
    bs = _buckets(rows, "topic")
    flip_down, flip_up, old_hits, new_hits = [], [], 0, 0
    for (topic, b), ps in sorted(bs.items()):
        uids = [int(p["uid"]) for p in ps if str(p.get("uid", "")).isdigit()]
        o, n = _old_cov(uids), _new_cov(uids)
        oh, nh = o >= C.MIN_COVERAGE, n >= C.MIN_COVERAGE
        old_hits += oh
        new_hits += nh
        if oh and not nh:
            flip_down.append((topic, b, len(ps), len(set(uids)), o, n))
        elif nh and not oh:
            flip_up.append((topic, b, len(ps), len(set(uids)), o, n))
    return {"n_buckets": len(bs), "old_hits": old_hits, "new_hits": new_hits,
            "down": flip_down, "up": flip_up}


def audit_hot(db, days: float) -> dict:
    """热榜素材：必须先按 (word, mid) 去重 —— 同一批帖每 5 分钟被采一次。"""
    since = time.time() - days * 86400
    rows = list(db["hot_posts"].find(
        {"ts": {"$gte": since}},
        {"_id": 0, "word": 1, "mid": 1, "uid": 1, "ts": 1}))
    seen, dedup = set(), []
    for r in rows:
        k = (r.get("word"), r.get("mid"))
        if k in seen:
            continue
        seen.add(k)
        dedup.append({"word": r.get("word"), "uid": r.get("uid"),
                      "fetched_at": r.get("ts")})
    bs = _buckets(dedup, "word")
    old_hits = new_hits = 0
    bad_small = 0
    top = []
    for (word, b), ps in bs.items():
        uids = [int(p["uid"]) for p in ps if str(p.get("uid", "")).isdigit()]
        nu = len(set(uids))
        o, n = _old_cov(uids), _new_cov(uids)
        old_hits += o >= C.MIN_COVERAGE
        new_hits += n >= C.MIN_COVERAGE
        if o >= C.MIN_COVERAGE and nu < 8:
            bad_small += 1
        if n >= C.MIN_COVERAGE:
            top.append((n, word, b, len(ps), nu))
    top.sort(reverse=True)
    return {"rows": len(rows), "dedup": len(dedup), "n_buckets": len(bs),
            "old_hits": old_hits, "new_hits": new_hits,
            "old_hits_small_bucket": bad_small, "top": top[:10]}


def _fmt(res: dict) -> str:
    lines = [f"桶 {res['n_buckets']} 个（≥{MIN_POSTS} 帖）· "
             f"旧口径命中 {res['old_hits']} · 新口径命中 {res['new_hits']}"]
    if res["down"]:
        lines.append(f"旧命中→新不命中 {len(res['down'])} 个（前 8）：")
        for topic, b, n, nu, o, nv in res["down"][:8]:
            lines.append("  %-6s %s  帖 %2d / 号 %2d  覆盖 %.2f → %.2f" % (
                topic, time.strftime("%m-%d %H:%M", time.localtime(b * BUCKET_S)), n, nu, o, nv))
    if res["up"]:
        lines.append(f"新命中→旧不命中 {len(res['up'])} 个（不该出现）")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=7)
    ap.add_argument("--hot", action="store_true", help="审计热榜素材（先去重）")
    a = ap.parse_args()
    db = MongoStore(default_uri(), default_db()).db
    if a.hot:
        r = audit_hot(db, a.days)
        print(f"热榜素材：行 {r['rows']} → 按 (word,mid) 去重后 {r['dedup']}"
              f"（重复率 {100 * (1 - r['dedup'] / max(1, r['rows'])):.1f}%）")
        print(f"桶 {r['n_buckets']} 个 · 旧口径命中 {r['old_hits']} · 新口径命中 {r['new_hits']}")
        print(f"其中「命中但唯一号 <8」的桶 {r['old_hits_small_bucket']} 个"
              f"（这些就是 2 个号刷出 1.00 的那批）")
        for cov, word, b, n, nu in r["top"]:
            print("  %.2f  %-28s %s  帖 %2d 号 %2d" % (
                cov, word[:26], time.strftime("%m-%d %H:%M", time.localtime(b * BUCKET_S)), n, nu))
        return 0
    print(_fmt(audit_topic(db, a.days)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
