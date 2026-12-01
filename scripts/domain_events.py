"""域 → **具体的说法簇**（不是「域」本身）：把「金融」这种关键词桶拆成「一件事」。

## 为什么必须拆（2026-11-30 实测）

`域·金融` 一桶 216 帖，按 4-gram 说法聚出 **176 个簇，最大一簇 10 帖**，平均 1.2 帖。
对一个装着 176 件互不相干事情的桶算阵型/同稿/批次，算出来的任何数字都不指向
可复核的对象 —— 用户那句「这个金融又是指的什么」就是这个意思。

## 单元定义

- 域只做**筛子**（关键词命中）；
- 单元 = 域内的**说法簇**（`src/claims.py::cluster`，4-gram Jaccard ≥0.55）；
- 立为议题的门槛：**≥MIN_POSTS 帖 且 ≥MIN_UIDS 号**（默认 8 / 5）。不够格的簇不出卡；
- 议题名 = `域·金融·<簇代表文本前 12 字>`，卡的对象就是这一簇；
- 一个域一个簇都不够格 → **不出卡**，这本身是有意义的负结论。

## 判定

`SpamDetector.detail()` 只用来渲染「判断依据 / 批次证据」；**报警与否由统一总闸
`signals.gate()` 决定**（它会把「同稿 ∧ 低粉占比 <0.60」的通稿簇忽略掉）。
`verdict` 也按总闸生成，避免出现「结论写疑似投放、报警却写否」的自相矛盾。
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import claims as CL                                    # noqa: E402
from src import domain_topics as DT                            # noqa: E402
from src import signals as SK                                  # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri  # noqa: E402
from scripts.domain_spam import _post_docs, BATCH_WINDOW        # noqa: E402

MIN_POSTS = 8
MIN_UIDS = 5


def _members(c) -> list:
    for k in ("posts", "items", "idxs", "members"):
        v = c.get(k) if isinstance(c, dict) else getattr(c, k, None)
        if v:
            return list(v)
    return []


def _rep(c) -> str:
    for k in ("rep", "text", "sample"):
        v = c.get(k) if isinstance(c, dict) else getattr(c, k, None)
        if v:
            return str(v)
    return ""


def _docs_of(members, docs: list[dict]) -> list[dict]:
    """成员可能是下标（int）也可能是帖字典本身。"""
    out = []
    for m in members:
        if isinstance(m, dict):
            out.append(m)
        elif isinstance(m, int) and 0 <= m < len(docs):
            out.append(docs[m])
    return out


def clusters_of(domain: str, docs: list[dict], min_posts: int, min_uids: int) -> list[dict]:
    try:
        cs = CL.cluster(docs)
    except Exception as e:                                  # noqa: BLE001
        print("  %s 聚类失败 %s: %s" % (domain, type(e).__name__, e))
        return []
    out = []
    for c in cs:
        ds = _docs_of(_members(c), docs)
        uids = {str(d.get("uid")) for d in ds if d.get("uid")}
        if len(ds) < min_posts or len(uids) < min_uids:
            continue
        rep = " ".join(_rep(c).split())[:28]
        out.append({"docs": ds, "n": len(ds), "n_uids": len(uids), "rep": rep})
    out.sort(key=lambda x: -x["n"])
    return out


def scan(db, domains, hours: float, min_posts: int, min_uids: int, write: bool) -> list[dict]:
    from scripts.monitor import detect_all
    from src.detectors import SpamDetector

    det = SpamDetector()
    recs = []
    for dm in domains:
        docs = _post_docs(db, dm, hours)
        if not docs:
            print("%-4s 无候选帖" % dm)
            continue
        cls = clusters_of(dm, docs, min_posts, min_uids)
        print("%-4s 帖 %-4d → 够格簇 %d" % (dm, len(docs), len(cls)))
        for c in cls[:3]:
            name = "域·%s·%s" % (dm, c["rep"][:12])
            print("     [%2d 帖 / %2d 号] %s" % (c["n"], c["n_uids"], name))
            sig = SK.signals(c["docs"], skip_kinds=("新闻", "广告"))
            ok, why = SK.gate(sig)
            if not sig.get("n_posts"):
                # 全簇被 kind 过滤掉：这不是「样本不足」，是「这一簇本来就是新闻/广告」——
                # 新闻簇里 `dup_text` 必然命中（官媒发、媒体逐字转），按设计不判水军。
                why = "整簇都是新闻/广告帖，按设计不参与水军判定（剔完 0 条）"
            print("        %s %s" % ("过闸" if ok else "未过闸", why[:52]))
            if write:
                db.add_posts(c["docs"], topic=name, keywords=DT.keywords(dm))
                posts = db.posts_of(name, limit=BATCH_WINDOW) or c["docs"]
                pidx = {str(p.get("mid")): p for p in posts if p.get("mid")}
                dets = detect_all(db, [det], name, [p.get("text") or "" for p in posts], posts)
                rows_ = []
                for d in dets:
                    row = {"mid": d.mid, "topic": name, "module": d.module,
                           "score": float(d.score or 0.0),
                           "verdict": ("疑似协同投放" if ok else "痕迹很弱"),
                           "hit": bool(ok), "at": time.time()}
                    if d.detail:
                        detail = dict(d.detail)
                        detail["domain"] = dm
                        detail["cluster_rep"] = c["rep"]
                        detail["cluster_n"] = c["n"]
                        detail["gate"] = why
                        row["detail"] = detail
                    rows_.append(row)
                if rows_:
                    db.add_detections("spam", rows_, topic=name, posts=pidx)
            recs.append({"domain": dm, "topic": name, "n": c["n"], "n_uids": c["n_uids"],
                         "alarm": ok, "why": why})
    return recs


def main() -> int:
    ap = argparse.ArgumentParser(description="域 → 说法簇（每簇一个具体议题）")
    ap.add_argument("--domain", action="append", default=[])
    ap.add_argument("--hours", type=float, default=24.0)
    ap.add_argument("--min-posts", type=int, default=MIN_POSTS)
    ap.add_argument("--min-uids", type=int, default=MIN_UIDS)
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    db = MongoStore(default_uri(), default_db())
    recs = scan(db, a.domain or list(DT.DOMAINS), a.hours, a.min_posts, a.min_uids, a.write)
    print("够格簇 %d 个 · 过闸 %d %s" % (len(recs), sum(1 for r in recs if r["alarm"]),
                                    "（已写库）" if a.write else "（未写库）"))
    return 0 if recs else 1


if __name__ == "__main__":
    raise SystemExit(main())
