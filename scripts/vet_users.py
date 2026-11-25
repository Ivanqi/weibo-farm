"""候选账号主页核验（CLI）：把「像水军」的号判成 搬运矩阵 / 疑似水军 / 官方媒体 / 正常。

判据逻辑在 `src/vetting.py`，这里只做三件事：取 uid、调接口、打表。

用法：
    "$PY" -m scripts.vet_users 6573835617 6573835873
    "$PY" -m scripts.vet_users --from-buckets --min-posts 5 --limit 40
"""
from __future__ import annotations

import argparse
import collections
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.antiban import AccountStore  # noqa: E402
from src.client import WeiboClient  # noqa: E402
from src.config import load  # noqa: E402
from src.session import Session  # noqa: E402
from src import vetting as V  # noqa: E402


def _client() -> WeiboClient:
    cfg = load()
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies, "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()
    return WeiboClient(sess)


def _scan_buckets(a) -> int:
    """把全库 30 分钟桶过一遍 batch_signal，取候选号回源核验。

    只取「命中 + near-miss」两种桶的候选号（batch_uids 与 dup_groups 里的号），
    核验结果缓存在 data/vet/users.json —— 同一个号只问一次接口。
    """
    from src import cohort as C
    from src.mongo_store import MongoStore, default_db, default_uri

    st = MongoStore(default_uri(), default_db())
    rows = list(st.db["posts"].find(
        {}, {"_id": 0, "uid": 1, "name": 1, "topic": 1, "fetched_at": 1, "text": 1,
             "followers": 1, "verified_type": 1}))
    buckets: dict[tuple, list[dict]] = collections.defaultdict(list)
    for r in rows:
        t = float(r.get("fetched_at") or 0)
        if t:
            buckets[(r.get("topic"), int(t // 1800))].append(r)

    cache = V.load_cache()
    cand = []
    for k, v in buckets.items():
        if len(v) < a.min_posts:
            continue
        sig = C.batch_signal(v, min_posts=a.min_posts)
        if not (sig.get("hit") or sig.get("near")):
            continue
        uids = set(str(x) for x in (sig.get("batch_uids") or []))
        for g in (sig.get("dup_groups") or [])[:3]:
            uids.update(str(x) for x in (g.get("uids") or []))
        cand.append((k, len(v), sig, [u for u in uids if str(u).isdigit()]))
    cand.sort(key=lambda x: (-int(bool(x[2].get("hit"))), -len(x[3])))

    todo = []
    for _, _, _, uids in cand:
        for u in uids:
            if u not in cache and u not in todo:
                todo.append(u)
    print("候选桶 %d · 待核验号 %d（已缓存 %d）" % (len(cand), len(todo), len(cache)))

    c = None
    done = 0
    for uid in todo[: a.limit]:
        try:
            if c is None:
                c = _client()
            cache[uid] = V.vet(c.user_timeline, uid)
        except Exception as e:  # noqa: BLE001
            cache[uid] = {"uid": uid, "ok": False, "why": f"{type(e).__name__}: {e}"}
        done += 1
        time.sleep(V.THROTTLE_S)
    if done:
        V.save_cache(cache)

    kinds: dict[str, int] = {}
    lines = []
    for (topic, slot), n, sig, uids in cand:
        ks = collections.Counter()
        for u in uids:
            r = cache.get(u) or {}
            k = r.get("kind") if r.get("ok") else "unknown"
            ks[k] += 1
            kinds[k] = kinds.get(k, 0) + 1
        when = time.strftime("%m-%d %H:%M", time.localtime(slot * 1800))
        lines.append((topic, when, n, sig, ks))
    width = max([len(t) for t, *_ in lines] or [4]) + 2
    print("\n%-*s %-12s %4s %-11s %s" % (width, "议题", "桶", "帖", "本地判据", "主页核验"))
    for topic, when, n, sig, ks in lines[: a.limit]:
        by = sig.get("hit_by") or ("near" if sig.get("near") else "-")
        print("%-*s %-12s %4d %-11s %s"
              % (width, topic, when, n, by,
                 " ".join("%s×%d" % (k, v) for k, v in ks.most_common()) or "-"))
    print("\n号级汇总：", dict(kinds))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="候选账号主页核验")
    ap.add_argument("uids", nargs="*", help="要核验的 uid")
    ap.add_argument("--from-batch", metavar="JSONL", help="从 batch_variants/near_miss 的 jsonl 里取 uid")
    ap.add_argument("--from-buckets", action="store_true", help="扫描全库 30 分钟桶，取候选号逐个核验")
    ap.add_argument("--min-posts", type=int, default=5)
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    if a.from_buckets:
        return _scan_buckets(a)

    uids = list(a.uids)
    if a.from_batch:
        for line in Path(a.from_batch).read_text(encoding="utf-8").splitlines():
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            for key in ("batch_uids", "uids", "dup_accounts"):
                uids.extend(str(x) for x in (d.get(key) or []))
    seen, ordered = set(), []
    for u in uids:
        if str(u).isdigit() and u not in seen:
            seen.add(u)
            ordered.append(u)
    if not ordered:
        print("没有要核验的 uid")
        return 0

    cache = V.load_cache()
    out = []
    c = None
    for uid in ordered[: a.limit]:
        if uid in cache:
            r = cache[uid]
        else:
            if c is None:
                c = _client()
            r = V.vet(c.user_timeline, uid)
            cache[uid] = r
            time.sleep(V.THROTTLE_S)
        out.append(r)
        if not a.json:
            if not r.get("ok"):
                print("%-12s ✗ %s" % (uid, r["why"]))
            else:
                print("%-12s %-10s 粉 %-8s 微博 %-7s 间隔中位 %-6s %s"
                      % (uid, r["kind"], r["fans"], r["posts"], r["gap_median_s"],
                         (r.get("name") or "")[:12]))
    V.save_cache(cache)
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))

    bad = [r for r in out if r.get("ok") and r["kind"] != "normal"]
    print("\n核验 %d 个：搬运矩阵 %d · 官方媒体 %d · 疑似水军 %d · 正常 %d · 失败 %d"
          % (len(out), sum(1 for r in bad if r["kind"] == "media_bot"),
             sum(1 for r in bad if r["kind"] == "media"),
             sum(1 for r in bad if r["kind"] == "suspect"),
             sum(1 for r in out if r.get("ok") and r["kind"] == "normal"),
             sum(1 for r in out if not r.get("ok"))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
