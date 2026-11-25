"""跑 `src/triad.py`：两个号同时 @ 同一个人且说法一样。

三个数据源：

    data/corpus/posts.jsonl     10,013 条随机热搜帖（944 个作者）—— 主战场
    data/zyj/posts.jsonl        止谣君的辟谣时间线（含转发的原帖正文）
    normal/                     502 万条（要走 extract 那条路，慢）

用法：
    python -m scripts.probe_triad
    python -m scripts.probe_triad --source data/zyj/posts.jsonl --limit 20
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import triad as T  # noqa: E402
from src.config import load  # noqa: E402


def load_corpus(path: Path) -> tuple[list[tuple[str, str, float]], dict[str, int]]:
    """返回 (posts, {uid: verified_type})。"""
    out, vt = [], {}
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            try:
                o = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            uid = str(o.get("uid") or "")
            out.append((uid, o.get("text") or "",
                        float(o.get("ts") or _ts(o.get("created_at")))))
            try:
                vt[uid] = int(o.get("verified_type") if o.get("verified_type") is not None else -1)
            except Exception:  # noqa: BLE001
                vt[uid] = -1
    return out, vt


def load_zyj(path: Path) -> list[tuple[str, str, float]]:
    """止谣君自己的帖 + 他转发的原帖，都算「作者」。"""
    out = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            try:
                o = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            out.append((str(o.get("mid") or ""), o.get("text") or "",
                        float(o.get("ts") or 0)))
            r = o.get("retweeted")
            if isinstance(r, dict) and r.get("text"):
                out.append((str(r.get("uid") or r.get("mid") or ""), r["text"],
                            float(o.get("ts") or 0)))
    return out


def _ts(s) -> int:
    import datetime as dt
    for fmt in ("%a %b %d %H:%M:%S %z %Y", "%Y-%m-%d %H:%M:%S"):
        try:
            return int(dt.datetime.strptime(str(s), fmt).timestamp())
        except Exception:  # noqa: BLE001
            continue
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default="data/corpus/posts.jsonl")
    ap.add_argument("--min-overlap", type=float, default=T.MIN_OVERLAP)
    ap.add_argument("--c-max", type=int, default=T.C_MAX_MENTION)
    ap.add_argument("--limit", type=int, default=12)
    ap.add_argument("--out", default="data/triad/result.json")
    ap.add_argument("--keep-org", action="store_true", help="不剔机构号（看通稿用）")
    args = ap.parse_args()

    cfg = load()
    p = cfg.path(args.source)
    if not p.exists():
        print(f"没有这个文件：{p}")
        return 1
    if "zyj" in str(p):
        posts, vt = load_zyj(p), None
    else:
        posts, vt = load_corpus(p)
    print(f"读入 {len(posts):,} 条（{p.name}）")

    res = T.scan(posts, min_overlap=args.min_overlap, c_max=args.c_max,
                 verified=vt, drop_org=not args.keep_org)
    print()
    print(T.report(res, limit=args.limit))

    out = cfg.path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({
        "source": str(p),
        "n_posts": res.n_posts,
        "n_authors": res.n_authors,
        "n_c": res.n_c,
        "dropped_chain": res.dropped_chain,
        "dropped_short": res.dropped_short,
        "dropped_popular": res.dropped_popular,
        "triads": [{"a": t.a, "b": t.b, "c": t.c, "overlap": t.overlap,
                    "gap_h": t.gap_h, "a_text": t.a_text[:200],
                    "b_text": t.b_text[:200]} for t in res.triads[:200]],
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n→ {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
