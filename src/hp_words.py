"""hot_posts 按词条的公共聚合（R4：一个概念一处实现）。

为什么要有它：`eventfamily` / `baseline_words` / `hot_stream` 各自写了一遍
「近 N 天 hot_posts 按 word 聚合」，而回采子事件（`回采·…`，synthetic=True）
是本项目自己造的词条，必须在这三处**一致地**排除 —— 否则同一天会算出三套
「词条数」和「分位数」。2026-12-06 统一到这里。
"""
from __future__ import annotations

import datetime as dt

SYNTH_PREFIX = "回采·"
_RE_SYNTH = __import__("re").compile(r"^回采·")


def is_synthetic(word: str, doc: dict | None = None) -> bool:
    """合成词条判定：字段优先（Synthetic=True），前缀只作回退。"""
    if doc is not None and doc.get("synthetic") is True:
        return True
    return bool(_RE_SYNTH.match(str(word or "")))


def _db(db):
    from pymongo.database import Database
    return db if isinstance(db, Database) else getattr(db, "db", db)


def words(db, days: float = 7.0, min_posts: int = 1,
          exclude_synthetic: bool = True, extra: dict | None = None,
          unique_mid: bool = True) -> list[dict]:
    """[{word, n, rows, first, last, n_uids}]，按帖数降序。

    `n` = **不同 mid 数**（unique_mid=True，默认）；`rows` = 库里的行数。
    为什么默认按 mid 去重：`hot_posts` 历史上 46% 是重复行（同一条帖被多轮
    抓取/多词条各存一次），按行 `$sum:1` 会把「4 条帖」显示成「263 帖」
    （2026-12-06 实测，见 tests/test_hp_words.py）。
    `first/last` 用发布时间（when_ts），不是抓取时间（R6）。
    """
    hp = _db(db)["hot_posts"]
    pipe = pipeline(days=days, min_posts=min_posts,
                    exclude_synthetic=exclude_synthetic, extra=extra,
                    unique_mid=unique_mid)
    cut = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)).timestamp()
    match: dict = {"ts": {"$gte": cut}}
    if exclude_synthetic:
        match["synthetic"] = {"$ne": True}
        match["word"] = {"$not": _RE_SYNTH}
    if extra:
        match.update(extra)
    rows = list(hp.aggregate(pipe))
    return [{"word": r["_id"], "n": r["n"], "rows": r.get("rows") or 0,
             "first": r.get("first") or 0,
             "last": r.get("last") or 0,
             "n_uids": len([u for u in (r.get("uids") or []) if u])} for r in rows]


def pipeline(days: float = 7.0, min_posts: int = 1,
             exclude_synthetic: bool = True, extra: dict | None = None,
             unique_mid: bool = True, now: float | None = None) -> list[dict]:
    """聚合管道（单独暴露出来，测试直接断言它的形状，不用造 mongo 桩）。"""
    cut = (now if now is not None
           else dt.datetime.now(dt.timezone.utc).timestamp()) - days * 86400
    match: dict = {"ts": {"$gte": cut}}
    if exclude_synthetic:
        match["synthetic"] = {"$ne": True}
        match["word"] = {"$not": _RE_SYNTH}
    if extra:
        match.update(extra)
    return [
        {"$match": match},
        {"$group": {"_id": "$word", "rows": {"$sum": 1},
                    "first": {"$min": "$when_ts"}, "last": {"$max": "$when_ts"},
                    "uids": {"$addToSet": "$uid"}, "mids": {"$addToSet": "$mid"}}},
        {"$addFields": {"n": {"$cond": [unique_mid, {"$size": "$mids"}, "$rows"]}}},
        {"$match": {"n": {"$gte": int(min_posts)}}},
        {"$sort": {"n": -1}},
    ]


def count(db, days: float = 7.0, min_posts: int = 1) -> int:
    return len(words(db, days=days, min_posts=min_posts))


def total_posts(db, days: float = 7.0, exclude_synthetic: bool = True) -> int:
    hp = _db(db)["hot_posts"]
    pipe = pipeline(days=days, min_posts=min_posts,
                    exclude_synthetic=exclude_synthetic, extra=extra,
                    unique_mid=unique_mid)
    cut = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)).timestamp()
    match: dict = {"ts": {"$gte": cut}}
    if exclude_synthetic:
        match["synthetic"] = {"$ne": True}
        match["word"] = {"$not": _RE_SYNTH}
    return hp.count_documents(match)
