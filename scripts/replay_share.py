"""狗哨「分母改法」回放：只读，不写库。

现在的 `target_share`（`src/target_infer.focus`）是 **top3 实体 / 全部实体提及**，
不是「有靶子的帖 / 可判帖」。0.35 这条线据此定出来，结果 11-27、11-28 两天全 0。

这里换几种分母各算一遍，看哪种能把命中率拉回 3~8%：

    A  top3/全部实体提及          ← 现行
    B  有靶子的帖 / 可判帖        ← 「这条帖在盯着谁打」的覆盖率
    C  top1/全部实体提及          ← 只看最大那个靶子
    D  top3/有靶子的帖里出现的实体 —— 只在「已经在打人」的那批帖里算集中度

用法：
    bash mongo.sh share-replay --days 1126,1127,1128
"""

from __future__ import annotations

import argparse
import os
import time

from src import target_infer as TG
from src.mongo_store import MongoStore, as_db, default_db, default_uri

os.environ.setdefault("WF_LANE", "other")

WIN_H = 24.0          # 每天取「该日结束前 24 小时」的窗口，与 monitor 的日内窗口同量级
TOPICS = ("彩礼", "全职妈妈", "留学生", "月经", "宠物动保", "打拳", "同性恋",
          "GHG", "全女", "激女", "大女主", "女权主义",
          "卫生巾", "隐形家务", "生孩子警告", "隐形弟弟")


def _day_bounds(day: str) -> tuple[float, float]:
    t = time.strptime(day, "%Y%m%d")
    start = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1))
    return start - WIN_H * 3600, start + 86400


def _posts(db, topic: str, t0: float, t1: float) -> list[dict]:
    q = {"topic": topic, "topic_rel": {"$ne": False}}
    rows = list(db["posts"].find(
        q, {"_id": 0, "mid": 1, "text": 1, "when_ts": 1}).limit(4000))
    out = []
    for r in rows:
        ts = r.get("when_ts") or 0
        if t0 <= ts < t1 and (r.get("text") or "").strip():
            out.append(r)
    return out


def _neg_of(db, day: str, topic: str) -> float:
    # 检测线是**独立数据库**：库=线名（whistle），集合=日（20261128）。
    # 写成 monitor 库里的 "whistle.20261128" 会永远查不到（第一版就这么错，褒贬全 0）。
    col = db.client["whistle"][day]
    d = col.find_one({"mid": "__topic__" + topic, "module": "whistle"},
                     {"detail.neg_ratio": 1})
    return float(((d or {}).get("detail") or {}).get("neg_ratio") or 0.0)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", default="1127,1128")
    ap.add_argument("--topics", default="")
    a = ap.parse_args(argv)
    days = [x.strip() for x in a.days.split(",") if x.strip()]
    topics = [x.strip() for x in a.topics.split(",") if x.strip()] or list(TOPICS)
    db = as_db(MongoStore(default_uri(), default_db()))

    rows = []
    for day in days:
        t0, t1 = _day_bounds(day)
        for topic in topics:
            ps = _posts(db, topic, t0, t1)
            if len(ps) < 20:
                continue
            f = TG.focus([{"mid": p["mid"], "text": p["text"]} for p in ps], topic=topic)
            if not f.get("enough"):
                continue
            top = f.get("top") or []
            tot = sum(v for _, v in top)          # top5 的计数和（近似全部实体提及）
            top3 = sum(v for _, v in top[:3])
            hit_posts = f.get("n_hit") or 0
            n = f.get("n_posts") or 1
            neg = _neg_of(db, day, topic)
            rows.append({
                "day": day, "topic": topic, "n": n, "hit": hit_posts, "neg": neg,
                "A": top3 / tot if tot else 0.0,
                "B": hit_posts / n if n else 0.0,
                "C": (top[0][1] / tot) if (top and tot) else 0.0,
                "D": (top3 / (hit_posts * max(1, len(top))) if hit_posts else 0.0),
            })

    print(f"回放 {len(rows)} 个「议题×日」格（窗口 {WIN_H:g} 小时 / 只算 topic_rel≠False）\n")
    print(f"{'日':<8}{'议题':<12}{'可判':>5}{'有靶':>5}{'A':>7}{'B':>7}{'C':>7}{'D':>7}{'褒贬':>6}")
    for r in rows:
        print(f"{r['day']:<8}{r['topic']:<12}{r['n']:>5}{r['hit']:>5}"
              f"{r['A']:>7.2f}{r['B']:>7.2f}{r['C']:>7.2f}{r['D']:>7.2f}{r['neg']:>6.2f}")

    print("\n阈值扫描（命中 = 该指标 ≥ 阈值 且 褒贬 ≥ 0.80；分母是全部格）")
    print(f"{'指标':<4}{'阈值':>6}{'命中':>6}{'命中率':>8}")
    for key in ("A", "B", "C"):
        for th in (0.20, 0.25, 0.30, 0.35, 0.40, 0.45, 0.50, 0.55, 0.60):
            k = sum(1 for r in rows if r[key] >= th and r["neg"] >= 0.80)
            print(f"{key:<4}{th:>6.2f}{k:>6}{k / max(1, len(rows)) * 100:>7.1f}%")
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
