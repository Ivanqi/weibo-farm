"""评论时间序列实测：接口能拉多少、形状长什么样、判据在真实数据上说什么。

两个问题分开量：

    A. 接口层    ——— 一条帖能拉到几条、要多久、什么时候拿不到
    B. 判据层    ——— 拉到的序列够不够算斜率，算出来是「衰减」还是「未衰减」

**A 不成立 B 就没意义**，所以先打 A 的表。之前 L3 判「不可用」就是因为 A 用了
错的端点（移动端 `comments/flow`），8 页拿 4 条。

用法：
    python -m scripts.probe_comment_series --top 3 --pages 8
    python -m scripts.probe_comment_series --mid 5361248041435663 --pages 20
    python -m scripts.probe_comment_series --scale      # 只跑观测深度测试
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import livetimeline as LT  # noqa: E402
from src.antiban import AccountStore  # noqa: E402
from src.client import WeiboClient  # noqa: E402
from src.config import load  # noqa: E402
from src.session import Session  # noqa: E402


def make_client():
    cfg = load(str(ROOT / "config.yaml"))
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()
    return cfg, WeiboClient(sess)


def pick(top: int) -> list[tuple[str, int]]:
    """从语料挑评论数多的帖 —— 评论少的帖分不清「接口限制」和「真没有」。"""
    p = ROOT / "data" / "corpus" / "posts.jsonl"
    rows: list[tuple[str, int]] = []
    if not p.exists():
        return rows
    seen: set[str] = set()
    with p.open(encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            mid = str(r.get("mid") or "")
            n = int(r.get("comments") or r.get("comments_count") or 0)
            if mid.isdigit() and len(mid) >= 10 and n > 0 and mid not in seen:
                seen.add(mid)
                rows.append((mid, n))
    rows.sort(key=lambda x: -x[1])
    return rows[:top]


def one(client, mid: str, claim: int, pages: int) -> dict:
    t0 = time.time()
    comments, total = LT.pull(client, mid, pages=pages, sleep=2.0,
                             log=lambda s: print(s))
    dur = time.time() - t0
    s = LT.series(mid, comments, total_claim=total or claim)
    print(f"\n  {s.headline()}")
    print(f"  {s.detail()}")
    print(f"  耗时 {dur:.1f}s · {len(comments)/max(dur,0.1):.1f} 条/秒"
          f" · 覆盖率 {s.coverage:.1%}")
    n = LT.note(s)
    print(f"  判据 → {n or '（正常衰减，不报）'}")
    return {"mid": mid, "total": total or claim, "n": len(comments),
            "dur": round(dur, 1), "coverage": round(s.coverage, 4),
            "span_min": round(s.span_min, 1), "slope": round(s.slope, 4),
            "late_share": round(s.late_share, 3), "peak_min": s.peak_min,
            "enough": s.enough, "flat": s.flat, "suspicious": s.suspicious,
            "error": s.error, "per_min": s.per_min[:60]}


def scale(client, mid: str, targets=(1, 3, 6, 12)) -> None:
    """观测深度：翻到第几页才够 1% / 覆盖多少。

    这就是「0.018% 那堵墙」的直接测量 —— 之前是每页 3.35 条，现在每页 80~90 条。
    """
    print(f"\n── 观测深度（mid {mid}）")
    print(f"   {'页数':>4} {'条数':>6} {'耗时':>7} {'覆盖率':>8}")
    for pg in targets:
        t0 = time.time()
        comments, total = LT.pull(client, mid, pages=pg, sleep=2.0)
        dur = time.time() - t0
        cov = len(comments) / max(total, 1)
        print(f"   {pg:>4} {len(comments):>6} {dur:>6.1f}s {cov:>7.2%}")
        if len(comments) < 20:
            print("   （这条帖拉不到，换一条）")
            return
        time.sleep(3)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mid", default="")
    ap.add_argument("--top", type=int, default=2)
    ap.add_argument("--pages", type=int, default=8)
    ap.add_argument("--scale", action="store_true")
    ap.add_argument("--out", default="data/comment/series.json")
    args = ap.parse_args()

    _, client = make_client()

    if args.scale:
        targets = ([(args.mid, 0)] if args.mid else pick(1))
        if not targets:
            print("没有样本")
            return
        scale(client, targets[0][0])
        return

    targets = ([(args.mid, 0)] if args.mid else pick(args.top))
    if not targets:
        print("没有样本")
        return

    rows = []
    for mid, claim in targets:
        print(f"\n── mid {mid}（帖上写 {claim} 条评论）")
        try:
            rows.append(one(client, mid, claim, args.pages))
        except Exception as e:  # noqa: BLE001
            print(f"  失败：{type(e).__name__}: {e}")
        time.sleep(3)

    out = ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"n": len(rows), "rows": rows},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n→ {out}")

    ok = [r for r in rows if r["enough"]]
    print(f"\n可算序列 {len(ok)}/{len(rows)} 条"
          f" · 可疑 {sum(1 for r in ok if r['suspicious'])} 条")


if __name__ == "__main__":
    main()
