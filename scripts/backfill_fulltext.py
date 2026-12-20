"""回填长帖全文：把 `...全文` 的截断版换成完整正文。

## 为什么只能一条一个请求

搜索接口对长帖只给前一段（末尾带「...全文」）。全文在
`statuses/show` 的 `longText.longTextContent` 里 —— 这是**单帖接口**，
所以要逐条取。3,786 条帖里 484 条是长帖，按 0.4 qps 大约 20 分钟。

## 存哪

    text      去 HTML 的纯文本（判据读这个）
    text_raw  原文 HTML（溯源用）
    text_truncated  取到全文就清掉；取不到保留，等下次再补

    python -m scripts.backfill_fulltext --limit 100      # 先补 100 条看看
    python -m scripts.backfill_fulltext                  # 全量
    python -m scripts.backfill_fulltext --dry             # 只看有多少要补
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
from src.mongo_store import MongoStore, default_db, default_uri, plain_text   # noqa: E402
from src.session import Session                            # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="0 = 全部")
    ap.add_argument("--sleep", type=float, default=2.0)
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    db = MongoStore(default_uri(), default_db())
    q = {"$or": [{"text_truncated": True}, {"text": {"$regex": "全文$"}}]}
    rows = list(db.posts.find(q, {"mid": 1, "text": 1}).limit(a.limit or 0))
    print("待补全文 %d 条" % len(rows))
    if a.dry or not rows:
        for r in rows[:5]:
            print("   %s  %s" % (r["mid"], (r.get("text") or "")[-30:]))
        return 0

    cfg = load()
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()

    ok = fail = 0
    t0 = time.time()
    for i, r in enumerate(rows, 1):
        mid = str(r["mid"])
        try:
            d = sess.get_json((E.base.m + '/api/statuses/show?id=%s') % mid) or {}
        except Exception:                              # noqa: BLE001
            fail += 1
            time.sleep(a.sleep)
            continue
        raw = (d.get("longText") or {}).get("longTextContent") or d.get("text") or ""
        full = plain_text(raw)
        if not full or len(full) <= len(r.get("text") or ""):
            fail += 1
            time.sleep(a.sleep)
            continue
        db.posts.update_one({"mid": mid}, {"$set": {"text": full, "text_raw": raw,
                                                    "text_truncated": False}})
        ok += 1
        if i % 25 == 0:
            print("  %d/%d · 补上 %d · 失败 %d · %.0f s"
                  % (i, len(rows), ok, fail, time.time() - t0))
        time.sleep(a.sleep)

    print("完成：补上 %d · 失败 %d · 用时 %.0f s" % (ok, fail, time.time() - t0))
    left = db.posts.count_documents(q)
    print("仍标记截断 %d 条" % left)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
