"""给截图类配图做 OCR，把图里的文字取出来。

## 为什么截图值得 OCR，而梗图不值得

实测 51 条带图帖里 **44 条是截图**（CLIP 判，置信度 0.94~1.00）。截图 = 别的平台的
**文字**被拍下来：评论、聊天记录、通报、公告。这些字正是判据要看的：
靶子、预设、断言、反讽，全都能直接在文字上算。

梗图不一样：梗在构图里，OCR 只能捞到几个拟声词。

所以策略是：**截图走 OCR，梗图继续靠 CLIP 标签**。

## 存哪

`posts.ocr_text`（前 300 字）+ `posts.ocr_n`（字数）。
只用前 300 字：判据看的是「这条帖在说什么」，不是逐字引用。

    python -m scripts.ocr_shots --limit 60
    python -m scripts.ocr_shots --dry
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from src.endpoints import E

from src import ocr                                          # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri   # noqa: E402

MAX_CHARS = 300


def _fetch(url: str, timeout: int = 15) -> bytes | None:
    import requests

    for u in (url, url.replace("/bmiddle/", "/large/")):
        try:
            r = requests.get(u, timeout=timeout, headers={
                "User-Agent": "Mozilla/5.0",
                "Referer": (E.base.m + '/'),     # 微博图床不带 referer 会 403
            })
            if r.status_code == 200 and r.content:
                return r.content
        except Exception:                        # noqa: BLE001
            continue
    return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=100)
    ap.add_argument("--kinds", default="截图,梗图", help="要对哪些图形态做 OCR")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args(argv)

    if not ocr.available():
        print("OCR 引擎不可用（rapidocr-onnxruntime 没装）")
        return 2
    kinds = [k.strip() for k in a.kinds.split(",") if k.strip()]
    db = MongoStore(default_uri(), default_db())
    q = {"img_kind": {"$in": kinds}, "pics.0": {"$exists": True},
         "ocr_text": {"$exists": False}}
    todo = list(db.posts.find(q, {"mid": 1, "pics": 1, "text": 1, "img_kind": 1})
                .limit(a.limit))
    print("待 OCR：%d 条（图形态 %s）" % (len(todo), "/".join(kinds)))
    if a.dry:
        for p in todo[:5]:
            print("   %s [%s] %s" % (p.get("mid"), p.get("img_kind"),
                                     (p.get("text") or "")[:30]))
        return 0

    t0 = time.time()
    ok = empty = 0
    for i, p in enumerate(todo, 1):
        blob = _fetch((p.get("pics") or [""])[0])
        if not blob:
            continue
        try:
            page = ocr.image_text(blob)
            body = (page.text or "").strip()
        except Exception:                        # noqa: BLE001
            continue
        db.posts.update_one({"mid": p["mid"]},
                            {"$set": {"ocr_text": body[:MAX_CHARS],
                                      "ocr_n": len(body)}})
        if body:
            ok += 1
            if ok <= 3:
                print("   %s → %s" % (p["mid"], body[:60].replace("\n", " ")))
        else:
            empty += 1
        if i % 10 == 0:
            print("  %d/%d · 有字 %d · 空 %d · %.0f s"
                  % (i, len(todo), ok, empty, time.time() - t0))
    print("完成：%d 条有字 · %d 条没 OCR 出字 · 用时 %.0f s"
          % (ok, empty, time.time() - t0))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
