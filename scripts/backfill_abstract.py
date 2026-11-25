"""给库里所有帖回填 `abstract_score`（逐帖抽象度）。

## 为什么要回填

`monitor` 每轮只会回写**本轮检测到的帖**。存量帖（字段上线之前抓的）没有分数，
`mongo.sh abstract --posts` 和任何按抽象度筛选都会漏掉它们。

## 分数是什么

    abstract_score   模型（v6 roberta-large）输出的「是整活」概率，0~1
    abstract_hit     是否 ≥ 阈值（默认 0.20）
    abstract_kinds   命中的词表类型（有词表命中时才有，否则空）

**注意**：这里只用模型，不含词表/图形态加成 —— 加成在检测器的 `score()` 里，
回填时若也加上，单帖分数和议题级抽象率会对不上。

    python -m scripts.backfill_abstract --limit 3000
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src import abstract as A                       # noqa: E402
from src import abstract_model as AM                # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri   # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=5000)
    ap.add_argument("--batch", type=int, default=32)
    ap.add_argument("--only-missing", action="store_true", default=True)
    ap.add_argument("--refresh", action="store_true",
                    help="重算全部（口径改了以后要跑这个，比如改成只判自评）")
    a = ap.parse_args(argv)

    if not AM.available():
        print("模型不可用：%s" % AM.error())
        return 2
    db = MongoStore(default_uri(), default_db())
    q = {"text": {"$exists": True}}
    if a.only_missing and not a.refresh:
        q["abstract_score"] = {"$exists": False}
    rows = list(db.posts.find(q, {"mid": 1, "text": 1, "ocr_text": 1, "ocr_n": 1,
                                  "pic_num": 1, "img_kind": 1, "likes": 1,
                                  "abstract_override": 1}).limit(a.limit))
    print("待回填 %d 条（模型 %s · 阈值 %.2f）" % (len(rows), AM.MODEL_DIR.name, AM.THR))
    if not rows:
        print("都填过了。")
        return 0

    t0 = time.time()
    done = 0
    for i in range(0, len(rows), a.batch):
        chunk = rows[i:i + a.batch]
        texts = [A.own_text(r.get("text") or "") for r in chunk]
        probs = AM.predict(texts, contexts=A.neighbors(texts))
        # B 通道：截图 OCR 文字**单独**判（不拼进正文，拼了会分布偏移）
        ocrs = [(r.get("ocr_text") or "")[:300] if (r.get("ocr_n") or 0) >= A.OCR_MIN_CHARS
                else "" for r in chunk]
        # 注意：批推理对整批都会返回分数，空字符串也不例外。
        # 所以有 OCR 的帖才有 B 分，其余必须显式置 None ——
        # 否则会出现「没有 ocr_text 却有 ocr_score」的脏数据（实测 660 条）。
        bprobs = AM.predict(ocrs) if any(ocrs) else [None] * len(chunk)
        bprobs = [bp if ocrs[i] else None for i, bp in enumerate(bprobs)]
        from pymongo import UpdateOne
        ops = []
        for r, p, own, bp in zip(chunk, probs, texts, bprobs):
            # 和检测器同口径：词表 + OCR 出的截图文字 + 图形态加成
            m = A.score(own, pic_num=int(r.get("pic_num") or 0),
                        img_kind=str(r.get("img_kind") or ""),
                        ocr_text=str(r.get("ocr_text") or ""))
            # 人工改判优先：override 是用户一条条看过的，不能被模型覆盖
            if r.get("abstract_override") is not None:
                # 人工改判优先，但**B 通道分数照样要写** —— 否则会出现
                # 「有 OCR 却查不到 ocr_score」的空洞（实测 24 条）。
                ops.append(UpdateOne({"mid": r["mid"]},
                                     {"$set": {"abstract_score": round(float(p), 3),
                                               "ocr_score": (round(float(bp), 3)
                                                             if bp is not None else None),
                                               "abstract_hit": bool(r["abstract_override"]),
                                               "abstract_channel": "人工"}}))
                continue
            if len(own) < 6:
                # 纯转发/空自评：不判、不存分数（存 0 会被误读成「判了，不抽象」）
                ops.append(UpdateOne({"mid": r["mid"]},
                                     {"$unset": {"abstract_score": "",
                                                 "abstract_hit": "",
                                                 "abstract_kinds": ""}}))
                continue
            hit, chan = A.judge_channels(p, len(own), r.get("likes"),
                                         bp, r.get("ocr_n") or 0,
                                         r.get("ocr_text") or "")
            ops.append(UpdateOne({"mid": r["mid"]},
                                 {"$set": {"abstract_score": round(float(p), 3),
                                           "ocr_score": (round(float(bp), 3)
                                                         if bp is not None else None),
                                           "abstract_hit": hit,
                                           "abstract_channel": chan,
                                           "abstract_kinds": m.kinds if m.hit else []}}))
            done += 1
        if ops:
            db.posts.bulk_write(ops, ordered=False)
        if (i // a.batch) % 10 == 0:
            print("  %d/%d · %.0f s" % (done, len(rows), time.time() - t0))

    print("完成 %d 条 · 用时 %.0f s" % (done, time.time() - t0))
    left = db.posts.count_documents({"abstract_score": {"$exists": False}})
    hit = db.posts.count_documents({"abstract_hit": True})
    print("仍缺 %d 条 · 当前判抽象 %d 条 / 共 %d 条"
          % (left, hit, db.posts.estimated_document_count()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
