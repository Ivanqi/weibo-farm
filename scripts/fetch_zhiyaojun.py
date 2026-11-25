"""抓 `@止谣君`（uid 1837234894）的辟谣时间线，做成「传谣 → 辟谣」配对数据集。

为什么是他：用户给的那条链（`@汪有` 说 `@伊利达雷之怒` 因境外言论被禁言，
读者核对发现外网原帖是 6 月份的新闻）原文就出自他的 11-08 20:45 那条（转 150 / 图 9）。
他是「职业辟谣者」——2.6 万条微博、30.4 万粉、2010 年注册、阳光信用极好。

这份数据能回答三个之前答不了的问题：

    ① 辟谣帖里引用的「原话」是什么样的？（现在 `detail_sync` 只比同批帖之间的重叠）
    ② 辟谣帖配的图，和传谣帖配的图是同一张吗？（`MediaStore` 一直没有真实配对）
    ③ 辟谣用的否定词，和 `negation.WEAK_NEG` 那 40 个词差多少？

输出：
    data/zyj/posts.jsonl     每条：mid / created_at / ts / text / reposts / comments /
                             likes / pics / is_debunk / retweeted{mid,uid,name,text,pics}
    data/zyj/media.jsonl     每张图：mid / url / phash / w / h / aspect_ok

用法：
    python -m scripts.fetch_zhiyaojun --pages 60
    python -m scripts.fetch_zhiyaojun --pages 60 --no-media
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.antiban import AccountStore  # noqa: E402
from src.client import WeiboClient  # noqa: E402
from src.config import load  # noqa: E402
from src.negation import is_debunk, is_debunk_report  # noqa: E402
from src.session import Session  # noqa: E402

UID = "1837234894"
PARSE = ("%a %b %d %H:%M:%S %z %Y", "%Y-%m-%d %H:%M:%S")


def _ts(s) -> int:
    import datetime as dt
    for fmt in PARSE:
        try:
            return int(dt.datetime.strptime(str(s), fmt).timestamp())
        except Exception:  # noqa: BLE001
            continue
    return 0


def _pics(m: dict) -> list[str]:
    """图源在 `pics` 数组里，不在 text 里。统一成 /large/。"""
    import re
    out = []
    for p in m.get("pics") or []:
        if isinstance(p, dict):
            u = (p.get("large") or {}).get("url") or p.get("url") or ""
        else:
            u = str(p)
        if u:
            u = re.sub(r"/(wap\d+|thumb\d+|orj\d+|mw\d+|thumbnail)/", "/large/", u)
            out.append(u)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--uid", default=UID)
    ap.add_argument("--pages", type=int, default=40)
    ap.add_argument("--out", default="data/zyj")
    ap.add_argument("--no-media", action="store_true")
    ap.add_argument("--max-images", type=int, default=400)
    args = ap.parse_args()

    cfg = load()
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    s = Session(cfg, {"uid": st.uid, "cookies": st.cookies, "fingerprint": st.fingerprint})
    c = WeiboClient(s)
    out = cfg.path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    seen: dict[str, dict] = {}
    t0 = time.time()
    for page in range(1, args.pages + 1):
        try:
            ms = c.user_timeline(args.uid, page=page)
        except Exception as e:  # noqa: BLE001
            print(f"  page {page} 失败：{type(e).__name__}: {e}")
            continue
        if not ms:
            print(f"  page {page} 空，停")
            break
        new = 0
        for m in ms:
            mid = str(m.get("mid") or m.get("id") or "")
            if not mid or mid in seen:
                continue
            seen[mid] = m
            new += 1
        print(f"  page {page}: +{new} 累计 {len(seen)}  {time.time()-t0:.0f}s", flush=True)
        if new == 0:
            break

    rows = []
    n_debunk = 0
    for mid, m in seen.items():
        text = c.strip_html(m.get("text") or "")
        deb = is_debunk(text) or is_debunk_report(text)
        if deb:
            n_debunk += 1
        rt = m.get("retweeted_status")
        r = None
        if isinstance(rt, dict):
            r = {
                "mid": str(rt.get("mid") or rt.get("id") or ""),
                "uid": str((rt.get("user") or {}).get("id") or ""),
                "name": (rt.get("user") or {}).get("screen_name") or "",
                "text": c.strip_html(rt.get("text") or ""),
                "pics": _pics(rt),
            }
        rows.append({
            "mid": mid,
            "created_at": str(m.get("created_at") or ""),
            "ts": _ts(m.get("created_at")),
            "text": text,
            "reposts": int(m.get("reposts_count") or 0),
            "comments": int(m.get("comments_count") or 0),
            "likes": int(m.get("attitudes_count") or 0),
            "pics": _pics(m),
            "is_debunk": deb,
            "retweeted": r,
        })

    rows.sort(key=lambda x: -x["ts"])
    p1 = out / "posts.jsonl"
    with p1.open("w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"\n帖 {len(rows):,} · 辟谣 {n_debunk:,} "
          f"({n_debunk/max(len(rows),1)*100:.1f}%) · 带转发源 "
          f"{sum(1 for r in rows if r['retweeted']):,} → {p1}")

    if args.no_media:
        return 0

    # ---- 图片：只抓有图的，pHash 落库
    from src import media as M
    refs = []
    for r in rows:
        for i, u in enumerate(r["pics"][:4]):
            refs.append((r["mid"], u))
        if r["retweeted"]:
            for u in r["retweeted"]["pics"][:2]:
                refs.append((r["retweeted"]["mid"], u))
    print(f"\n图任务 {len(refs):,}（上限 {args.max_images}）")
    p2 = out / "media.jsonl"
    n_ok = 0
    with p2.open("w", encoding="utf-8", newline="\n") as f:
        for i, (mid, url) in enumerate(refs[:args.max_images], 1):
            ref = M.fetch_one(s, url)
            if ref.phash:
                n_ok += 1
                f.write(json.dumps({
                    "mid": mid, "url": url, "phash": ref.phash,
                    "w": ref.width, "h": ref.height,
                    "aspect_ok": ref.aspect_ok, "edited": bool(ref.edited),
                }, ensure_ascii=False) + "\n")
            if i % 50 == 0:
                print(f"  {i}/{min(len(refs), args.max_images)} ok {n_ok}  "
                      f"{time.time()-t0:.0f}s", flush=True)
            time.sleep(0.6)
    print(f"\n图 {n_ok:,}/{min(len(refs), args.max_images):,} 算出 pHash → {p2}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
