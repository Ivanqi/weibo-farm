"""挑「值得二创」的抽象帖 —— 按能吐槽的程度排，不按好笑程度排。

用法：
    bash mongo.sh pick -n 20                 # 近 7 天，按总分排
    bash mongo.sh pick --days 2 --topic 打拳
    bash mongo.sh pick --min 0.55 -n 40 --tsv article/abstract/二创素材.tsv
    bash mongo.sh pick -n 5 --explain        # 打四分项，看为什么排这里

为什么单独一个视图：`mongo.sh abstract --posts` 按 `abstract_score`（好笑程度）排，
那是「判它是不是整活」的口径；二创要的是「有没有话可说」，两者经常相反。
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import material as M                                      # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri    # noqa: E402


def _slopes(db, mids: list[str]) -> dict[str, float]:
    """近 1 小时的点赞斜率（条/小时）。没有采样点的帖不参与，返回空 dict。"""
    if not mids:
        return {}
    from datetime import UTC, datetime, timedelta
    cut = datetime.now(UTC) - timedelta(hours=3)
    pts: dict[str, list[tuple[float, int]]] = {}
    cur = db["post_stats"].find({"at": {"$gte": cut}, "meta.mid": {"$in": mids}},
                                {"meta": 1, "at": 1, "likes": 1})
    for p in cur:
        mid = str((p.get("meta") or {}).get("mid") or "")
        at = p.get("at")
        if at is None:
            continue
        if at.tzinfo is None:
            at = at.replace(tzinfo=UTC)
        pts.setdefault(mid, []).append((at.timestamp(), int(p.get("likes") or 0)))
    out: dict[str, float] = {}
    for mid, arr in pts.items():
        arr.sort()
        if len(arr) < 2:
            continue
        (t0, v0), (t1, v1) = arr[0], arr[-1]
        dt = (t1 - t0) / 3600
        if dt >= 0.05:
            out[mid] = round((v1 - v0) / dt, 1)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="二创素材排序")
    ap.add_argument("--days", type=float, default=7)
    ap.add_argument("--topic", default="")
    ap.add_argument("-n", type=int, default=20)
    ap.add_argument("--min", type=float, default=0.0, help="总分下限")
    ap.add_argument("--lex", action="store_true", help="连候选池（abstract_lex）一起排")
    ap.add_argument("--tsv", default="", help="另存为 tsv（给人工标注用）")
    ap.add_argument("--explain", action="store_true", help="打四个分项")
    args = ap.parse_args(argv)

    db = MongoStore(default_uri(), default_db()).db
    q: dict = {"abstract_hit": True, "when_ts": {"$gte": time.time() - args.days * 86400}}
    if args.lex:
        q = {"$or": [{"abstract_hit": True}, {"abstract_lex": True}],
             "when_ts": {"$gte": time.time() - args.days * 86400}}
    if args.topic:
        q["topic"] = args.topic
    posts = list(db["posts"].find(q, {"mid": 1, "topic": 1, "text": 1, "likes": 1,
                                      "comments": 1, "reposts": 1, "pic_num": 1,
                                      "has_video": 1, "ocr_text": 1,
                                      "text_truncated": 1, "abstract_hit": 1,
                                      "abstract_lex": 1, "uid": 1, "name": 1}))
    if not posts:
        print("没有素材 —— 先确认 abstract_hit 有数据：bash mongo.sh abstract --posts")
        return 1
    slopes = _slopes(db, [str(p.get("mid")) for p in posts])
    rows = M.rank(posts, slopes, top=0)
    # 反讽加成：只影响排序，不进判据（模型 P .50/R .59，见 docs/rules.md R30）
    try:
        from src import intent_model as _IM
        _pr = _IM.predict([str(r.get("text") or "") for r in rows])
        _map = {}
        for _r, (_lab, _p) in zip(rows, _pr):
            if _lab == "mock":
                _map[str(_r.get("mid"))] = _p
        rows = M.with_mock(rows, _map)
    except Exception as _e:
        print("反讽加成跳过：%s" % _e)
    rows = [r for r in rows if r["total"] >= args.min][: args.n]

    print("近 %g 天 · 命中 %d 条 · 下面是按「能吐槽的程度」排的前 %d 条"
          % (args.days, len(posts), len(rows)))
    print()
    hdr = "%-19s %-6s %5s %5s %5s %5s %5s %5s  %s" % (
        "mid", "议题", "总分", "吐槽", "对象", "素材", "传播", "赞", "正文")
    print(hdr)
    print("-" * 118)
    for r in rows:
        print("%-19s %-6s %5.2f %5.2f %5.2f %5.2f %5.2f %5s  %s" % (
            r["mid"], r["topic"][:6], r["total"], r["roast"], r["target"],
            r["material"], r["spread"], r["likes"],
            r["text"][:52].replace("\n", " ")))
        if args.explain:
            print("      · %s" % " ".join(r["tags"]))

    if args.tsv:
        p = Path(args.tsv)
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("w", encoding="utf-8") as f:
            f.write("mid\ttopic\ttotal\troast\ttarget\tmaterial\tspread\tlikes\t"
                    "comments\ttags\ttext\n")
            for r in rows:
                f.write("\t".join([r["mid"], r["topic"], "%.2f" % r["total"],
                                   "%.2f" % r["roast"], "%.2f" % r["target"],
                                   "%.2f" % r["material"], "%.2f" % r["spread"],
                                   str(r["likes"]), str(r["comments"]),
                                   ",".join(r["tags"]),
                                   r["text"].replace("\t", " ").replace("\n", " ")]) + "\n")
        print("\n已写入 %s（%d 行）" % (p, len(rows)))

    print("\n口径：总分 = 0.40×可吐槽 + 0.25×对象明确 + 0.20×素材完整 + 0.15×传播")
    print("  「可吐槽」= 绝对化/群体归因/双标/事实锚点；没有可反驳点，吐槽只能变成骂")
    print("  「素材」扣分项：正文 <15 字（-0.20）、原文被截断（-0.35，引用会断章）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
