"""生成「这句是在夸还是在骂」二选一标注任务。

为什么要换标注单位（2026-12-04 结论）：
    「像不像反讽」五分判定，两批人标（333 条）合起来只有 P .50 / R .59 —— 两条里错一条。
    根因是**任务本身模糊**：反讽、半反讽、错觉、纯骂，四者字面同形，人也标不一致。
    二分「夸 / 骂」强制表态，标得稳，也正好够检测器用（骂才需要吐槽，夸不需要）。

四个池，各抽 equal 条（互不重复）：
    夸   赞美/羡慕/佩服/学到了/真好/羡慕哭了 …
    骂   恶心/离谱/什么玩意/骗子/蠢/坏 …
    反问 带「不是…吗 / 凭什么 / 正常吗」且有问号（这类最容易两头不像）
    对照 三类都不含的普通陈述（用来量「随便一句被读成骂」的基线）

用法：
    python -m scripts.build_praise_tasks --per 60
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

OUT = os.path.join(ROOT, "data", "intent", "praise_tasks.tsv")
MIN_CHARS, MAX_CHARS = 10, 160

RE_PRAISE = re.compile(r"(好看|厉害|佩服|羡慕|学到了|真好|真棒|神仙|绝了|yyds|"
                       r"优秀|佩服|感人|戳中|值了|值得|舒服|治愈|天才|可爱)")
RE_BLAME = re.compile(r"(恶心|离谱|什么玩意|骗子|蠢|傻|坏|无语|离谱|拉胯|"
                      r"恶心人|败类|垃圾|恶臭|别买|避雷|翻车|离谱到|下头)")
RE_ASK = re.compile(r"(不是.{0,12}吗|难道|凭什么|怎么会|正常人|谁规定|(正常|合理|像话)吗)")
RE_SWEAR = re.compile(r"(尼玛|他妈的|特么|傻逼|煞笔|md|tmd|卧槽)", re.I)
RE_URL = re.compile(r"https?://|网页链接|全文")


def _clean(t: str) -> str:
    return re.sub(r"\s+", " ", str(t or "")).strip()


def _usable(t: str) -> bool:
    return bool(MIN_CHARS <= len(t) <= MAX_CHARS and not RE_URL.search(t))


def _rows(db) -> list[str]:
    cut = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=7)).timestamp()
    out = []
    for coll in (db.client["monitor"]["posts"], db.client["monitor"]["hot_posts"]):
        key = "when_ts" if coll.name == "posts" else "ts"
        for r in coll.find({key: {"$gte": cut}}, {"text": 1}).limit(20000):
            out.append(_clean(r.get("text")))
    return out


def _pick(pool, pred, n, seen):
    cand = [t for t in pool if _usable(t) and pred(t) and t not in seen]
    random.shuffle(cand)
    picked = cand[:n]
    seen.update(picked)
    return picked


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--per", type=int, default=60)
    ap.add_argument("--seed", type=int, default=11)
    a = ap.parse_args()
    random.seed(a.seed)

    from src.mongo_store import MongoStore, default_db, default_uri

    pool = _rows(MongoStore(default_uri(), default_db()))
    print("语料 %d 条" % len(pool))
    seen: set = set()
    groups = [
        ("夸", _pick(pool, lambda t: bool(RE_PRAISE.search(t)) and not RE_BLAME.search(t), a.per, seen)),
        ("骂", _pick(pool, lambda t: bool(RE_BLAME.search(t)), a.per, seen)),
        ("反问", _pick(pool, lambda t: bool(RE_ASK.search(t)) and ("？" in t or "?" in t or "吗" in t), a.per, seen)),
        ("对照", _pick(pool, lambda t: not (RE_PRAISE.search(t) or RE_BLAME.search(t)
                                           or RE_ASK.search(t) or RE_SWEAR.search(t)),
                       max(a.per // 2, 20), seen)),
    ]
    rows = []
    for g, items in groups:
        for t in items:
            rows.append((hashlib.sha1((g + t).encode()).hexdigest()[:12], g, t))
        print("  %s %d 条" % (g, len(items)))
    random.shuffle(rows)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8", newline="") as f:
        f.write("id\tgroup\ttext\n")
        for tid, g, t in rows:
            f.write("%s\t%s\t%s\n" % (tid, g, t.replace("\t", " ")))
    print("写入 %s（%d 条）" % (OUT, len(rows)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
