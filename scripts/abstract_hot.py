"""给热搜帖（`monitor.hot_posts`）补抽象检测——「科技/金融/时政的博文里有多少整活」。

为什么要单独一个脚本：`monitor.posts` 只装采集议题线（狗哨 12 议题 + 事件线），
热搜帖从采集到落库都不进任何判据。要做「按领域看抽象率」或「按领域捞二创素材」，
就得在 `hot_posts` 上另跑一遍。

两个口径上的注意（都是踩过的）：
1. **热搜帖几乎都还没长起来**：近 3 天 9.98 万条里赞数 p50=0、p75=1、p90=4，
   ≥100 赞只占 0.4%。所以 `MIN_LIKES` 这道门槛在热搜上等于把 99% 砍掉——
   这里改成「先判形态、标 `mature=False`，等赞数起来再回填」。
2. `own_text()` 照旧剥 `//@` 链：纯转发不算内容（否则别人的论证记在转发者头上）。

用法：
    python -m scripts.abstract_hot --per 2000 --days 3            # 每域抽 2000 条跑一遍
    python -m scripts.abstract_hot --per 2000 --days 3 --write    # 落库到 hot_posts
    python -m scripts.abstract_hot --report                       # 只看已落库的统计
"""
from __future__ import annotations

import argparse
import collections
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import abstract as AB                                  # noqa: E402
from src import buckets, risktags                                # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri  # noqa: E402

DOMAINS = ("科技", "经济", "金融", "时政", "文化", "历史", "娱乐", "商业", "民生")


def _db():
    return MongoStore(default_uri(), default_db()).db


def sample(db, days: float, per: int) -> dict[str, list[dict]]:
    """按域各抽 per 条（同一域内随机，避免只拿到最早那批）。"""
    cut = time.time() - days * 86400
    q = {"ts": {"$gte": cut}, "text": {"$exists": True, "$ne": ""}}
    by: dict[str, list[dict]] = collections.defaultdict(list)
    for d in db["hot_posts"].find(q, {"mid": 1, "text": 1, "likes": 1, "pic_num": 1,
                                      "has_video": 1, "img_kind": 1, "ocr_text": 1,
                                      "word": 1, "name": 1, "when": 1}):
        b = buckets.bucket_of(d.get("text") or "", min_len=2) or "其他"
        if b not in DOMAINS:
            continue
        lst = by[b]
        if len(lst) < per:
            lst.append(d)
    return dict(by)


def judge(rows: list[dict]) -> list[dict]:
    """逐条判：词表分 + 模型分 → hit / lex_only（复用 detectors 的两路口径）。"""
    texts = [AB.own_text(r.get("text") or "") for r in rows]
    marks = [AB.score(t, pic_num=int(r.get("pic_num") or 0),
                      has_video=bool(r.get("has_video")),
                      img_kind=str(r.get("img_kind") or ""),
                      ocr_text=str(r.get("ocr_text") or ""))
             for t, r in zip(texts, rows)]
    from src import abstract_model as AM
    probs = AM.predict(texts) if AM.available() else []
    out = []
    for i, (m, r) in enumerate(zip(marks, rows)):
        prob = probs[i] if i < len(probs) else None
        own_len = m.n_chars
        _ocr = str(r.get("ocr_text") or "")
        likes = int(r.get("likes") or 0)
        # 这里**不走 `AB.judge_channels`**：它第一行就是 `likes < MIN_LIKES(100) → False`，
        # 而热搜帖 99.6% 的赞数不到 100（p90 只有 4）。用那条口径跑出来
        # 「模型命中 0 条、全是词表命中」，看着像模型坏了，其实是门槛把整条模型通道关了。
        # 热搜帖要的是「形态像不像整活」，成熟度另用 `abstract_mature` 标。
        a_ok = own_len >= AB.MIN_CHARS and prob is not None and AB.hit_by_len(prob, own_len)
        b_thr = AB.OCR_THR_SHORT_OWN if own_len < 12 else AB.OCR_THR
        b_ok = bool(prob is not None and len(_ocr) >= AB.OCR_MIN_CHARS
                    and prob >= b_thr and not AB.ocr_noisy(_ocr))
        lex_hit = bool(m.hit)
        hit = bool(a_ok or b_ok or lex_hit)
        lex_only = bool(lex_hit and not (a_ok or b_ok))
        chan = ("正文+截图" if (a_ok and b_ok) else
                "正文" if a_ok else "截图" if b_ok else "词表" if lex_hit else "")
        out.append({"mid": str(r.get("mid") or ""), "word": r.get("word") or "",
                    "likes": likes, "len": own_len, "prob": prob,
                    "hit": hit, "lex_only": lex_only,
                    "kinds": ",".join(m.kinds or []) if hasattr(m, "kinds") else "",
                    "chan": chan, "risky": risktags.risky(r.get("text") or "")})
    return out


