"""实测「观测深度」—— 一条热门帖，我们到底能看到多少个转发者。

## 这个问题为什么反复出现

`repostTimeline` 每页给 20 条转发事件。之前用 12.8 万转的帖子抓 10 页得到 59~89 个
转发者（**0.05%**），据此判断「单帖判水军」在观测上不可能实现。

但那个数字是**按 `pages` 参数估的**，没有一条一条数过。这一版直接数：

    for pages in (1, 5, 10, 20):
        抓 pages 页 → 收了多少条 / 去重多少 uid / 占 reposts_count 多少 / 花几秒

## 顺带回答两个附带问题

1. **页数增加时会不会翻到重复的人**（微博的转发列表不保证稳定分页）
2. **每页到底给几条**（20 是官方文档写的，实测可能不同）

## 用法

    python -m scripts.probe_depth_now --top 3 --pages 1,5,10,20
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.client import WeiboClient  # noqa: E402
from src.config import load  # noqa: E402
from src.antiban import AccountStore  # noqa: E402
from src.session import Session  # noqa: E402
from src import spread as S  # noqa: E402

CORPUS = ROOT / "data" / "corpus" / "posts.jsonl"


def top_posts(n: int) -> list[dict]:
    rows: list[dict] = []
    if not CORPUS.exists():
        return rows
    for line in CORPUS.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            o = json.loads(line)
        except Exception:
            continue
        if o.get("reposts"):
            rows.append(o)
    rows.sort(key=lambda o: -int(o.get("reposts") or 0))
    seen: set[str] = set()
    out: list[dict] = []
    for o in rows:
        mid = o.get("mid")
        if mid and mid not in seen:
            seen.add(mid)
            out.append(o)
        if len(out) >= n:
            break
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=3)
    ap.add_argument("--pages", default="1,5,10,20")
    args = ap.parse_args()

    cfg = load()
    store = AccountStore(cfg.path(cfg.get("storage.accounts_file")))
    acc = store.active()[0]
    sess = Session(cfg, {"uid": acc.uid, "cookies": acc.cookies,
                         "fingerprint": acc.fingerprint})
    client = WeiboClient(sess)

    steps = [int(x) for x in args.pages.split(",") if x.strip()]
    posts = top_posts(args.top)
    print(f"取转发量最高的 {len(posts)} 条，页数档位 {steps}\n")

    for o in posts:
        mid = o["mid"]
        total = int(o.get("reposts") or 0)
        print(f"=== {o.get('text', '')[:44].replace(chr(10), ' ')}" )
        print(f"    mid {mid}  官方转发数 {total:,}")

        done = 0
        prev_uids: set[str] = set()
        for want in steps:
            add = want - done
            if add <= 0:
                continue
            t0 = time.time()
            ev = S.fetch(client, mid, pages=add, pace=0.45, log=lambda *a: None)
            dt = time.time() - t0
            done = want
            uids = {e.uid for e in ev if e.uid}
            new = uids - prev_uids
            cover = len(uids) / total * 100 if total else 0
            dup = len(ev) - len(uids)
            print(f"    {want:>3} 页  事件 {len(ev):>6,}  唯一 uid {len(uids):>6,}  "
                  f"（新增 {len(new):>5,}，重复 {dup:>5,}）  "
                  f"覆盖 {cover:.3f}%  {dt:5.1f}s  {dt / max(add,1):.2f}s/页")
            prev_uids = uids
        print()

    # Session 没有 save() —— cookie 回写由 AccountStore 负责，这里不用管


if __name__ == "__main__":
    main()
