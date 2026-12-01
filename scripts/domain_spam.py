"""七域 → 采集循环：把「域·金融」当成真议题喂进 monitor 那套管线。

## 上一版错在哪（2026-11-30 事故，别再犯）

第一版我在外面手搓 `detail` 再 `add_detections`，卡上只剩「（无）」和「规模 0 帖 / 0 号」。
根因不是渲染坏了，是**没走采集循环**：

- `detect_all` 对 `batch` 类检测器取的是 `db.posts_of(topic)`（库里的历史窗口），
  不是我手里那批 `hot_posts` 行 → 窗口是空的，什么都算不上；
- 卡上「判断依据 / 批次证据 / 账号画像」全部由 `Verdict.detail()` 与 `posts` 索引驱动，
  行形状不对就整段消失，还不报错。

所以这一版按 monitor 的真实顺序做四步（一步都不能少）：

1. `add_posts(rows, topic, keywords)` → 帖子进 `monitor.posts` 并打 `topic_rel`；
2. `posts = posts_of(topic, limit=BATCH_WINDOW)` → 和 monitor 一样的跨帖窗口；
3. `detect_all(db, [SpamDetector()], topic, texts, posts)` → 拿完整 `Detection`；
4. `add_detections("spam", rows_, topic, posts=pidx)` → 正文与 mid 一起进明细。

## 口径

- 帖子来源：`hot_posts` 近 `--hours` 内正文命中该域关键词（`src/domain_topics.py`）；
- 只跑 spam 判据（buzz/claim 走各自链路，不在这里）；
- **零新增网络请求**（只读已采数据）—— 域的广度来自「已采的 13 万行」，不是再抓一遍。
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import domain_topics as DT                            # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri  # noqa: E402
from src.nums import to_int                                    # noqa: E402
from src import times as T                                     # noqa: E402

BATCH_WINDOW = 400      # 与 `scripts/monitor.py::BATCH_WINDOW` 同量级


def _post_docs(db, domain: str, hours: float, limit: int = 800) -> list[dict]:
    """把 `hot_posts` 的行翻译成 `add_posts` 吃得下的帖字典。"""
    kws = DT.keywords(domain)
    if not kws:
        return []
    cut = time.time() - hours * 3600
    q = {"ts": {"$gte": cut}, "text": {"$regex": "|".join(kws)}}
    cur = db.client["monitor"]["hot_posts"].find(
        q, {"_id": 0, "mid": 1, "uid": 1, "name": 1, "text": 1, "followers": 1, "likes": 1,
            "reposts": 1, "comments": 1, "ts": 1, "pic_num": 1, "src": 1,
            "when": 1, "when_ts": 1})
    out, seen = [], set()
    for r in cur.limit(limit * 2):
        mid = str(r.get("mid") or "")
        if not mid or mid in seen:
            continue
        txt = (r.get("text") or "").strip()
        if len(txt) < 8:
            continue
        seen.add(mid)
        at = float(r.get("ts") or 0.0)
        # 2026-12-01 修：原来写 `"when": "", "when_ts": at` —— 把**抓取时间**当成了发布
        # 时间，于是域线入库的 2,189 条全都没有真实发布时间（首发时序/齐发全错）。
        pub = T.pub_ts(r)
        out.append({
            "mid": mid, "uid": str(r.get("uid") or ""), "name": r.get("name") or "",
            "text": txt, "when": r.get("when") or "", "when_ts": pub or at, "at": at,
            "likes": to_int(r.get("likes")), "reposts": to_int(r.get("reposts")),
            "comments": to_int(r.get("comments")),
            "followers": to_int(r.get("followers")),
            "pic_num": to_int(r.get("pic_num")), "source": r.get("src") or "hot",
        })
    out.sort(key=lambda p: -(p.get("likes") or 0))
    return out[:limit]


def scan(db, domains, hours: float, write: bool) -> list[dict]:
    from src import signals as SK
    from scripts.monitor import detect_all
    from src.detectors import SpamDetector

    det = SpamDetector()
    recs = []
    for dm in domains:
        topic = DT.topic_of(dm)
        docs = _post_docs(db, dm, hours)
        if not docs:
            print("%-4s 无候选帖" % dm)
            continue
        if write:
            db.add_posts(docs, topic=topic, keywords=DT.keywords(dm))
        posts = db.posts_of(topic, limit=BATCH_WINDOW) if write else docs
        pidx = {str(p.get("mid")): p for p in posts if p.get("mid")}
        texts = [p.get("text") or "" for p in posts]
        dets = detect_all(db, [det], topic, texts, posts)
        # 报警用**统一总闸**（`signals.gate`），不是 `judge().hit`。
        # 域是宽窗口里的一堆帖（科技 331 / 商业 400），`judge()` 的 `dup_text`
        # 在这里几乎必然命中 —— 实测 7 个域 7 个报警，那是尺子不合手，不是 7 起水军。
        # `gate()` 会按「同稿 ∧ 转它的多是低粉号」把通稿簇忽略掉（见 src/signals.py）。
        sig = SK.signals(posts, skip_kinds=("新闻", "广告"))
        ok, why = SK.gate(sig)
        rows_ = []
        for d in dets:
            row = {"mid": d.mid, "topic": topic, "module": d.module,
                   "score": float(d.score or 0.0), "verdict": d.verdict,
                   "hit": bool(ok), "at": time.time()}
            if d.detail:
                detail = dict(d.detail)
                detail["domain"] = dm
                detail["hours"] = hours
                row["detail"] = detail
            rows_.append(row)
        if write and rows_:
            db.add_detections("spam", rows_, topic=topic, posts=pidx)
        head = rows_[0] if rows_ else {}
        recs.append({"topic": topic, "domain": dm, "n_posts": len(posts),
                     "alarm": bool(ok), "why": why,
                     "verdict": head.get("verdict") or ""})
        print("%-4s 帖 %-4d %s %s" % (dm, len(posts), "过闸" if ok else "未过闸", why[:40]))
    return recs


def main() -> int:
    ap = argparse.ArgumentParser(description="七域 → 采集循环（走 add_posts/detect_all/add_detections）")
    ap.add_argument("--domain", action="append", default=[])
    ap.add_argument("--hours", type=float, default=24.0)
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    db = MongoStore(default_uri(), default_db())
    recs = scan(db, a.domain or list(DT.DOMAINS), a.hours, a.write)
    print("域 %d 个 · 报警 %d" % (len(recs), sum(1 for r in recs if r["alarm"])))
    return 0 if recs else 1


if __name__ == "__main__":
    raise SystemExit(main())
