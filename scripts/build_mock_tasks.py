"""生成「反讽边界」标注任务（150 条）。

目的：把三类说不清的边界一次性标掉，之后 mock 判据才有依据。

    ① 反问式质疑  「要靠国家队扫货的市场正常吗」
    ② 转述/引用    「一开口就是半扇猪」「//@某某：…」
    ③ 脏话质问    「没有那只无形的大手，那来尼玛的男女对立啊」

做法：三个池各抽 50 条（互不重复），只筛「有疑问句 / 有引号 / 有话头」的句子，
不从自己已有的判定里挑（否则又是自证）。每类都给足，标注时屏幕不显示类别。

用法：
    python -m scripts.build_mock_tasks              # 生成 150 条
    python -m scripts.build_mock_tasks --per 60     # 每类 60 条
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

OUT = os.path.join(ROOT, "data", "intent", "mock_tasks.tsv")

MIN_CHARS = 10
MAX_CHARS = 160

RE_Q = re.compile(r"[？?]|吗|呢")
RE_ASK = re.compile(r"(不是.{0,12}吗|难道|凭什么|怎么会|有什么(资格|区别|用)|"
                    r"正常人(会|能|谁)|谁规定|这也叫|这也算|不是应该|"
                    r"(正常|合理|像话|过分)吗|哪来的)")
RE_QUOTE = re.compile(r"^(//@|【?转】?|「)|说[:：]|转发微博")
RE_SWEAR = re.compile(r"(尼玛|他妈的|特么|傻逼|煞笔|md|tmd|卧槽|草)", re.I)
RE_URL = re.compile(r"https?://|网页链接|全文")
RE_EMOJI = re.compile(r"[\U0001F300-\U0001FAFF]")


def _clean(t: str) -> str:
    t = re.sub(r"\s+", " ", str(t or "")).strip()
    return t


def _usable(t: str) -> bool:
    if not (MIN_CHARS <= len(t) <= MAX_CHARS):
        return False
    if RE_URL.search(t):
        return False
    return True


def _rows(db) -> list[str]:
    """近 7 天议题线 + 热搜线的正文（两个集合都要，单看一个会没料）。"""
    cut = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=7)).timestamp()
    out: list[str] = []
    posts = db.client["monitor"]["posts"]
    for r in posts.find({"when_ts": {"$gte": cut}}, {"text": 1}).limit(20000):
        out.append(_clean(r.get("text")))
    hp = db.client["monitor"]["hot_posts"]
    for r in hp.find({"ts": {"$gte": cut}}, {"text": 1}).limit(20000):
        out.append(_clean(r.get("text")))
    return out


def _pick(pool: list[str], pred, n: int, seen: set) -> list[tuple[str, str]]:
    cand = [t for t in pool if _usable(t) and pred(t) and t not in seen]
    random.shuffle(cand)
    picked = []
    for t in cand[:n]:
        seen.add(t)
        picked.append(t)
    return picked


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--per", type=int, default=50, help="每类多少条")
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    random.seed(a.seed)

    from src.mongo_store import MongoStore, default_db, default_uri

    db = MongoStore(default_uri(), default_db())
    pool = _rows(db)
    print("语料 %d 条" % len(pool))

    seen: set = set()
    groups: list[tuple[str, list[str]]] = [
        ("反问", _pick(pool, lambda t: bool(RE_ASK.search(t) and RE_Q.search(t)), a.per, seen)),
        ("转述", _pick(pool, lambda t: bool(RE_QUOTE.search(t)), a.per, seen)),
        ("脏话", _pick(pool, lambda t: bool(RE_SWEAR.search(t) and RE_Q.search(t)), a.per, seen)),
    ]
    # 对照：既没有反问、也没有引号、也没有脏话的普通陈述（用来检查我们会不会把普通话说成反讽）
    groups.append(("对照", _pick(pool, lambda t: not (RE_ASK.search(t) or RE_QUOTE.search(t)
                                                      or RE_SWEAR.search(t)), max(a.per // 2, 20), seen)))

    rows = []
    for g, items in groups:
        for t in items:
            tid = hashlib.sha1((g + "|" + t).encode("utf-8")).hexdigest()[:12]
            rows.append((tid, g, t))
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
