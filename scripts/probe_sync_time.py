"""这篇论文当镜子：照出 detail_sync 的一个真实弱点。

RAGCL 的统计说传播树是宽度结构，大部分节点是低价值的。对应到我们这边的问题是：

`detail_sync` 判定「跨账号共享细节 = 同源复制」时，把「不同 uid」当成「不同人」。
但如果一组号在同一小时里发几乎一样的文案，它们不是三个独立目击者，**是一个
传播节点的三个副本**。那样 "≥3 个账号共享" 就退化成 "≥1 路稿子被抄了三次"，
信号强度被高估。

这个脚本量的是：九寨沟案里共享细节的那些账号，时间上聚不聚。

如果它们的时间戳集中在几分钟内 → 是同步转发（另一个更强的信号，但也说明
detail_sync 的数在虚高）。
如果散在几小时里 → 是真的各路抄稿，detail_sync 的数可信。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.early import EarlyDetector, NG_STOP  # noqa: F401
from src.rumor import Post, strip_topics
from src.config import load


def load_posts(cfg, slug: str) -> list[Post]:
    p = Path(cfg.path("data/rumors_early")) / slug / "posts.jsonl"
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        d = json.loads(line)
        out.append(Post(
            mid=d["mid"], uid=d["uid"], name=d["name"],
            verified_type=d.get("verified_type", -1),
            text=d["text"], raw_time=d["raw_time"], ts=d["ts"],
            reposts=d["reposts"], comments=d["comments"], likes=d["likes"],
            has_video=d.get("has_video", False),
            source="", is_original=True,
            followers=d.get("followers", 0),
            query=d.get("query", ""),
        ))
    return out


def main() -> int:
    import re
    cfg = load()
    slug = sys.argv[1] if len(sys.argv) > 1 else "jiuzhaigou_qiandui"
    posts = load_posts(cfg, slug)
    print(f"{slug}：{len(posts)} 条样本\n")

    n = 4
    acct: dict[str, set[str]] = {}
    meta: dict[str, tuple[str, float]] = {}
    for p in posts:
        body = re.sub(r"[^\u4e00-\u9fa5]", "", strip_topics(p.text))
        grams = {body[i:i + n] for i in range(max(0, len(body) - n + 1))}
        grams = {g for g in grams if not any(s in g for s in NG_STOP)}
        if grams:
            acct.setdefault(p.uid, set()).update(grams)
            meta.setdefault(p.uid, (p.name, p.ts))

    cnt: dict[str, int] = {}
    for grams in acct.values():
        for g in grams:
            cnt[g] = cnt.get(g, 0) + 1
    shared = {g for g, c in cnt.items() if c >= 3}
    print(f"独立 uid {len(acct)} 个，≥3 账号共享的 4-gram {len(shared)} 处\n")

    # 每个账号命中多少共享片段 + 它的时间
    rows = []
    for uid, grams in acct.items():
        hit = len(grams & shared)
        if hit:
            name, ts = meta[uid]
            rows.append((ts, uid, name, hit))
    rows.sort()
    print(f"{'时间':20s} {'账号':16s} {'命中片段':>6s}")
    for ts, uid, name, hit in rows:
        import time as _t
        print(f"{_t.strftime('%m-%d %H:%M:%S', _t.localtime(ts)):20s} "
              f"{name[:16]:16s} {hit:6d}")

    if len(rows) >= 2:
        span = rows[-1][0] - rows[0][0]
        print(f"\n时间跨度 {span/60:.1f} 分钟，{len(rows)} 个账号")

    # 两两时间差
    print("\n相邻账号的时间间隔：")
    for i in range(1, len(rows)):
        gap = (rows[i][0] - rows[i - 1][0]) / 60
        flag = "  ← 5 分钟内，很可能是同步转发" if gap <= 5 else ""
        print(f"  {rows[i-1][2][:10]:10s} → {rows[i][2][:10]:10s}  {gap:6.1f} 分钟{flag}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
