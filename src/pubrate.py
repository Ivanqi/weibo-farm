"""每个词「多久出几条」：用来决定采样额度，而不是平均分给所有词。

问题（2026-12-01）：`hot_stream` 每轮固定取主榜前 12 + 每分类榜前 3，**额度平均分给
所有词**。但词和词的差别是几十倍 —— 「A股」一天上千帖，「剑网3」一天十几条。
平均分的结果是：活词采样太稀（每词 500 秒一次），死词白占额度（搜回来 0~2 条）。

跨领域的说法叫 **Age of Information**：重访间隔应该与更新率成正比。这里只做最朴素
的一步 —— 用过去 `days` 天的「有发布时间的帖数 / 天」当率，回答两个问题：
  1. 这个词还活着吗？（`rate == 0` 且历史有数据 → 已经死了，别占额度）
  2. 谁更值得密采？（按率排序，把省下来的额度给高位词）

注意：**不要用抓取时间算率**（`ts`），要按 `pub_ts()` 的事件时间分天 —— 否则一个旧词
被重搜一次就"复活"，正是 2026-12-01 那次「4 天前的热搜今天还在出卡」的同源错误。
"""

from __future__ import annotations

import time

from src import times as T

DAYS = 7.0
MIN_POSTS = 1      # 一天不到这么多数就算「不值得占固定额度」


def rates(db, words, days: float = DAYS) -> dict:
    """{word: (每天帖数, 最近一次发布时间)}。一次查询，不按词循环。"""
    words = [w for w in (words or []) if w]
    if not words:
        return {}
    cut = time.time() - days * 86400
    try:
        # 不能按 when_ts 过滤：很多行没有这个字段（只有 `when`），一过滤就把它们判成
        # 「0 条」——缺失≠0（R7）。先用抓取时间粗筛，再在 Python 里按事件时间分天。
        cur = db["hot_posts"].find(
            {"word": {"$in": words}, "ts": {"$gte": time.time() - 14 * 86400}},
            {"word": 1, "when_ts": 1, "when": 1},
        )
    except Exception:
        return {}
    agg: dict = {}
    for r in cur:
        w = r.get("word") or ""
        ts = T.pub_ts(r)
        if not w or ts <= 0 or ts < cut:
            continue
        n, hi = agg.get(w, (0, 0.0))
        agg[w] = (n + 1, max(hi, ts))
    return {w: (n / days, hi) for w, (n, hi) in agg.items()}


def alive(words, table: dict, min_per_day: float = 0.15) -> tuple:
    """(还活着的词, 已经死掉的词)。没进表里的词算"未知"，保留 —— 缺失≠0（R7）。"""
    keep, dead = [], []
    for w in words:
        v = table.get(w)
        if v is None:             # 从没抓到过：可能只是没被采到，不判死
            keep.append(w)
        elif v[0] >= min_per_day:
            keep.append(w)
        else:
            dead.append(w)
    return keep, dead


def order(words, table: dict) -> list:
    """按率降序，但保留原顺序作为次序（稳定排序）；未知率排在中间。"""
    mid = 0.5
    return sorted(words, key=lambda w: -((table.get(w) or (mid, 0))[0]))


def line(table: dict, words) -> str:
    if not words:
        return "更新率：无词"
    vals = [round((table.get(w) or (0.0, 0))[0], 1) for w in words]
    vals.sort(reverse=True)
    return "更新率（帖/天，近 %d 天）：最高 %.1f · 中位 %.1f · 为 0 的 %d 个" % (
        int(DAYS), vals[0], vals[len(vals) // 2], sum(1 for v in vals if v <= 0))
