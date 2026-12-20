"""回填存量帖的多媒体字段（`pic_num` / `has_video`）。

## 为什么只回填短帖

媒体信号只对「正文很短 + 配图」的梗图帖有意义（`src/abstract.py` 里
`len(t) < 20 and (pic_num or has_video)`）。全量回填 2,292 条要 1.5 小时，
而真正受影响的只有 573 条短帖 —— 按「短 → 长」排序，跑到多少算多少。

## 为什么用 `statuses/show` 而不是搜索接口

搜索接口返回的 `pic_num` / `page_info` 有时缺失（转发链那条路径尤其），
`statuses/show` 是单帖的权威视图。代价是每帖一次请求，所以限速 + 断点续跑。

    python -m scripts.backfill_media --limit 573
    python -m scripts.backfill_media --limit 100 --dry   # 只看前 5 条长什么样
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from src.endpoints import E

from src.antiban import AccountStore                       # noqa: E402
from src.config import load                                # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri   # noqa: E402
from src.session import Session                            # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=600)
    ap.add_argument("--min-chars", type=int, default=20)
    ap.add_argument("--sleep", type=float, default=2.2)
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--hints", action="store_true",
                    help="只补「正文里提到图」的帖（p1/p2/图1/配图…）——"
                         "这类帖 pic_num 字段可能缺失，但确实有图")
    ap.add_argument("--missing-pics", action="store_true",
                    help="只补 pic_num>=1 但 pics 为空的帖（图 URL 没拿到）")
    ap.add_argument("--marked", action="store_true",
                    help="只补带「查看图片/分享图片」标记的帖（正文不用短）")
    a = ap.parse_args(argv)

    cfg = load()
    store = AccountStore(cfg.path(cfg.get("storage.accounts_file")))
    st = store.active()[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()
    db = MongoStore(default_uri(), default_db())

    # 两类候选：
    #   1) 短帖 —— 正文少、信息全在图里
    #   2) 带「查看图片/分享图片」标记的帖 —— **不管正文多长**。
    #      这个标记是微博的图片占位符，说明搜索接口没给 pic_num（常见于转发链），
    #      只能靠 statuses/show 再问一次。漏掉它就会出现「正文写着查看图片，
    #      但库里 pic_num=0、没有 OCR」的情况（真实发生过：mid 5306746664912943）。
    # 正文里的「图指代」：p1/p2、图1/图2、配图、上图、下图、有图
    HINT = "(p[1-9]|P[1-9]|图[1-9]|配图|上图|下图|有图|图片)"
    if a.hints:
        q = {"pics.0": {"$exists": False}, "text": {"$regex": HINT}}
    elif a.missing_pics:
        q = {"pic_num": {"$gte": 1}, "pics.0": {"$exists": False}}
    else:
        q = {"$or": [{"pic_num": {"$exists": False}}, {"pics": {"$exists": False}}]}
    cand = []
    for p in db.posts.find(q, {"mid": 1, "text": 1, "topic": 1, "pics": 1}):
        t = (p.get("text") or "").strip()
        marked = ("查看图片" in t) or ("分享图片" in t)
        if a.hints or a.missing_pics:
            cand.append(p)
        elif a.marked:
            if marked and not (p.get("pics") or []):
                cand.append(p)
        elif len(t) < a.min_chars or marked:
            cand.append(p)
        if len(cand) >= a.limit:
            break
    print("待回填 %d 条（短帖 + 带图标记帖）" % len(cand))
    if a.dry:
        for p in cand[:5]:
            print("   %s  %s" % (p.get("mid"), (p.get("text") or "")[:40]))
        return 0

    ok = fail = 0
    t0 = time.time()
    for i, p in enumerate(cand, 1):
        mid = str(p.get("mid"))
        try:
            d = sess.get_json((E.base.m + '/api/statuses/show?id=%s') % mid) or {}
        except Exception as e:                            # noqa: BLE001
            fail += 1
            if fail <= 3:
                print("   %s 失败 %s: %s" % (mid, type(e).__name__, str(e)[:50]))
            time.sleep(a.sleep)
            continue
        if not isinstance(d, dict) or not d.get("idstr"):
            fail += 1
            time.sleep(a.sleep)
            continue
        pic = int(d.get("pic_num") or len(d.get("pics") or []) or 0)
        page = d.get("page_info") or {}
        video = bool(page.get("type") == "video" or page.get("media_info"))
        from scripts.monitor import _pic_urls
        db.posts.update_one({"mid": mid},
                            {"$set": {"pic_num": pic, "has_video": video,
                                      "pics": _pic_urls(d)}})
        ok += 1
        if i % 50 == 0:
            print("  %d/%d · 已写 %d · 失败 %d · %.0f s"
                  % (i, len(cand), ok, fail, time.time() - t0))
        time.sleep(a.sleep)
    print("完成：写 %d · 失败 %d · 用时 %.0f s" % (ok, fail, time.time() - t0))
    left = db.posts.count_documents({"pic_num": {"$exists": False}})
    print("仍缺媒体字段 %d 条（可以再跑一次续上）" % left)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
