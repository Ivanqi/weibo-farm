"""定向捞「抽象/乐子人」语料：用正例词当种子搜，专门补正例。

## 为什么不用 monitor 的议题管道

`monitor.py` 抓来的帖都挂在**议题**下（女权主义/打拳/…），而且会写 `obs`、
`rounds`、`posts.topic` —— 为了补训练语料去做这些，等于污染议题统计。

这个脚本只做一件事：按种子词搜帖 → 写 `article/abstract/harvest.jsonl`（文件，不进库）。
标签由 `scripts.pseudo_label_abstract.py --extra` 统一打。

    python -m scripts.harvest_abstract                  # 默认 12 个种子 × 2 页
    python -m scripts.harvest_abstract --pages 3 --seeds 典,乐子
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.antiban import AccountStore                       # noqa: E402
from src.client import WeiboClient                         # noqa: E402
from src.config import load                                # noqa: E402
from src.session import Session                            # noqa: E402

OUT = ROOT / "article" / "abstract" / "harvest.jsonl"

# 种子 = rubric 里出现过的正例词 + 圈内黑话。命中率高的排前面。
SEEDS = ("典", "急了", "乐子", "绷不住", "要素过多", "什么鬼", "抽象", "整活",
         "笑死", "节目效果", "无厘头", "乐", "ivg", "zng")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", default=",".join(SEEDS))
    ap.add_argument("--pages", type=int, default=2)
    ap.add_argument("--min-likes", type=int, default=0, help="低于这个赞数的丢掉")
    ap.add_argument("--sleep", type=float, default=2.0)
    a = ap.parse_args(argv)

    cfg = load()
    store = AccountStore(cfg.path(cfg.get("storage.accounts_file")))
    st = store.active()[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()
    c = WeiboClient(sess)

    seen: set[str] = set()
    if OUT.exists():
        for line in OUT.read_text(encoding="utf-8").splitlines():
            try:
                seen.add(json.loads(line)["text"][:60])
            except Exception:                             # noqa: BLE001
                pass
    print("已有 %d 条，开始按 %d 个种子搜" % (len(seen), len(a.seeds.split(","))))

    OUT.parent.mkdir(parents=True, exist_ok=True)
    got = 0
    with OUT.open("a", encoding="utf-8") as fh:
        for seed in [s.strip() for s in a.seeds.split(",") if s.strip()]:
            for pg in range(1, a.pages + 1):
                try:
                    rows = c.search(seed, page=pg)
                except Exception as e:                    # noqa: BLE001
                    print("  %s p%d 失败 %s: %s" % (seed, pg, type(e).__name__, str(e)[:50]))
                    break
                new = 0
                for r in rows:
                    u = r.get("user") or {}
                    text = (r.get("text") or "").strip()
                    if len(text) < 8:
                        continue
                    k = text[:60]
                    if k in seen:
                        continue
                    likes = int(r.get("attitudes_count") or 0)
                    if likes < a.min_likes:
                        continue
                    seen.add(k)
                    fh.write(json.dumps({
                        "mid": str(r.get("mid") or r.get("id") or ""),
                        "text": text,
                        "seed": seed,
                        "likes": likes,
                        "reposts": int(r.get("reposts_count") or 0),
                        "comments": int(r.get("comments_count") or 0),
                        "uid": str(u.get("id") or ""),
                        "name": u.get("screen_name") or "",
                        "when": r.get("created_at") or "",
                        "src": "harvest",
                    }, ensure_ascii=False) + "\n")
                    new += 1
                fh.flush()
                got += new
                print("  %-8s p%d +%d" % (seed, pg, new))
                time.sleep(a.sleep)
    print("新增 %d 条 → %s" % (got, OUT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
