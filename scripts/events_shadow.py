"""影子运行：候选单元从「词条」换成「事件簇」，看两边选出来的东西差多少。

## 这份脚本只做比较，不改任何出卡逻辑

`scripts/evidence_words.candidates()` 现在的候选单元是**词条**：拿词条级的
「低粉率 / 零赞率 / 打榜命中」判它值不值得出一张卡。但一个词条下面同时躺着
官方公告、玩家晒卡、代练广告、控评 —— 三个比例在混合桶里等于噪声
（「好价」卡被否、留学生卡被判「三件事拼一起」都是同一个病）。

`src/events.py` 已经能把词条拆成事件簇，`src/signals.py` 已经能把六信号
算到任意帖子集合上。缺的只是把两者接到候选池。这份脚本就是那根试接线：
**同一批词，一边按词条排、一边按簇排，把两边的结论并排打出来。**

    python -m scripts.events_shadow --words 8 --per 1        # 看两边的差
    python -m scripts.events_shadow --word 恋与深空 --show 5  # 只看一个词

输出三段：
1. 词条级：`candidates()` 会不会选它（复述它的判据数字）
2. 簇级：每个簇的六信号与域分布
3. 差在哪：哪些簇「有形态」但词条级看不出来
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src import buckets as BK                           # noqa: E402
from src import events as EV                           # noqa: E402
from src import signals as SG                          # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri  # noqa: E402

FIELDS = {"mid": 1, "uid": 1, "text": 1, "when_ts": 1, "ts": 1,
          "likes": 1, "reposts": 1, "comments": 1, "pic_num": 1, "topic": 1}


def _rows(db, word: str, days: float, limit: int = 400) -> list[dict]:
    since = time.time() - days * 86400.0
    q = {"word": word, "ts": {"$gte": since}}
    rows = list(db["hot_posts"].find(q, FIELDS).sort("ts", -1).limit(limit))
    if rows:
        return rows
    # 没有热搜帖就退到议题线（词条名当关键词搜正文）
    q2 = {"text": {"$regex": word}, "when_ts": {"$gte": since}}
    return list(db["posts"].find(q2, FIELDS).sort("when_ts", -1).limit(limit))


def _dom_mix(rows: list[dict]) -> str:
    c: dict[str, int] = {}
    for r in rows:
        b = BK.bucket_of(r.get("text") or "") or "其他"
        c[b] = c.get(b, 0) + 1
    n = sum(c.values()) or 1
    top = sorted(c.items(), key=lambda kv: -kv[1])[:3]
    return " · ".join("%s %d%%" % (k, round(v * 100 / n)) for k, v in top)


def _line(sig: dict) -> str:
    """六信号读数。**展示读的字段必须和 gate() 读的是同一个**（2026-11-30 踩过：
    这里把 `batch` 当 dict 读 `.get("hit")`，而 signals() 存的是 bool → 永远印「✗」，
    结论却写「过闸（dup_text）」，同一份 sig 两处说法相反）。"""
    bits = []
    for k, label in (("repeater", "复读"), ("formation", "阵型"),
                     ("coord", "共转"), ("cross", "跨帖")):
        v = sig.get(k)
        bits.append("%s %s" % (label, "—" if v is None else round(v, 2)))
    b = sig.get("batch")
    bits.append("批次 %s%s" % ("✓" if b else "✗",
                              ("(" + str(sig.get("batch_by")) + ")") if b and sig.get("batch_by") else ""))
    low = sig.get("low_share")
    bits.append("低粉 %s" % ("—" if low is None else "%.2f" % low))
    return " · ".join(str(x) for x in bits)


def main() -> int:
    ap = argparse.ArgumentParser(description="候选单元：词条 vs 事件簇（影子运行）")
    ap.add_argument("--word", default="", help="只看一个词")
    ap.add_argument("--words", type=int, default=6, help="按热榜取前 N 个词")
    ap.add_argument("--days", type=float, default=3.0)
    ap.add_argument("--show", type=int, default=3, help="每个词最多打几个簇")
    ap.add_argument("--skip-kinds", default="新闻,广告",
                    help="先剔掉的帖类型（events.kind_of）；传空串=全部参与")
    a = ap.parse_args()

    store = MongoStore(default_uri(), default_db())
    db = store.db

    words = [a.word] if a.word else []
    if not words:
        last = db["hot_items"].find_one(sort=[("ts", -1)])
        if last:
            rows = list(db["hot_items"].find({"ts": last["ts"]}))
            rows.sort(key=lambda r: (0 if (r.get("board") or "realtimehot") == "realtimehot" else 1,
                                     int(r.get("rank") or 999)))
            words = [r["word"] for r in rows[:a.words] if r.get("word")]

    skip = tuple(x.strip() for x in (a.skip_kinds or "").split(",") if x.strip())
    for w in words:
        rows = _rows(db, w, a.days)
        if not rows:
            print("\n== %s · 库里没有帖（这个词从没被抓过）" % w)
            continue
        sig_all = SG.signals(rows, skip_kinds=skip)
        ok_all, why_all = SG.gate(sig_all)
        print("\n== %s · %d 帖 / %d 号 · 域 %s%s" % (
            w, len(set(r.get("mid") for r in rows)), sig_all.get("n_uids") or 0, _dom_mix(rows),
            ("（已剔 %s）" % "/".join(skip)) if skip else ""))
        print("   词条级：%s（%s）· %s" % ("过闸" if ok_all else "未过闸", why_all, _line(sig_all)))
        try:
            cls = EV.cluster(rows)
        except Exception as e:                         # noqa: BLE001
            print("   簇级：cluster 失败 %s: %s" % (type(e).__name__, e))
            continue
        print("   簇级：%d 簇" % len(cls))
        for c in cls[:a.show]:
            prows = c.get("rows") or []
            sig = SG.signals(prows, skip_kinds=skip)
            ok, why = SG.gate(sig)
            print("     · [%s] %d 帖 / %d 号 · %s" % (
                c.get("kind") or "?", len(prows), sig.get("n_uids") or 0,
                "过闸 " + why if ok else "未过闸 " + why))
            print("       六信号：%s" % _line(sig))
            print("       域：%s" % _dom_mix(prows))

            t0 = (prows[0].get("text") or "")[:48] if prows else ""
            print("       样例：%s" % t0.replace("\n", " "))

    print("\n口径：词条级 = candidates() 现在用的那套（低粉/零赞/打榜）；"
          "簇级 = 同一批帖按骨架聚类后各自算六信号。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
