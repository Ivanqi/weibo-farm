"""挖「道德资产」叙事（moral_credit）候选，并生成标注任务。

背景（2026-12-04）：`monitor.posts` 近 7 天 33,786 条里 `moral_credit` **0 条**、
`seek_validation` **5 条** —— 不是模型坏了，是**语料里没有**：采集线是彩礼/女权/卫生巾
这类议题帖，而「我受损失 → 他替我扛 → 所以他上辈子欠我」这种叙事长在情感生活类，
那批帖我们根本不采。

做法（零请求，只读库）：
1. 从 `hot_posts` 全量（13 万行）+ `posts` 捞「含道德资产关键词」的正文；
2. 按 `intent` 现状分组，报每类的密度（这批池子比议题线高多少倍）；
3. 抽 300 条写标注任务（`moral_credit` 候选 200 + 对照 100），交给人标四类。

用法：
    python -m scripts.mine_moral --report          # 只看密度，不写文件
    python -m scripts.mine_moral --build           # 写 data/intent/moral_tasks.tsv
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import os
import random
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

OUT = os.path.join(ROOT, "data", "intent", "moral_tasks.tsv")
MIN_CHARS, MAX_CHARS = 15, 200

# 「道德资产」的三个必要件：①我受损 ②他承担 ③我据此索取（或反过来：他被我拖累）
RE_LOSS = re.compile(r"(被骗|亏了|亏光|损失|赔了|欠了|欠款|债务|负债|被坑|血本无归|"
                     r"破产|被裁|失业|生病|住院|手术)")
RE_BEAR = re.compile(r"(替我|帮我|给我还|一起扛|扛下|背了|背着|兜底|擦屁股|还债|还款|"
                     r"省下来|让给我|为我)")
RE_CLAIM = re.compile(r"(凭什么|应该的|值得|图什么|上辈子欠|欠我的|补偿我|对我好是|"
                      r"他就该|我不会还|我没逼他|我心安理得|不亏)")
RE_VICTIM_ID = re.compile(r"(我就是那个|我这样的人|我这种|我值得|我也配|我不配)")


def _clean(t: str) -> str:
    return re.sub(r"\s+", " ", str(t or "")).strip()


def _n_hits(t: str) -> tuple[int, list[str]]:
    tags = []
    if RE_LOSS.search(t):
        tags.append("受损")
    if RE_BEAR.search(t):
        tags.append("他人承担")
    if RE_CLAIM.search(t):
        tags.append("索取/正当化")
    if RE_VICTIM_ID.search(t):
        tags.append("自我定位")
    return len(tags), tags


def _load(db) -> list[dict]:
    """近 14 天 posts + hot_posts 的正文。"""
    cut = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=14)).timestamp()
    out = []
    for coll, key, src in ((db.client["monitor"]["posts"], "when_ts", "posts"),
                           (db.client["monitor"]["hot_posts"], "ts", "hot")):
        cur = coll.find({key: {"$gte": cut}}, {"text": 1, "mid": 1, "topic": 1, "word": 1, "intent": 1})
        for r in cur:
            t = _clean(r.get("text"))
            if not (MIN_CHARS <= len(t) <= MAX_CHARS):
                continue
            n, tags = _n_hits(t)
            out.append({"mid": str(r.get("mid") or ""), "text": t, "src": src,
                        "topic": r.get("topic") or r.get("word") or "",
                        "intent": r.get("intent") or "", "n": n, "tags": tags})
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--build", action="store_true")
    ap.add_argument("--per", type=int, default=200)
    ap.add_argument("--seed", type=int, default=13)
    a = ap.parse_args()
    random.seed(a.seed)

    from src.mongo_store import MongoStore, default_db, default_uri

    rows = _load(MongoStore(default_uri(), default_db()))
    print("近 14 天语料 %d 条（posts + hot_posts）" % len(rows))

    # 密度：按命中件数分档
    for k in (4, 3, 2, 1, 0):
        sub = [r for r in rows if r["n"] == k]
        print("  命中 %d 件：%6d 条（%.2f%%）" % (k, len(sub), 100.0 * len(sub) / max(len(rows), 1)))

    strong = [r for r in rows if r["n"] >= 3]
    print("\n强候选（≥3 件）%d 条；其中已有 intent 标签的分布：" % len(strong))
    from collections import Counter
    c = Counter(r["intent"] or "(空)" for r in strong)
    for k, v in c.most_common(6):
        print("  %-16s %d" % (k, v))

    print("\n强候选样例（前 6 条）：")
    random.shuffle(strong)
    for r in strong[:6]:
        print("  [%s] %s" % ("+".join(r["tags"]), r["text"][:78]))

    if not a.build:
        return 0

    pos = strong[:a.per]
    # 对照：同样长度区间、但一件都没命中的普通陈述
    neg = [r for r in rows if r["n"] == 0]
    random.shuffle(neg)
    neg = neg[:max(a.per // 2, 50)]
    out = [(hashlib.sha1(("pos" + r["text"]).encode()).hexdigest()[:12], "道德资产", r["text"]) for r in pos]
    out += [(hashlib.sha1(("neg" + r["text"]).encode()).hexdigest()[:12], "对照", r["text"]) for r in neg]
    random.shuffle(out)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8", newline="") as f:
        f.write("id\tgroup\ttext\n")
        for tid, g, t in out:
            f.write("%s\t%s\t%s\n" % (tid, g, t.replace("\t", " ")))
    print("\n写入 %s（%d 条：道德资产 %d / 对照 %d）" % (OUT, len(out), len(pos), len(neg)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
