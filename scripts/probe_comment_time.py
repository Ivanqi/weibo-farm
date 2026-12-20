"""评论时间线：那条「指数衰减」的判据，在微博上到底拿不拿得到数据

## 判据的来源（kidyovr，2021-11-24，`微博评论中的水军异常流量分析`）

    正常新闻的每分钟评论量应当「随时间指数递减」。
    被水军冲击的会「维持高位」或「线性下降」。

这是个**形态判据**，不需要正例对照 —— 只要有一条事件完整的评论流，
就能看出它是不是自然衰减的。这是它比前面十一个信号都诱人的地方。

## 但它要求「采样率 > 80%」

那篇用了数十万条评论、精确到秒、粒度到分钟。微博这边能不能做到，要实测：

    A. `comments/hotflow`（第 1 页）能给多少条
    B. `comments/flow`（翻页）靠什么翻，`max_id` 还是 `page`
    C. 每条带 `created_at` 吗（秒级还是「3小时前」）
    D. 翻 N 页之后能覆盖 `comments_count` 的百分之几
    E. 关评的帖占多少

自带一个「指数衰减拟合」：把时间戳切成分钟桶，看前 30 分钟的形状。

用法：
    python -m scripts.probe_comment_time --pages 10
    python -m scripts.probe_comment_time --mid 5361456025700490
"""
from __future__ import annotations

import argparse
import collections
import json
import math
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from src.endpoints import E

from src.antiban import AccountStore         # noqa: E402
from src.client import WeiboClient           # noqa: E402
from src.config import load                  # noqa: E402
from src.session import Session              # noqa: E402

OUT = ROOT / "data" / "comment" / "probe.json"


def _ts_of(c: dict) -> float | None:
    """评论时间戳。m.weibo.cn 给的是 `created_at` 字符串，格式不定。"""
    raw = c.get("created_at")
    if isinstance(raw, (int, float)):
        return float(raw)
    if not isinstance(raw, str):
        return None
    s = raw.strip()
    # "Sat Nov 08 23:30:57 +0800 2026"
    try:
        return time.mktime(time.strptime(s, "%a %b %d %H:%M:%S %z %Y"))
    except ValueError:
        pass
    try:
        return time.mktime(time.strptime(s, "%Y-%m-%d %H:%M:%S"))
    except ValueError:
        pass
    return None


def pull(client: WeiboClient, mid: str, pages: int) -> dict:
    rows: list[dict] = []
    seen: set[str] = set()
    max_id = None
    max_id_type = "0"
    n_pages = 0
    for p in range(1, pages + 1):
        try:
            if p == 1:
                j = client.comments(mid, page=1)
            else:
                params = {"id": mid, "mid": mid, "max_id_type": max_id_type}
                if max_id:
                    params["max_id"] = max_id
                j = client.s.get_json(
                    (E.base.m + '/comments/flow'), params=params,
                    referer=f'{E.base.m}/detail/{mid}')
        except Exception as e:  # noqa: BLE001
            return {"mid": mid, "error": f"{type(e).__name__}: {e}",
                    "pages": n_pages, "rows": rows}
        n_pages += 1
        data = j.get("data") or {}
        batch = data.get("data") or []
        if not batch:
            break
        for c in batch:
            cid = str(c.get("id") or "")
            if cid and cid in seen:
                continue
            if cid:
                seen.add(cid)
            rows.append({"id": cid, "ts": _ts_of(c),
                         "uid": str((c.get("user") or {}).get("id") or ""),
                         "text": (c.get("text") or "")[:80],
                         "like": c.get("like_count")})
        max_id = data.get("max_id")
        max_id_type = str(data.get("max_id_type") or "0")
        if not max_id:
            break
        time.sleep(0.6)
    return {"mid": mid, "pages": n_pages, "rows": rows,
            "total": len(rows), "ok": j.get("ok") if "j" in dir() else None}


def shape(rows: list[dict]) -> dict:
    ts = sorted(r["ts"] for r in rows if r["ts"])
    if len(ts) < 10:
        return {"n": len(ts)}
    span = ts[-1] - ts[0]
    buckets = collections.Counter(int((t - ts[0]) // 60) for t in ts)
    first = [buckets.get(i, 0) for i in range(30)]
    # 指数拟合 y = a * exp(-k t)，用前半段的对数线性回归粗估
    pts = [(i, math.log(v)) for i, v in enumerate(first) if v > 0]
    k = None
    if len(pts) >= 5:
        n = len(pts)
        sx = sum(p[0] for p in pts)
        sy = sum(p[1] for p in pts)
        sxx = sum(p[0] ** 2 for p in pts)
        sxy = sum(p[0] * p[1] for p in pts)
        den = n * sxx - sx * sx
        if den:
            k = -(n * sxy - sx * sy) / den
    return {"n": len(ts), "span_min": span / 60 if span else 0,
            "first30": first, "decay_k": k,
            "peak_min": max(buckets, key=buckets.get) if buckets else 0,
            "buckets": dict(sorted(buckets.items())[:60])}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pages", type=int, default=10)
    ap.add_argument("--mid", default="")
    ap.add_argument("--topics", type=int, default=6)
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()

    cfg = load()
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()
    client = WeiboClient(sess)
    out: dict = {"cases": []}

    mids: list[tuple[str, str, int]] = []
    if args.mid:
        mids.append((args.mid, "", 0))
    else:
        for kw in ("警方通报", "辟谣", "官方回应", "热搜"):
            try:
                for p in client.search(kw, page=1)[:4]:
                    m = str(p.get("mid") or p.get("id") or "")
                    if m:
                        mids.append((m, (p.get("text") or "")[:40],
                                     int(p.get("comments_count") or 0)))
            except Exception as e:  # noqa: BLE001
                print(f"  搜索 {kw} 失败：{type(e).__name__}")
            if len(mids) >= args.topics:
                break

    print(f"候选 {len(mids)} 条帖\n")
    for mid, head, declared in mids[:args.topics]:
        r = pull(client, mid, args.pages)
        if "error" in r:
            print(f"{mid}  失败 {r['error'][:60]}")
            continue
        sh = shape(r["rows"])
        cover = (r["total"] / declared) if declared else 0
        print(f"{mid}  {head or '(指定)'}")
        print(f"   页数 {r['pages']}  抓到 {r['total']} 条  帖子上写 {declared} 条"
              f"  覆盖 {cover:.1%}")
        if sh.get("n", 0) >= 10:
            print(f"   跨度 {sh['span_min']:.0f} 分钟 · 峰值在第 {sh['peak_min']} 分钟"
                  f" · 衰减 k={sh['decay_k']:.3f}" if sh["decay_k"] else
                  f"   跨度 {sh['span_min']:.0f} 分钟 · 峰值在第 {sh['peak_min']} 分钟")
            print(f"   前 30 分钟：{sh['first30']}")
        else:
            print(f"   时间戳不足（{sh.get('n', 0)} 条）")
        out["cases"].append({"mid": mid, "declared": declared, "pulled": r["total"],
                             "pages": r["pages"], "shape": sh,
                             "sample": r["rows"][:3]})
        print()

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"→ {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
