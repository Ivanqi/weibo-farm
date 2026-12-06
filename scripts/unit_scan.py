"""把监测对象（watchwords 里的 unit）跑一遍判定并出卡 —— 零网络请求。

为什么需要这个脚本：`scripts/monitor.py` 每轮只跑 6 个议题（其中 2 个名额给
unit），16 个议题轮一圈要两三小时、52 个 unit 轮一圈要一整天。而"今天有没有
别的方向"这个问题等不起一整天。

它做的事跟 monitor 一轮完全同构（顺序也一致，见 docs/rules.md R4）：

    hot_posts 里该对象的近 N 小时帖 → add_posts(topic=对象) → posts_of(窗口)
      → detect_all → add_detections(topic=对象, module=spam)

然后调 `scripts.evidence` 出卡（也是读库，不发请求）。

用法：
    python -m scripts.unit_scan --limit 10              # 按 score 取前 10 个 unit
    python -m scripts.unit_scan --words 和平精英,恋与深空
    python -m scripts.unit_scan --limit 6 --no-card     # 只判定不出卡
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import time
from typing import Any

from src import safe, times as T, nums as NU
from src import watchwords as WW
from src.mongo_store import MongoStore, default_db, default_uri

HOURS = 24.0
MIN_POSTS = 3
BATCH_WINDOW = 400
MODULE = "spam"


def _rows_of(db, word: str, hours: float) -> list[dict]:
    """从 hot_posts 取该对象近 N 小时的帖，形状对齐 monitor 的 rows。"""
    cut = time.time() - hours * 3600.0
    q = {"ts": {"$gte": cut}, "text": {"$regex": word}}
    out: dict[str, dict] = {}
    for r in db.db["hot_posts"].find(q):
        mid = str(r.get("mid") or "")
        if not mid or mid in out:
            continue
        out[mid] = {
            "mid": mid,
            "uid": r.get("uid") or "",
            "name": r.get("name") or "",
            "text": r.get("text") or "",
            "when": r.get("when") or "",
            "when_ts": T.pub_ts(r),
            "followers": NU.to_int(r.get("followers"), None),
            "likes": r.get("likes") or 0,
            "comments": r.get("comments") or 0,
            "reposts": r.get("reposts") or 0,
            "pic_num": r.get("pic_num") or 0,
            "src": r.get("src") or "hot",
            "topic": word,
        }
    return list(out.values())


def scan_one(db: MongoStore, dets: list[Any], word: str, hours: float) -> dict:
    rows = _rows_of(db, word, hours)
    if len(rows) < MIN_POSTS:
        return {"word": word, "ok": False, "why": "近 %.0f 小时只有 %d 条（<%d）"
                                             % (hours, len(rows), MIN_POSTS)}
    # 第一性原理：判据主键是「号群 × 同稿/重复」，而对象是「词条」——
    # 词条下每个号只出现一次时，协同结构在这批数据里**不可能出现**。
    # 先验可判性，把这种对象挡在检测器之前（否则库里堆一堆空判定，还会出成卡）。
    from src.det_spam import judgeable
    _ok, _why = judgeable(rows)
    if not _ok:
        return {"word": word, "ok": False, "why": _why}
    added = db.add_posts(rows, topic=word, keywords=[word])
    posts = db.posts_of(word, limit=BATCH_WINDOW)
    pidx = {str(p.get("mid")): p for p in posts}
    texts = [p.get("text") or "" for p in posts]
    from scripts.monitor import detect_all

    got = detect_all(db, dets, word, texts, posts)
    rows_by_mod: dict[str, list[dict]] = {}
    for d in got:
        key = d.mid or ("__topic__%s" % d.topic if d.topic else "")
        if not key:
            continue
        row = {"mid": d.mid, "topic": word, "module": d.module,
               "score": d.score, "verdict": d.verdict,
               "hit": bool(d.hit), "at": time.time()}
        if d.detail:
            row["detail"] = d.detail
        rows_by_mod.setdefault(d.module, []).append(row)
    n_all = n_hit = 0
    for mod, rows_ in rows_by_mod.items():
        if mod != MODULE:
            continue
        a, b = db.add_detections(mod, rows_, topic=word, posts=pidx)
        n_all += a
        n_hit += b
    _v = next((r["verdict"] for r in rows_by_mod.get(MODULE, [])), "")
    return {"word": word, "ok": True, "rows": len(rows), "added": added,
            "posts": len(posts), "det": n_all, "hit": n_hit, "verdict": _v}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--words", default="")
    ap.add_argument("--hours", type=float, default=HOURS)
    ap.add_argument("--no-card", action="store_true")
    a = ap.parse_args()

    db = MongoStore(default_uri(), default_db())
    if a.words:
        words = [w.strip() for w in a.words.split(",") if w.strip()]
    else:
        words = [d["_id"] for d in WW.units(db, a.limit * 3)]
        # 近 24 小时没帖的对象会把名额浪费掉（哨点词刚进表、上一轮还没采到），
        # 所以多取两倍候选，边跑边补，直到凑够 limit 个真跑过的。
        words = words[: a.limit * 3]

    from src import detectors as D

    dets = D.build([MODULE])
    print("对象 %d 个 × 近 %.0f 小时 · 检测器 %s" % (len(words), a.hours, [d.name for d in dets]))
    done = []
    for w in words:
        try:
            r = scan_one(db, dets, w, a.hours)
        except Exception as e:                        # noqa: BLE001
            safe.skip("unit_scan", e)
            print("  %-12s 失败 %s: %s" % (w, type(e).__name__, e))
            continue
        if not r.get("ok"):
            print("  %-12s 跳过：%s" % (w, r.get("why")))
            continue
        print("  %-12s 帖 %3d · 新 %2d · 判定 %2d · 命中 %d"
              % (w, r["rows"], r["added"], r["det"], r["hit"]))
        v = str(r.get("verdict") or "")
        # 证据过期 = 这个议题在窗口内一条帖都没有（最近一条可能是一年前的）：
        # 它不是判定结果，是「我们没数据」。出卡只会把采样现状伪装成结论
        if (v.startswith("样本太薄") or v.startswith("剔除商业服务")
                or v.startswith("证据过期") or v == "没有可比对象"):
            print("  %-12s 不出卡：%s" % (w, v))
            continue
        done.append(w)

    if done and not a.no_card:
        for w in done:
            try:
                p = subprocess.run(
                    [sys.executable, "-m", "scripts.evidence", "--topic", w,
                     "--days", "1", "--module", MODULE],
                    capture_output=True, text=True, encoding="utf-8", timeout=300)
                tail = [ln for ln in (p.stdout or "").strip().splitlines() if ln.strip()][-1:]
                print("  卡 %-12s %s" % (w, tail[0] if tail else "（无输出）"))
            except Exception as e:                    # noqa: BLE001
                safe.skip("unit_scan.card", e)
                print("  卡 %-12s 失败 %s" % (w, type(e).__name__))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
