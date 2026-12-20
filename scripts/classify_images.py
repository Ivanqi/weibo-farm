"""给带图的帖打「图形态」标签：梗图 / 截图 / 照片 / 其他（Chinese-CLIP 零样本）。

    python -m scripts.classify_images            # 给库里缺 img_kind 的带图帖补标签
    python -m scripts.classify_images --limit 50

## 为什么单独一个脚本，不塞进检测循环

一张图要下载 + 前向（~1 s，含下载）。每轮检测都跑一遍既浪费又拖慢。
图形态是**帖的属性**，不随检测轮次变化 —— 算一次写进 `posts.img_kind` 就够了。

## 为什么先补图片 URL

`statuses/show` 只给 `pic_ids`（没有 pics 数组），要自己拼图床地址；
搜索结果里才有 `pics[].large.url`。`scripts.monitor._pic_urls()` 两种都处理。
本脚本对「有 pic_num 但没 pics」的帖会自动用 show 补一次。
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from src.endpoints import E

from src import clip as C                                    # noqa: E402
from src.antiban import AccountStore                         # noqa: E402
from src.config import load                                  # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri   # noqa: E402
from src.session import Session                              # noqa: E402
from scripts.monitor import _pic_urls                        # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=200)
    ap.add_argument("--fetch-pics", action="store_true",
                    help="对缺 pics 的帖先用 statuses/show 补 URL")
    a = ap.parse_args(argv)

    if not C.available():
        print("CLIP 不可用（缺 torch / transformers / ChineseCLIP）")
        return 2
    db = MongoStore(default_uri(), default_db())
    q = {"pic_num": {"$gte": 1}, "img_kind": {"$exists": False}}
    todo = list(db.posts.find(q, {"mid": 1, "pics": 1, "text": 1, "topic": 1})
                .limit(a.limit))
    print("待判图形态：%d 条" % len(todo))

    sess = None
    if a.fetch_pics and any(not (p.get("pics") or []) for p in todo):
        cfg = load()
        st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
        sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                             "fingerprint": st.fingerprint})
        sess.ensure_m_weibo()

    t0 = time.time()
    done = 0
    for i, p in enumerate(todo, 1):
        pics = p.get("pics") or []
        if not pics and sess is not None:
            try:
                d = sess.get_json((E.base.m + '/api/statuses/show?id=%s')
                                  % p["mid"]) or {}
                pics = _pic_urls(d)
                if pics:
                    db.posts.update_one({"mid": p["mid"]}, {"$set": {"pics": pics}})
            except Exception:                     # noqa: BLE001
                pass
        if not pics:
            continue
        r = C.classify_post(pics)
        db.posts.update_one({"mid": p["mid"]},
                            {"$set": {"img_kind": r["kind"], "img_sim": r["sim"]}})
        done += 1
        if done % 10 == 0:
            print("  %d/%d · 已标 %d · %.0f s" % (i, len(todo), done, time.time() - t0))
    C.save_cache()
    left = db.posts.count_documents(q)
    print("完成：标 %d 条 · 用时 %.0f s · 仍缺 %d 条" % (done, time.time() - t0, left))
    from collections import Counter
    kinds = Counter(d.get("img_kind") for d in
                    db.posts.find({"img_kind": {"$exists": True}}, {"img_kind": 1}))
    print("图形态分布：", dict(kinds))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
