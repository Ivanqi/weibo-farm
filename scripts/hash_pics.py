"""给帖子里的图算感知哈希（dHash），用来发现「同一张图被重新上传」。

## 为什么需要

`evidence_other --reuse` 原来只比**图片 URL** 完全相同。水军换号重发一张图时
会重新上传，URL 必然不同（`wx1.sinaimg.cn/...` 每次是新文件名），
所以「同图复用」永远是 0 组。要比的是**像素内容**，不是地址。

dHash：缩到 9×8 灰度、逐行比较相邻像素（左边比右边亮记 1），得 64 位。
两张图汉明距离 ≤4 视为同一张（实测同一图不同压缩/水印在 0~3）。

## 用法

    python -u -m scripts.hash_pics --days 8 --limit 300
    python -u -m scripts.hash_pics --days 8 --limit 2000 --write
    python -u -m scripts.hash_pics --stats          # 只看已有多少哈希

落 `monitor.pics`：`{url, h, w, hh, ok, at}`，url 唯一（重算时跳过）。
"""
from __future__ import annotations

import argparse
import io
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.endpoints import E
os.environ.setdefault("WF_LANE", "other")

import requests                                            # noqa: E402
from PIL import Image                                      # noqa: E402

from src.mongo_store import MongoStore, default_db, default_uri   # noqa: E402
from src.imgmatch import dhash                                     # noqa: E402

UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
      "AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148")


def fetch_hash(url: str, timeout: float = 8.0, ocr: bool = False) -> dict:
    try:
        # 新浪图床对无 Referer 的请求直接 403（实测 120/120 全失败）
        r = requests.get(url, timeout=timeout, headers={"User-Agent": UA, "Referer": (E.base.m + '/')})
        r.raise_for_status()
        img = Image.open(io.BytesIO(r.content))
        w, h = img.size
        if w < 32 or h < 32:
            return {"ok": False, "why": f"太小 {w}x{h}"}
        out = {"ok": True, "h": f"{dhash(img):016x}", "w": w, "hh": h,
               "bytes": len(r.content)}
        if ocr:
            # 第二级指纹：OCR 文本 4-gram 草图。
            # dHash 抗不了裁剪/加框/再截图（实测 16~40 位差），文字能（包含率 0.54~0.97）。
            from src import imgmatch as IM
            sketch, n_chars = IM.sketch_of_image(r.content)
            out["txt"] = sketch
            out["txt_len"] = n_chars
        return out
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "why": f"{type(e).__name__}: {e}"[:120]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=8.0)
    ap.add_argument("--limit", type=int, default=300)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--stats", action="store_true")
    ap.add_argument("--ocr", action="store_true",
                    help="同时算 OCR 文本指纹（慢，约 3~4 秒/张；抓「截图再截图」必需）")
    ap.add_argument("--ocr-only", action="store_true",
                    help="只给已有哈希但缺文本指纹的图补 OCR")
    args = ap.parse_args(argv)

    store = MongoStore(default_uri(), default_db())
    db = store.db
    coll = db["pics"]

    if args.stats:
        n = coll.count_documents({})
        ok = coll.count_documents({"ok": True})
        print(f"monitor.pics · 共 {n} 张 · 成功 {ok} · 失败 {n - ok}")
        return 0

    since = time.time() - args.days * 86400
    urls: list[str] = []
    seen: set[str] = set()
    for r in db["posts"].find({"fetched_at": {"$gte": since}, "pics": {"$exists": True}},
                              {"_id": 0, "pics": 1}):
        for u in (r.get("pics") or []):
            if isinstance(u, str) and u not in seen:
                seen.add(u)
                urls.append(u)
    have = {d["url"] for d in coll.find({"url": {"$in": urls}}, {"_id": 0, "url": 1})}
    if args.ocr_only:
        # 也补「有 txt 但为空」的（头一批 8 张就是这么写进去的空壳）
        missing = {d["url"] for d in coll.find(
            {"url": {"$in": urls}, "ok": True,
             "$or": [{"txt": {"$exists": False}}, {"txt_len": 0}]},
            {"_id": 0, "url": 1})}
        todo = [u for u in urls if u in have and u in missing][: args.limit]
    else:
        todo = [u for u in urls if u not in have][: args.limit]

    print(f"窗口 {args.days:.0f} 天 · 图 {len(urls)} 张 · 已有哈希 {len(have)} · 本轮 {len(todo)}")
    ok = bad = 0
    t0 = time.time()
    for i, u in enumerate(todo, 1):
        res = fetch_hash(u, ocr=args.ocr or args.ocr_only)
        doc = {"url": u, "at": time.time(), **res}
        if res.get("ok"):
            ok += 1
        else:
            bad += 1
        if args.write:
            coll.update_one({"url": u}, {"$set": doc}, upsert=True)
        if i % 25 == 0:
            print(f"   {i}/{len(todo)} · ok {ok} · 失败 {bad} · {time.time() - t0:.0f}s")
    print(f"完成 · 成功 {ok} · 失败 {bad} · {time.time() - t0:.0f}s"
          + ("" if args.write else "（未写库，加 --write）"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
