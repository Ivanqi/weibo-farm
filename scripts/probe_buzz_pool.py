"""数据驱动候选池的 dry run（2026-12-03）。

只读、不写库、不出卡。回答一个问题：
**如果候选池不看词表、直接按库里够格的词条排序，今天前 N 名是谁？**

    python -m scripts.probe_buzz_pool --hours 24 --min-posts 8 --top 15

排序键 = 形态分（`src.signals.signals` 的六信号，过闸者优先）+ 帖数。
每域最多 2 个（配额只在有明确域标签的六个域里生效，「未分类」独立一档上限 2）。
"""
from __future__ import annotations

import argparse
import collections
import os
import time

from pymongo import MongoClient

from src import buckets as BK
from src import watchwords as WW
from src import signals as SG
from src import safe

# 2026-12-03：role_of 只覆盖 34 个手写词，数据驱动会捞出同样性质的品类词
# （控评/领券/文物/好价…）。这些词描述的是「话类型」不是「一件事」，不许独立成卡。
CATEGORY_WORDS = {
    "控评", "领券", "好价", "百亿补贴", "补贴", "优惠", "促销", "券", "折扣", "免单", "上新",
    "预售", "开票", "票房", "收视", "收视率", "豆瓣", "豆瓣评分", "超话", "打榜", "冲榜",
    "热搜", "探店", "测评", "开箱", "带货", "直播间", "预售", "路演", "首映", "开播", "定档",
    "官宣", "代言", "联名", "加盟", "文旅", "文物", "非遗", "国潮", "种草", "拔草",
}

SOFT_DOMAINS = ("商业", "影视娱乐", "娱乐", "游戏营销", "金融", "科技")
DB_URI = os.environ.get("MONGO_URI", "mongodb://127.0.0.1:27017")


def _db():
    return MongoClient(DB_URI)["monitor"]


def aggregate(hp, hours: float, min_posts: int) -> list[dict]:
    cut = time.time() - hours * 3600
    agg: dict[str, dict] = {}
    for r in hp.find({"ts": {"$gte": cut}}, {"word": 1, "mid": 1, "uid": 1}):
        w = r.get("word") or ""
        if not w:
            continue
        a = agg.setdefault(w, {"word": w, "mids": set(), "uids": set()})
        a["mids"].add(r.get("mid"))
        a["uids"].add(r.get("uid"))
    out = []
    for a in agg.values():
        n = len(a["mids"])
        if n >= min_posts:
            out.append({"word": a["word"], "n": n, "n_uids": len(a["uids"])})
    out.sort(key=lambda x: -x["n"])
    return out


def rows_of(hp, word: str, hours: float) -> list[dict]:
    cut = time.time() - hours * 3600
    return list(hp.find({"word": word, "ts": {"$gte": cut}}))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=float, default=24.0)
    ap.add_argument("--min-posts", type=int, default=8)
    ap.add_argument("--top", type=int, default=15)
    ap.add_argument("--probe", type=int, default=60, help="对前 N 个算形态分（其余只按帖数排）")
    a = ap.parse_args()

    db = _db()
    hp = db["hot_posts"]
    words = aggregate(hp, a.hours, a.min_posts)
    print("近 %.0f 小时：%d 个够格词条（≥%d 帖）" % (a.hours, len(words), a.min_posts))

    for w in words:
        w["domain"] = BK.bucket_of(w["word"], min_len=2) or "未分类"

    dom = collections.Counter(w["domain"] for w in words)
    print("按域：", dict(dom.most_common(12)))
    print()

    # ① 意图词/品类词不许独立成卡：直接读 monitor.watchwords 的 role
    _role = {w["word"]: WW.role_of(w["word"]) for w in words}   # role 是算出来的，不落库
    drop = [w for w in words if _role.get(w["word"]) == "filter" or w["word"] in CATEGORY_WORDS]
    if drop:
        print("① 排除意图词/品类词 %d 个：%s" % (len(drop), " / ".join(x["word"] for x in drop[:8])))
    words = [w for w in words if _role.get(w["word"]) != "filter" and w["word"] not in CATEGORY_WORDS]

    for w in words[: a.probe]:
        try:
            sg = SG.signals(rows_of(hp, w["word"], a.hours))
            ok, why = SG.gate(sg)
            # ② 游戏域：玩家本来就会反复发同一活动，「同号复读」在这域不算证据
            if ok and w["domain"] == "游戏营销" and str(why).startswith("同号复读"):
                ok, why = False, "同号复读（游戏域不采信）"
            w["gate"], w["why"], w["sig"] = ok, why, sg
            ratio = w["n"] / max(1, w["n_uids"])          # 帖/号比：越高越像集中投放
            w["ratio"] = ratio
            w["score"] = (2.0 if ok else 0.0) + min(w["n"], 50) / 50.0 + min(ratio, 6.0) / 3.0
        except Exception as e:                       # noqa: BLE001
            safe.skip(__file__, e)
            w["gate"], w["why"], w["score"] = False, "算不出", 0.0
    for w in words[a.probe:]:
        w.setdefault("gate", None)
        w.setdefault("why", "未算（超出 probe 预算）")
        w["score"] = min(w["n"], 50) / 50.0

    words.sort(key=lambda x: (-x["score"], -x["n"]))

    # 每域 2 个；未分类独立一档，上限 2
    quota = collections.Counter()
    picked, rest, cap = [], [], {"未分类": 2}
    for w in words:
        if not w.get("gate"):          # ② 配额只给过闸者；未过闸的进「今日还看了什么」
            rest.append(w)
            continue
        d = w["domain"]
        lim = cap.get(d, 2)
        if quota[d] >= lim:
            continue
        quota[d] += 1
        picked.append(w)
        if len(picked) >= a.top:
            break

    print("=== 数据驱动候选池 · 按域配额取前 %d ===" % a.top)
    print("%-28s %-8s %5s %5s %5s %s" % ("词条", "域", "帖", "号", "帖/号", "形态"))
    for w in picked:
        print("%-28s %-8s %5d %5d %5.1f %s" % (w["word"][:26], w["domain"], w["n"], w["n_uids"],
                                              w["n"] / max(1, w["n_uids"]),
                                         ("过闸 · " + str(w["why"])) if w.get("gate") else
                                         ("未过闸" if w.get("gate") is False else "—")))
    print()
    print("=== 今日还看了什么（未过闸 / 未算形态，不出卡）===")
    print(" / ".join("%s(%d帖)" % (w["word"][:14], w["n"]) for w in rest[:12]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
