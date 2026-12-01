"""监测对象表（watchwords）—— 把「议题」升级成「带生命周期的监测对象」。

背景与设计要点（2026-12-01 定稿）：

1. 过去监测对象写死在 `scripts/monitor.py::DEFAULT_TOPICS`（16 个手写议题），
   域词/游戏名/剧名只能靠临时脚本，永远进不了 spam 卡。这里把它们统一成
   一张表：议题、域哨点词、游戏名、剧名、品牌名，都是"对象"，只是 `kind` 不同。
2. 每个对象带**时间戳与衰减**：`first_seen`（第一次被收录）、`last_seen`
   （最近一次真的搜到过帖）。挑下一轮采谁，用的是
   `score = rate_7d * exp(-age_days / half_life_d) * conf`，
   其中 age 由 `last_seen` 算 —— 一个剧播完三个月，rate 掉到 0，
   score 自然沉底，但**不会被删**（历史可比性靠它还在表里）。
3. 半衰期按域设（`HALF_LIFE`）：代言 3 天、剧集 21 天、游戏 14 天、
   板块词与朝代词永久。这是"记忆衰减"，不是"只留新的"。
4. 采样用加权抽样 + 探索配额（`explore`），不是取 topN —— 否则长尾
   永远轮不到，而长尾投放恰恰是最难发现的那一类。
5. 本模块只负责「谁来被监测」，不负责判定；判定仍在 `src/detectors.py`。
   所以它不写 `obs`/`opinion`（那是议题时间序列，见 docs/collection.md）。
"""

from __future__ import annotations

import math
import os
import random
import time
from typing import Iterable

COLL = "watchwords"

# 各域的默认半衰期（天）。None = 不衰减。
HALF_LIFE = {
    "代言": 3.0,
    "电商带货": 7.0,
    "游戏营销": 14.0,
    "影视控评": 21.0,
    "商业": 14.0,
    "金融": None,
    "科技": 30.0,
    "文化": 30.0,
    "历史": None,
    "时政": None,
    "民生": None,
    "娱乐": 21.0,
    "军事": None,
}

# 状态阈值：分数落到同批对象的这个分位以下 → retired（不再采，但保留）
# 意图词 / 品类词：它们横跨所有对象，**不能独立出卡**，只能当触发器（2026-12-01）
ROLE_FILTER = {
    "代言", "直播间", "带货", "百亿补贴", "新品发布", "加盟", "发布会", "开源", "供应链",
    "票房", "定档", "路演", "首映礼", "豆瓣评分", "超前点映",
    "涨停", "北向资金", "减持", "回购", "年报预告", "退市",
    "非遗", "博物馆", "考古", "文旅", "地方志", "史料", "档案解密", "口述史", "抗战", "民国",
    "游戏版号", "手游流水", "二次元手游",
}


def role_of(word: str) -> str:
    """unit = 可指认对象（一个游戏、一部剧、一个板块词），能独立出卡；
    filter = 意图/品类词，只能用来从热搜里捞 unit。"""
    return "filter" if (word or "").strip() in ROLE_FILTER else "unit"


RETIRE_PCT = 0.20
AGING_PCT = 0.50


def _coll(db):
    """既接受 MongoStore 也接受 pymongo Database（调用方两种都有，别再踩这个坑）。"""
    return getattr(db, "db", db)[COLL]


def _now() -> float:
    return time.time()


def halflife_of(domain: str, default: float | None = 14.0) -> float | None:
    return HALF_LIFE.get(domain, default)


def seed(db, rows: Iterable[dict], kind: str = "sentinel") -> dict:
    """收录对象。rows 里每项：{word, domain?, source?, kind?, aliases?}

    已存在的对象只刷新 `aliases`/`source`/`domain`，**不动** first_seen 与 last_seen。
    """
    n_new = n_old = 0
    now = _now()
    for r in rows:
        w = (r.get("word") or "").strip()
        if not w:
            continue
        dom = r.get("domain") or ""
        k = r.get("kind") or kind
        doc = _coll(db).find_one({"_id": w})
        if doc:
            upd = {"domain": dom or doc.get("domain") or "", "kind": k}
            if r.get("source"):
                upd["source"] = r["source"]
            if r.get("aliases"):
                upd["aliases"] = sorted(set((doc.get("aliases") or []) + list(r["aliases"])))
            _coll(db).update_one({"_id": w}, {"$set": upd})
            n_old += 1
        else:
            _coll(db).insert_one({
                "_id": w, "domain": dom, "kind": k,
                "source": r.get("source") or "manual",
                "aliases": list(r.get("aliases") or []),
                "first_seen": now, "last_seen": None, "last_hit_at": None,
                "n_7d": 0, "rate_7d": 0.0,
                "half_life_d": halflife_of(dom),
                "conf": float(r.get("conf") or 1.0),
                "role": role_of(w), "state": "active", "score": 0.0, "version": 1,
            })
            n_new += 1
    return {"new": n_new, "old": n_old}


