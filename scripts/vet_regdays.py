#!/usr/bin/env python
"""批次注册：同一个 30 分钟窗口里，出现 ≥3 个「注册日期相同」的号。

为什么单独一条判据
------------------
「号会被换」这件事让所有基于复用的判据（共转簇、跨帖号）都失效，但换号的人
**没法换掉注册记录**。2026-11-25 实测：三个连号号（6573835617 / 6573835873 /
6573837753）注册时间分别是 2018-06-14 的 14:20:20、14:21:07、14:27:06，
同属地河南、公司栏目都填了机构名 —— 这是批次注册的直接证据，比「低粉新号」
硬得多（这三个号其实有 10~19 万粉、5.5~6.4 万帖，用「新号」根本套不上）。

数据来源
--------
`weibo.com/ajax/profile/detail?uid=` 的 `created_at` / `ip_location` / `company`。
不需要 PC 扫码：把采集号的移动端 cookie 按 `domain=.weibo.com` 设进去即可。
结果缓存在 `data/vet/users.json`，这个脚本只补缓存里没有的号（有预算上限）。

用法
----
    "$PY" -u -m scripts.vet_regdays --days 2 --min-posts 8
    "$PY" -u -m scripts.vet_regdays --days 2 --write      # 出证据卡
    "$PY" -u -m scripts.vet_regdays --topic 彩礼 --days 3 --budget 40
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from src.endpoints import E

from src import vetting as V                                  # noqa: E402
from src.evidence import Card                                 # noqa: E402
from src.mongo_store import MongoStore, as_db, default_db, default_uri  # noqa: E402

BUCKET_S = 1800            # 30 分钟一格
MIN_DAYS = 3               # 同一注册日至少几个号才算批次
THROTTLE = 1.2


def _pc_get_json():
    """把采集号 cookie 挂到 .weibo.com 域上，返回 get_json 闭包（不需要 PC 扫码）。"""
    import requests

    from src.antiban import AccountStore
    from src.config import load

    cfg = load()
    st = AccountStore(Path(cfg["storage"]["accounts_file"]))
    ck = {}
    for _uid, acc in st.accounts.items():
        c = getattr(acc, "cookies", None) or {}
        if c.get("SUB"):
            ck = dict(c)
            break
    if not ck:
        return None
    s = requests.Session()
    s.headers.update({"User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                                     "AppleWebKit/537.36 (KHTML, like Gecko) "
                                     "Chrome/122.0 Safari/537.36"),
                      "Referer": (E.base.w + '/')})
    for k, v in ck.items():
        s.cookies.set(k, v, domain=".weibo.com")

    def _gj(url: str) -> dict:
        try:
            r = s.get(url, timeout=20)
            return r.json() if (r.text or "").lstrip().startswith("{") else {}
        except Exception:                                  # noqa: BLE001
            return {}

    return _gj


def buckets(db, days: float, min_posts: int, topic: str = "") -> list[dict]:
    """(议题, 30 分钟桶) 的账号清单，只留够帖的桶。"""
    since = time.time() - days * 86400
    q: dict = {"fetched_at": {"$gte": since}}
    if topic:
        q["topic"] = topic
    rows = list(as_db(db)["posts"].find(
        q, {"_id": 0, "topic": 1, "uid": 1, "name": 1, "fetched_at": 1, "mid": 1,
            "text": 1, "when": 1, "followers": 1, "verified_type": 1}))
    g: dict[tuple, dict] = {}
    for r in rows:
        t = float(r.get("fetched_at") or 0)
        if t <= 0 or not r.get("uid"):
            continue
        k = (r.get("topic"), int(t // BUCKET_S))
        b = g.setdefault(k, {"topic": r.get("topic"), "at": k[1] * BUCKET_S,
                             "uids": {}, "n": 0, "rows": []})
        b["n"] += 1
        b["uids"].setdefault(str(r["uid"]), r.get("name") or "")
        b["rows"].append(r)
    out = []
    for k, b in g.items():
        if len(b["uids"]) >= min_posts:
            out.append(b)
    out.sort(key=lambda x: -len(x["uids"]))
    return out


def _prior(b: dict) -> float:
    """这个桶「先核」的优先级：本地已有痕迹（同稿 / 连号）越高越先核。

    只按桶大小排序会把预算全花在热闹但正常的桶上——实测核完 389 个号，
    真正那批同一天注册的号所在的桶（彩礼 11-21 15:00，20 帖）一次都没轮到。
    """
    from src import cohort as C

    try:
        sig = C.batch_signal(b.get("rows") or [], min_posts=4)
    except Exception:                                  # noqa: BLE001
        return 0.0
    score = 0.0
    if sig.get("hit"):
        score += 10
    if sig.get("near"):
        score += 5
    score += 3 * float(sig.get("coverage") or 0)
    score += 2 * len(sig.get("dup_groups") or [])
    return score


def scan(db, days: float, min_posts: int, topic: str, cache: dict,
         get_json, fetch, budget: int) -> list[dict]:
    """逐桶找「同注册日 ≥3 个号」。缓存命中的不花请求。"""
    got_used = 0
    hits = []
    # 先补「未知最多」的桶：核验很贵（1.2 秒/号），把预算花在最可能出批次的桶上。
    # 全部桶按 n_posts 排会一直重扫已经核完的大桶（实测 239 个号里同一个桶反复排队）。
    todo = buckets(db, days, min_posts, topic)
    todo.sort(key=lambda b: (-_prior(b),
                             -sum(1 for u in b["uids"] if not (cache.get(u) or {}).get("reg_day"))))
    for b in todo:
        need = [u for u in b["uids"] if not (cache.get(u) or {}).get("reg_day")]
        if need:
            if got_used >= budget:
                b["skipped"] = True
            for uid in need[:max(0, budget - got_used)]:
                det = V.profile_detail(get_json, uid) if get_json else {}
                v = cache.get(uid) or {}
                if det.get("reg_day"):
                    v.update({k: det[k] for k in
                              ("reg_day", "created_at", "ip", "company", "age_months") if det.get(k)})
                    v.setdefault("uid", uid)
                    v.setdefault("name", b["uids"].get(uid) or "")
                    cache[uid] = v
                got_used += 1
                time.sleep(THROTTLE)
        days_of: dict[str, list[str]] = {}
        for uid, name in b["uids"].items():
            d = (cache.get(uid) or {}).get("reg_day")
            if d:
                days_of.setdefault(d, []).append(uid)
        best = max(days_of.items(), key=lambda kv: len(kv[1]), default=("", []))
        if len(best[1]) < MIN_DAYS:
            continue
        uids = best[1]
        hits.append({
            "topic": b["topic"], "at": b["at"], "n_posts": b["n"],
            "n_uids": len(b["uids"]), "day": best[0], "n_same": len(uids),
            "uids": uids,
            "names": [(cache.get(u) or {}).get("name") or b["uids"].get(u) or u for u in uids],
            "ips": sorted({(cache.get(u) or {}).get("ip") for u in uids
                           if (cache.get(u) or {}).get("ip")}),
            "companies": sorted({(cache.get(u) or {}).get("company") for u in uids
                                 if (cache.get(u) or {}).get("company")}),
        })
    return hits


def render(hits: list[dict], days: float) -> tuple[str, str, str]:
    """(结论键, 规模, 正文 Markdown)。"""
    if not hits:
        return ("none", "0 组",
                "## 这一轮看的是什么\n\n"
                "近 %g 天每个 30 分钟桶里的发帖账号，逐个去 `profile/detail` 读注册日，"
                "找「同一天注册、同一窗口在说话」的批次。\n\n"
                "## 结果\n\n没找到同注册日 ≥%d 个号的桶。\n\n"
                "## 这张卡证明不了什么\n\n"
                "读不到注册日的号（缓存里没有）会让批次漏掉；同一天注册也可能是同一次"
                "活动真实拉来的新人。\n" % (days, MIN_DAYS))
    hits = sorted(hits, key=lambda h: (-h["n_same"], -h["n_posts"]))
    top = hits[0]
    lines = ["## 这一轮看的是什么", "",
             "近 %g 天每个 30 分钟桶里的发帖账号，逐个读注册日（`profile/detail` 的 "
             "`created_at`），找「同一天注册、同一窗口在说话」的批次。" % days, "",
             "## 找到的批次", "",
             "| 议题 | 时间窗 | 帖 | 号 | 同注册日 | 号数 | 属地 | 公司栏目 |",
             "|---|---|---|---|---|---|---|---|"]
    for h in hits[:8]:
        lines.append("| %s | %s | %d | %d | **%s** | %d | %s | %s |" % (
            h["topic"], time.strftime("%m-%d %H:%M", time.localtime(h["at"])),
            h["n_posts"], h["n_uids"], h["day"], h["n_same"],
            "/".join(h["ips"]) or "-", "/".join(h["companies"]) or "-"))
    lines += ["", "## 最硬的一组", "",
              "`%s` · %s · %d 个号注册于 %s：" % (
                  top["topic"], time.strftime("%m-%d %H:%M", time.localtime(top["at"])),
                  top["n_same"], top["day"]), ""]
    for u, n in zip(top["uids"], top["names"]):
        lines.append(('- %s（`%s`）→ ' + E.base.m + '/u/%s') % (n, u, u))
    lines += ["", "## 你可以自己复核", "",
              "1. 点开上面任一主页，看「加入微博」的日期与属地；",
              "2. 看这几条帖是不是同一分钟前后发的（同一个桶）；",
              "3. `bash mongo.sh report <mid>` 看该帖的判定与原文。", "",
              "## 这张卡证明不了什么", "",
              "- 同一天注册可以是同一次活动真实拉来的新人，所以只报「同一天 + 同一窗口在说话」；",
              "- 读不到注册日的号会让批次漏掉（缓存里没有 = 还没核对过，不等于正常）；",
              "- 属地是账号当前自报的 IP 属地，不是注册地。"]
    return ("reg", "%d 号 · %s" % (top["n_same"], top["day"]), "\n".join(lines))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="批次注册判据（同一天注册的号在同一窗口说话）")
    ap.add_argument("--days", type=float, default=2.0)
    ap.add_argument("--min-posts", type=int, default=8)
    ap.add_argument("--topic", default="")
    ap.add_argument("--budget", type=int, default=60, help="本轮最多核验多少号")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--no-vet", action="store_true", help="只用缓存，不发请求")
    a = ap.parse_args(argv)

    store = MongoStore(default_uri(), default_db())
    db = store.db
    cache = V.load_cache()
    get_json = None if a.no_vet else _pc_get_json()
    hits = scan(db, a.days, a.min_posts, a.topic, cache, get_json, None, a.budget)
    V.save_cache(cache)
    print("批次注册：%d 组（核过 %d 个号，缓存共 %d）"
          % (len(hits), len(cache), len(cache)))
    for h in sorted(hits, key=lambda x: -x["n_same"])[:6]:
        print("  %-8s %s 帖%3d 号%3d 同注册日 %s × %d  属地 %s"
              % (h["topic"], time.strftime("%m-%d %H:%M", time.localtime(h["at"])),
                 h["n_posts"], h["n_uids"], h["day"], h["n_same"],
                 "/".join(h["ips"]) or "-"))
    if a.write:
        key, scale, body = render(hits, a.days)
        c = PL.raw("reg", "批次注册", body, key, scale)
        p = c.write(db, [])
        print("  → %s" % p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