def report(rows_by_dom: dict[str, list[dict]]) -> str:
    lines = [f"{'域':<6}{'样本':>6}{'命中':>6}{'命中率':>8}{'仅词表':>7}{'有危险词':>9}{'中位赞':>7}"]
    for dom in DOMAINS:
        rows = rows_by_dom.get(dom) or []
        if not rows:
            continue
        n = len(rows)
        hn = sum(1 for r in rows if r["hit"])
        lx = sum(1 for r in rows if r["lex_only"])
        rk = sum(1 for r in rows if r["risky"])
        lk = sorted(r["likes"] for r in rows)
        lines.append(f"{dom:<6}{n:>6}{hn:>6}{hn/n*100:>7.1f}%{lx:>7}{rk:>9}{lk[n//2]:>7}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="热搜帖抽象检测")
    ap.add_argument("--days", type=float, default=3.0)
    ap.add_argument("--per", type=int, default=2000, help="每域抽多少条")
    ap.add_argument("--write", action="store_true", help="把结果写回 hot_posts")
    ap.add_argument("--report", action="store_true", help="只看已落库的统计")
    ap.add_argument("--top", type=int, default=8, help="每域列几条命中样本")
    args = ap.parse_args(argv)

    db = _db()

    if args.report:
        cut = time.time() - args.days * 86400
        by = collections.defaultdict(list)
        for d in db["hot_posts"].find({"ts": {"$gte": cut}, "abstract_hot": {"$exists": True}}):
            by[buckets.bucket_of(d.get("text") or "", min_len=2) or "其他"].append(
                {"mid": str(d.get("mid")), "hit": bool(d.get("abstract_hot")),
                 "lex_only": bool(d.get("abstract_lex_hot")),
                 "likes": int(d.get("likes") or 0), "risky": ""})
        print(report(by))
        return 0

    t0 = time.time()
    by = sample(db, args.days, args.per)
    print(f"抽样：{', '.join(f'{k} {len(v)}' for k, v in by.items())}"
          f" · 用时 {time.time()-t0:.1f}s")

    res: dict[str, list[dict]] = {}
    for dom, rows in by.items():
        t1 = time.time()
        res[dom] = judge(rows)
        print(f"  {dom:<4} 判完 {len(rows)} 条 · {time.time()-t1:.1f}s")

    print()
    print(report(res))

    if args.top:
        print()
        for dom in DOMAINS:
            hits = [r for r in res.get(dom) or [] if r["hit"] and not r["risky"]]
            hits.sort(key=lambda r: -(r["prob"] or 0))
            if not hits:
                continue
            print(f"【{dom}】命中 {len(hits)} 条，风险词干净的取前 {min(args.top, len(hits))}：")
            idx = {r["mid"]: r for r in hits[:args.top]}
            for r in hits[:args.top]:
                print(f"  {r['mid']}  p={r['prob']:.2f} 赞{r['likes']:>4} "
                      f"[{r['kinds'] or r['chan']}]")
            # 打印原文前 60 字
            for row in by[dom]:
                if str(row.get("mid")) in idx:
                    print(f"      {(row.get('text') or '')[:60].replace(chr(10), ' ')}")

    if args.write:
        n = 0
        for dom, rows in res.items():
            for r in rows:
                db["hot_posts"].update_many(
                    {"mid": r["mid"]},
                    {"$set": {"abstract_hot": r["hit"],
                              "abstract_lex_hot": r["lex_only"],
                              "abstract_prob_hot": r["prob"],
                              "abstract_at": time.time(),
                              "abstract_domain": dom,
                              "abstract_mature": r["likes"] >= AB.MIN_LIKES}})
                n += 1
        print(f"\n已写回 hot_posts {n} 条（abstract_hot / abstract_lex_hot / abstract_prob_hot）")
    print(f"\n总用时 {time.time()-t0:.0f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
