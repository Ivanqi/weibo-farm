"""多抓几个辟谣号：把事实库从 132 条断言抬上去

## 为什么抓这个

`scripts/auto_label.py --golden` 跑出召回 0% —— 微博搜索是相关推荐流，
`+辟谣` 不做布尔约束，这条路在微博上不存在。

唯一走得通的是 `scripts/pair_sources.py`：**辟谣帖是已知正例**，拿辟谣帖的正文
去找传谣帖，匹配靠 4-gram 重叠而不是靠搜索排序。它的上限就是辟谣帖数量 ——
`@止谣君` 一个号给了 1,846 条，事实库从 71 条抬到 132 条。

所以扩大它的办法是**多抓几个辟谣号**，不是提高搜索精度。

## 抓谁

`scripts/seed_piyao.py` 已经确认这 5 个是辟谣矩阵（`@微博辟谣` 的转发源）：

| uid | 号 | 性质 |
|---|---|---|
| 1866405545 | 微博辟谣 | 官方主号 |
| 7753228982 | 北京网络举报 | 地方网信 |
| 6525943125 | 全国网络辟谣 | 官方 |
| 7754806583 | 湖北网络辟谣 | 地方网信 |
| 8211679460 | 全国教育辟谣 | 垂类 |

加上已抓完的 `@止谣君`（1837234894，1,846 条）。

**这批号的形态和 `@止谣君` 不一样**：`@止谣君` 是「自己写长文辟谣」，
这 5 个大量是**转发别人的辟谣**（`retweeted_status` 带原文）。
两种都有用 —— 自写的给「辟谣话术」，转发的给「辟谣信息的扩散形态」。

## 输出

    data/debunkers/posts.jsonl    每条带 src_uid / src_name
    data/debunkers/done.json      断点续跑（uid -> 抓到的条数）

字段与 `data/zyj/posts.jsonl` 一致，多两个来源标记。这样 `pair_sources.py`
可以直接吃。

用法：
    python -m scripts.fetch_debunkers --pages 30
    python -m scripts.fetch_debunkers --pages 30 --only 1866405545
    python -m scripts.fetch_debunkers --status
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.antiban import AccountStore  # noqa: E402
from src.client import WeiboClient  # noqa: E402
from src.config import load  # noqa: E402
from src.negation import is_debunk, is_debunk_report, is_refute_post  # noqa: E402
from src.session import Session  # noqa: E402

SOURCES = {
    "1866405545": "微博辟谣",
    "7753228982": "北京网络举报",
    "6525943125": "全国网络辟谣",
    "7754806583": "湖北网络辟谣",
    "8211679460": "全国教育辟谣",
}

OUT_DIR = ROOT / "data" / "debunkers"
PARSE = ("%a %b %d %H:%M:%S %z %Y", "%Y-%m-%d %H:%M:%S")
RE_IMG_SIZE = re.compile(r"/(wap\d+|thumb\d+|orj\d+|mw\d+|thumbnail)/")


def ts_of(s) -> int:
    for fmt in PARSE:
        try:
            return int(dt.datetime.strptime(str(s), fmt).timestamp())
        except Exception:  # noqa: BLE001
            continue
    return 0


def pics_of(m: dict) -> list[str]:
    out = []
    for p in m.get("pics") or []:
        if isinstance(p, dict):
            u = (p.get("large") or {}).get("url") or p.get("url") or ""
        else:
            u = str(p)
        if u:
            out.append(RE_IMG_SIZE.sub("/large/", u))
    return out


def one_account(c: WeiboClient, uid: str, name: str, pages: int,
                log=print) -> list[dict]:
    seen: dict[str, dict] = {}
    t0 = time.time()
    for page in range(1, pages + 1):
        try:
            ms = c.user_timeline(uid, page=page)
        except Exception as e:  # noqa: BLE001
            log(f"  @{name} page{page} 失败 {type(e).__name__}: {e}")
            break
        if not ms:
            log(f"  @{name} page{page} 空，停")
            break
        new = 0
        for m in ms:
            mid = str(m.get("mid") or m.get("id") or "")
            if not mid or mid in seen:
                continue
            seen[mid] = m
            new += 1
        if page % 5 == 0 or new == 0:
            log(f"  @{name} page{page}: +{new} 累计 {len(seen)} "
                f"{time.time()-t0:.0f}s")
        if new == 0:
            break

    rows = []
    for mid, m in seen.items():
        text = c.strip_html(m.get("text") or "")
        rt = m.get("retweeted_status")
        r = None
        if isinstance(rt, dict):
            r = {
                "mid": str(rt.get("mid") or rt.get("id") or ""),
                "uid": str((rt.get("user") or {}).get("id") or ""),
                "name": (rt.get("user") or {}).get("screen_name") or "",
                "text": c.strip_html(rt.get("text") or ""),
                "pics": pics_of(rt),
            }
        rows.append({
            "mid": mid,
            "src_uid": uid, "src_name": name,
            "created_at": str(m.get("created_at") or ""),
            "ts": ts_of(m.get("created_at")),
            "text": text,
            "reposts": int(m.get("reposts_count") or 0),
            "comments": int(m.get("comments_count") or 0),
            "likes": int(m.get("attitudes_count") or 0),
            "pics": pics_of(m),
            "is_debunk": bool(is_debunk(text) or is_debunk_report(text)),
            "is_refute": bool(is_refute_post(text)),
            "retweeted": r,
        })
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="抓一批辟谣号")
    ap.add_argument("--pages", type=int, default=30)
    ap.add_argument("--only", default="", help="只抓某个 uid")
    ap.add_argument("--out", default=str(OUT_DIR))
    ap.add_argument("--status", action="store_true")
    args = ap.parse_args(argv)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    done_p = out / "done.json"
    done: dict[str, int] = {}
    if done_p.exists():
        done = json.loads(done_p.read_text(encoding="utf-8"))

    if args.status:
        print(f"{'uid':12} {'号':14} 已抓")
        for u, n in SOURCES.items():
            print(f"  {u:12} {n:14} {done.get(u, 0):,}")
        p = out / "posts.jsonl"
        if p.exists():
            n = sum(1 for _ in p.open(encoding="utf-8"))
            print(f"\n合计 {n:,} 条 → {p}")
        return 0

    cfg = load()
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    s = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                      "fingerprint": st.fingerprint})
    c = WeiboClient(s)

    todo = ({args.only: SOURCES.get(args.only, args.only)} if args.only
            else dict(SOURCES))
    p = out / "posts.jsonl"
    # 追加写：每个号抓完就落盘，中途断了不丢已抓的
    t0 = time.time()
    for uid, name in todo.items():
        print(f"\n=== @{name} ({uid}) ===")
        rows = one_account(c, uid, name, args.pages)
        if not rows:
            print(f"  @{name} 没抓到")
            continue
        with p.open("a", encoding="utf-8", newline="\n") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        done[uid] = done.get(uid, 0) + len(rows)
        done_p.write_text(json.dumps(done, ensure_ascii=False, indent=1),
                          encoding="utf-8")
        n_deb = sum(1 for r in rows if r["is_debunk"])
        n_ref = sum(1 for r in rows if r["is_refute"])
        n_rt = sum(1 for r in rows if r["retweeted"])
        span = ""
        ts = [r["ts"] for r in rows if r["ts"]]
        if ts:
            span = (f"{dt.datetime.fromtimestamp(min(ts)):%Y-%m-%d} → "
                    f"{dt.datetime.fromtimestamp(max(ts)):%Y-%m-%d}")
        print(f"  {len(rows):,} 条 · 辟谣 {n_deb} · 引用反驳 {n_ref} · "
              f"带转发源 {n_rt} · {span} · {time.time()-t0:.0f}s 累计")

    print(f"\n完成，{time.time()-t0:.0f} 秒 → {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