def rate_of(db, word: str, days: float = 7.0, colls: tuple[str, ...] = ("posts", "hot_posts")) -> tuple[float, float | None]:
    """算这个对象近 `days` 天的产量（帖/天）与最近一次见到的时间。

    口径：`posts` 按 topic 精确匹配；`hot_posts` 按正文包含（去掉话题标签后）。
    返回 (rate, last_seen_ts)。取不到就是 0 / None（缺失≠0，见 docs/rules.md R7）。
    """
    from src import times as T

    cut = _now() - days * 86400
    n = 0
    last = None
    if "posts" in colls:
        for d in db["posts"].find({"topic": word, "when_ts": {"$gte": cut}}, {"when_ts": 1, "when": 1}):
            ts = T.pub_ts(d)
            if ts:
                n += 1
                last = max(last or 0, ts)
    if "hot_posts" in colls and not n:
        for d in db["hot_posts"].find({"ts": {"$gte": cut}, "text": {"$regex": word}}, {"when_ts": 1, "when": 1}):
            ts = T.pub_ts(d)
            if ts:
                n += 1
                last = max(last or 0, ts)
    return n / max(days, 1.0), last


def score(rate: float, last_seen: float | None, half_life_d: float | None, conf: float = 1.0, now: float | None = None) -> float:
    """更新率 × 指数衰减。没有半衰期 = 不衰减（板块词/朝代词）。"""
    # 「从没采到过」不给 0 分：否则新词永远排在最后 → 永远不被采 → 永远没有数据
    # 的死锁（2026-12-01 哨点词刚进表时实测过）。给一半基础分，让它有机会被抽到。
    if not last_seen:
        return float(rate) * 0.5 * float(conf or 1.0)
    age_d = max(0.0, ((now or _now()) - last_seen) / 86400.0)
    # 真·半衰期：每过 half_life_d 天分数减半（原来是 exp(-age/half)，一周只掉到 37%，
    # 与常量名 HALF_LIFE 不符）。
    decay = 1.0 if not half_life_d else 0.5 ** (age_d / float(half_life_d))
    return float(rate) * decay * float(conf or 1.0)


def refresh(db, days: float = 7.0, limit: int | None = None) -> dict:
    """重算 rate_7d / last_seen / score / state。给 cron 或者手动跑。"""
    q = {}
    touched = 0
    for doc in _coll(db).find(q):
        if limit and touched >= limit:
            break
        w = doc["_id"]
        r, last = rate_of(db, w, days=days)
        sc = score(r, last, doc.get("half_life_d"), doc.get("conf", 1.0))
        _coll(db).update_one({"_id": w}, {"$set": {
            "rate_7d": round(r, 3), "n_7d": int(round(r * days)),
            "last_seen": last, "score": round(sc, 4), "checked_at": _now(),
        }})
        touched += 1
    # 状态：按同 kind 内部分位
    for kind in ("topic", "sentinel"):
        docs = list(_coll(db).find({"kind": kind}, {"score": 1}).sort("score", -1))
        if not docs:
            continue
        vals = [d.get("score") or 0.0 for d in docs]
        for i, d in enumerate(docs):
            pct = i / max(len(vals), 1)
            st = "retired" if pct >= 1 - RETIRE_PCT else ("aging" if pct >= 1 - AGING_PCT else "active")
            _coll(db).update_one({"_id": d["_id"]}, {"$set": {"state": st}})
    return {"refreshed": touched}


def units(db, limit: int = 200) -> list[dict]:
    """可独立出卡的对象（role=unit 且未退休）。"""
    return list(_coll(db).find({"role": "unit", "state": {"$ne": "retired"}}).sort("score", -1).limit(limit))


def pick(db, n: int = 6, explore: float = 0.2, seedv: float | None = None) -> list[dict]:
    """加权抽样：score 越大越容易被选中，另留 `explore` 比例给低分对象。"""
    docs = [d for d in _coll(db).find({"state": {"$ne": "retired"}})]
    if not docs:
        return []
    rnd = random.Random(seedv if seedv is not None else int(_now()))
    n_exp = int(round(n * max(0.0, min(0.5, explore))))
    n_top = n - n_exp
    docs.sort(key=lambda d: -(d.get("score") or 0.0))
    head = docs[:n_top]
    tail = docs[n_top:]
    extra = rnd.sample(tail, min(n_exp, len(tail))) if tail else []
    return head + extra


def show(db, limit: int = 24) -> list[str]:
    docs = list(_coll(db).find({}).sort("score", -1).limit(limit))
    out = []
    for d in docs:
        last = d.get("last_seen")
        last_s = time.strftime("%m-%d %H:%M", time.localtime(last)) if last else "—"
        out.append("%-18s %-8s %-7s %6.2f %5.1f %-8s %s" % (
            d["_id"][:18], d.get("domain") or "-", d.get("kind") or "-",
            d.get("score") or 0.0, d.get("rate_7d") or 0.0, d.get("state") or "-", last_s))
    return out


def stats(db) -> dict:
    tot = _coll(db).count_documents({})
    st: dict[str, int] = {}
    dom: dict[str, int] = {}
    for d in _coll(db).find({}, {"state": 1, "domain": 1}):
        st[d.get("state") or "-"] = st.get(d.get("state") or "-", 0) + 1
        dom[d.get("domain") or "-"] = dom.get(d.get("domain") or "-", 0) + 1
    return {"total": tot, "by_state": st, "by_domain": dom}
