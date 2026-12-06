"""以「内容簇」为观测单位跑协同判据（A 方案）。

为什么要有这个脚本
------------------
`spam` 判据的主键是「**一批号**在同一时间做同一件事」，可观测形态只有三种：
同一号发 ≥2 条 / ≥3 个号同稿骨架 / uid 连号。而 `unit_scan` 喂给它的是
「词条 W 近 168 小时里大家说了什么」—— 一个词条 ≈ 一群互不相干的人各说一句，
账号重复率天然接近 0，协同结构**不可能出现**（2026-12-06：71 张 spam 卡里
18 张写着「没有可比对象」，规模全是 4~19 帖 / 4~19 号）。

所以观测单位必须从「词条」换成「内容簇」：先在全库找**跨号同稿**，再问这簇
是不是协同。这样每张卡天然带着「谁在发同一段话」，不再靠词条内部碰运气。

用法
----
    python -m scripts.cluster_scan --hours 48 --min-uids 3 --show 20
    python -m scripts.cluster_scan --hours 48 --json data/panic/clusters.jsonl

口径（写进输出，避免又变成「空结果当结论」）
------------------------------------------
* 簇 = 骨架（去实体后的 5-gram）相同且 ≥`min_uids` 个不同号；
* `judgeable()` 先验：结构不存在就标「判不了」，不是「没有可比对象」；
* 只报「跨号同稿」这一种形态，连号段/号重复另由 `unit_scan` 负责。
"""
from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import safe  # noqa: E402
from src.cluster_kind import KIND_CN, classify as kind_of  # noqa: E402
from src.det_spam import judge, judgeable  # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri  # noqa: E402

HOURS = 48.0
MIN_UIDS = 3
MIN_CHARS = 12


def _rows(db: MongoStore, hours: float, cap: int = 60000) -> list[dict]:
    """跨议题取近期帖（协同不看议题边界，只看内容与号）。"""
    import time as _t

    cut = _t.time() - hours * 3600
    # posts 的时间字段是 when_ts（发布时间，秒）；不是 hot_posts 的 ts。
    q = {"when_ts": {"$gte": cut}}
    out, seen = [], set()
    for r in db.db["posts"].find(q).limit(cap):
        mid = str(r.get("mid") or "")
        if not mid or mid in seen:
            continue
        txt = (r.get("text") or "").strip()
        if len(txt) < MIN_CHARS:
            continue
        seen.add(mid)
        out.append({
            "mid": mid, "uid": str(r.get("uid") or ""), "name": r.get("name") or "",
            "text": txt, "topic": r.get("topic") or "", "when": r.get("when") or "",
            "followers": r.get("followers"), "likes": r.get("likes") or 0,
            "reposts": r.get("reposts") or 0, "src": r.get("src") or "",
        })
    return out


def clusters(rows: list[dict], min_uids: int = MIN_UIDS) -> list[dict]:
    """按骨架分组，只留「不同号数 ≥ min_uids」的组。"""
    from src.claims import cluster as _cluster

    try:
        cl = _cluster(rows)
    except Exception as e:                                  # noqa: BLE001
        safe.skip(__file__, e)
        print("聚类失败：%s" % e, file=sys.stderr)
        return []
    out = []
    for c in cl:
        # claims.cluster 返回 dict（键随版本变过：posts / rows 都出现过），两种都接。
        rs = c.get("posts") or c.get("rows") or []
        uids = {r.get("uid") for r in rs if r.get("uid")}
        if len(uids) < min_uids:
            continue
        out.append({"rows": rs, "n_posts": len(rs), "n_uids": len(uids),
                    "rep": (rs[0].get("text") or "")[:60] if rs else "",
                    "kind": kind_of(rs)[0], "kind_why": kind_of(rs)[1]})
    out.sort(key=lambda x: (-x["n_uids"], -x["n_posts"]))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=float, default=HOURS)
    ap.add_argument("--min-uids", type=int, default=MIN_UIDS)
    ap.add_argument("--show", type=int, default=15)
    ap.add_argument("--json", default="")
    a = ap.parse_args()

    db = MongoStore(default_uri(), default_db())
    rows = _rows(db, a.hours)
    print("样本 %d 条（近 %.0f 小时 · 跨议题 · 正文 ≥%d 字）" % (len(rows), a.hours, MIN_CHARS))
    if not rows:
        return 0

    cs = clusters(rows, a.min_uids)
    print("跨号同稿簇（≥%d 个不同号）：**%d 个**" % (a.min_uids, len(cs)))
    if not cs:
        print("口径：0 个簇 ≠ 没有水军 —— 它只说明「近 %.0f 小时没有同一段话被 ≥%d 个号发」"
              % (a.hours, a.min_uids))
        return 0

    ok_n = 0
    out = []
    print("\n#   号   帖   可判   判定                     骨架")
    for i, c in enumerate(cs[: a.show], 1):
        # 口径随单位变：词条单位靠「账号重复」才可判；簇单位**本身就是**「多号同稿」，
        # 再要求账号重复等于把唯一的结构证据当噪声（第一版就在这里判成「判不了」）。
        ok = c["n_uids"] >= a.min_uids
        why = "多号同稿簇（%d 号）" % c["n_uids"] if ok else "号数不足"
        kind, kind_why = kind_of(c["rows"])
        v = judge(c["rows"], unit="cluster") if ok else None
        verdict = getattr(v, "verdict", None) or "判不了（%s）" % why
        if ok:
            ok_n += 1
        print("%-3d %-4d %-4d %-6s %-24s %s" % (
            i, c["n_uids"], c["n_posts"], "是" if ok else "否", verdict[:24],
            (c["rep"] or "").replace("\n", " ")[:36]))
        out.append({
            "n_uids": c["n_uids"], "n_posts": c["n_posts"], "judgeable": ok,
            "why": why, "verdict": verdict, "rep": c["rep"],
            "uids": sorted({r["uid"] for r in c["rows"] if r["uid"]})[:20],
            "topics": sorted({r["topic"] for r in c["rows"] if r["topic"]})[:6],
        })

    print("\n可判 %d / %d 个簇（其余是「结构不足以判」，不是「干净」）" % (ok_n, len(cs[: a.show])))
    if a.json:
        p = Path(a.json)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in out), encoding="utf-8")
        print("→ %s" % p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
