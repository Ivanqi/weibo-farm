# -*- coding: utf-8 -*-
"""抽 300 条「候选断言句」做人工标注任务（谣言四分类的训练集原料）。

来源：近 N 天所有议题帖 → `det_rumor.claim_sentence()` 抽句 → 去重 →
按「这句话被几个号复读」分层抽样（150 条 repeated / 150 条 singleton），
写到 `data/labels/rumor_sent/tasks.tsv`。

为什么分层：只抽 repeated 的话，模型只见过「被复读的句子」，上线后遇到
单条长尾句就会全判「不是断言」。而实际投喂给第二道判据的正是句级候选，
其中大部分只出现一次。
"""
from __future__ import annotations

import argparse
import random
import sys
from pathlib import Path

from src import det_rumor as R
from src.mongo_store import MongoStore, default_db, default_uri

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "labels" / "rumor_sent"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=7)
    ap.add_argument("--n", type=int, default=300)
    ap.add_argument("--seed", type=int, default=20261124)
    args = ap.parse_args(argv)

    st = MongoStore(default_uri(), default_db())
    since = __import__("time").time() - args.days * 86400
    rows = list(st.db["posts"].find(
        {"fetched_at": {"$gte": since}},
        {"_id": 0, "mid": 1, "topic": 1, "text": 1, "uid": 1}))

    seen: dict[str, dict] = {}
    for r in rows:
        # 先剥 //@ 转发链：**自评**才是这个号说的话，复制的那段是别人的。
        body = R._body(r.get("text") or "")
        if not body:
            continue
        claim = R.claim_sentence(body)
        if not claim or "//@" in claim or claim.startswith("@"):
            continue
        e = seen.setdefault(claim, {"text": claim, "topic": r.get("topic") or "",
                                    "mid": str(r.get("mid") or ""), "uids": set()})
        u = str(r.get("uid") or "")
        if u:
            e["uids"].add(u)

    pool = [{"text": k, "topic": v["topic"], "mid": v["mid"],
             "spread": len(v["uids"]),
             "anchor": bool(R._ANCHOR.search(k)) or len(
                 __import__("re").findall(r"\d+(?:\.\d+)?", k)) >= 2}
            for k, v in seen.items()]
    # 四格分层：复读 × 有没有可核查锚点。只按复读分层的话，
    # 抽出来的 90% 是「无法理解双方任何一个。。」这种短情绪句，
    # 正例太少，训出来的分类器只会说「不是断言」。
    cells = {"rep_anchor": [], "rep_plain": [], "one_anchor": [], "one_plain": []}
    for p in pool:
        key = ("rep" if p["spread"] >= 2 else "one") + ("_anchor" if p["anchor"] else "_plain")
        cells[key].append(p)
    per = max(1, args.n // 4)
    rnd = random.Random(args.seed)
    picked = []
    for k, v in cells.items():
        rnd.shuffle(v)
        picked.extend(v[:per])
    # 某一格不够就用别的格补满
    if len(picked) < args.n:
        rest = [p for p in pool if p not in picked]
        rnd.shuffle(rest)
        picked.extend(rest[:args.n - len(picked)])
    rnd.shuffle(picked)
    picked = picked[:args.n]
    print("四格：" + " ".join("%s=%d" % (k, len(v)) for k, v in cells.items()))

    OUT.mkdir(parents=True, exist_ok=True)
    p = OUT / "tasks.tsv"
    with p.open("w", encoding="utf-8") as f:
        f.write("id\ttopic\tspread\ttext\tmid\n")
        for i, s in enumerate(picked, 1):
            t = s["text"].replace("\t", " ").replace("\n", " ")
            f.write("S%04d\t%s\t%d\t%s\t%s\n" % (i, s["topic"], s["spread"], t, s["mid"]))

    print("候选句 %d 条 → 抽出 %d 条" % (len(pool), len(picked)))
    print("任务文件：%s" % p.relative_to(ROOT))
    print("开始标：bash 谣言句标注.sh --limit 20")
    return 0


if __name__ == "__main__":
    sys.exit(main())
