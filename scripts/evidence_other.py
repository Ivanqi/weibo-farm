"""旧素材复用 / 评论区控评 / 一人多号（薄 CLI）。计算在 src.evidence.sources.{reuse,comments,alias}。"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("WF_LANE", "hot")   # 跨进程请求配额的车道

from src.evidence import Card                        # noqa: E402
from src.evidence.sources import alias, comments, reuse, screenshot  # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri  # noqa: E402
from src.config import load as load_cfg  # noqa: E402


def _reuse(db, args) -> int:
    d = reuse.reuse(db, days=args.days)
    # 同一位作者自己引用自己不算「旧素材复用」，先剔掉（这是最常被反驳的点）
    cross = [x for x in (d.get("pairs") or [])
             if str((x[1] or {}).get("uid")) != str((x[2] or {}).get("uid"))]
    n_img = len(d.get("img_reuse") or [])
    hit = len(cross)
    # 结论要同时看图和文：只数「同文对」会让「图被复用 5 次、文字全不同」判成未发现
    verdict = "旧素材复用" if (hit or n_img) else "未发现协同"
    scale = "同文 %d 对 · 同图 %d 组" % (hit, n_img)
    card = Card("reuse", "旧素材复用", verdict, "窗口 %g 天 · %s" % (args.days, scale), reuse.render_reuse(d))
    p = card.write(db)
    print("卡片 → %s · %s" % (p.relative_to(ROOT), scale))
    return 0


def _comments(db, args) -> int:
    d = comments.comments(db, load_cfg(), n_posts=args.posts, pages=args.pages)
    n = sum(len(p.get("groups") or []) for p in d.get("posts", []))
    verdict = "评论区控评" if n else "未发现协同"
    scale = "模板组 %d" % n
    card = Card("comments", "评论区控评", verdict, "%d 帖 · %s" % (args.posts, scale),
                comments.render_comments(d))
    p = card.write(db)
    print("卡片 → %s · %s" % (p.relative_to(ROOT), scale))
    return 0


def _aliases(db, args) -> int:
    d = alias.aliases(db, days=args.days)
    groups = d.get("groups", [])
    adj = [g for g in groups if g.get("adjacent")]
    verdict = "一人多号" if adj else "未发现协同"
    scale = "骨架 %d 组 · 号段相邻 %d 组" % (len(groups), len(adj))
    card = Card("alias", "一人多号", verdict, "窗口 %g 天 · %s" % (args.days, scale), alias.render_aliases(d))
    p = card.write(db)
    print("卡片 → %s · %s" % (p.relative_to(ROOT), scale))
    return 0


def _screenshot(db, args) -> int:
    d = screenshot.screenshot(db, days=args.days)
    verdict = "截图搬运" if d["n_groups"] else "未发现协同"
    scale = "%d 组 · 带图帖 %d" % (d["n_groups"], d["n_pic"])
    card = Card("screenshot", "截图转述", verdict, "窗口 %g 天 · %s" % (args.days, scale),
                screenshot.render_screenshot(d))
    p = card.write(db)
    print("卡片 → %s · %s" % (p.relative_to(ROOT), scale))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="旧素材复用 / 评论区控评 / 一人多号")
    ap.add_argument("--reuse", action="store_true")
    ap.add_argument("--screenshot", action="store_true")
    ap.add_argument("--comments", action="store_true")
    ap.add_argument("--aliases", action="store_true")
    ap.add_argument("--days", type=float, default=7.0)
    ap.add_argument("--posts", type=int, default=5)
    ap.add_argument("--pages", type=int, default=2)
    args = ap.parse_args()
    if not (args.reuse or args.comments or args.aliases or args.screenshot):
        ap.error("至少给一个: --reuse / --comments / --aliases / --screenshot")
    db = MongoStore(default_uri(), default_db()).db
    rc = 0
    if args.screenshot:
        rc |= _screenshot(db, args)
    if args.reuse:
        rc |= _reuse(db, args)
    if args.comments:
        rc |= _comments(db, args)
    if args.aliases:
        rc |= _aliases(db, args)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
