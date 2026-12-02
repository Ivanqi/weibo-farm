"""词条的「自然扩散基线」：把一条热搜的账号结构放进同期所有词条里排位。

## 为什么需要

原来的卡片会写「小号占 15%、大V 占 65%」，读者没法判断这算不算异常 ——
没有对照组的数字是装饰品。最常见的一句反驳就是「哪个热搜不是这样」。

有了基线就能说人话：
「小号占 15%，在同期 47 个词条里排第 12 百分位 —— 比自然分布更『大V 主导』」，
或者「零赞占 40%，排第 88 百分位 —— 这比自然分布更冷」。

## 数据从哪来

`monitor.hot_posts`：`hot_watch --collect N` 每轮给每个词条存十几条帖
（word / uid / followers / likes / ts）。同一个词在不同轮次会重复入库，所以
按 (word, uid) 去重；每个词的样本量不足 MIN_POSTS 就不进基线分布。

## 口径约束（写进卡片，别让读者误解）

- 基线只代表「我们采到的这一屏」，不是全站；采样深度变了排位会动。
- 词条本身的大小不一样（娱乐词条大号多、民生词条普通用户多），所以排位
  说的是「这个词条在**同期同榜**里的相对位置」，不是「它比平时的自己更异常」。
"""
from __future__ import annotations

MIN_POSTS = 8
MIN_BASE_WORDS = 12


def _num(v):
    """粉丝数归一：接口会给 "161.2万" 这种带中文单位的字符串。"""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return int(v)
    t = str(v).strip().replace(",", "")
    mult = 1
    for u, m in (("亿", 100_000_000), ("万", 10_000), ("w", 10_000), ("W", 10_000)):
        if t.endswith(u):
            t, mult = t[: -len(u)], m
            break
    try:
        return int(float(t) * mult)
    except (TypeError, ValueError):
        return None


def _fans_bucket(v) -> str:
    n = _num(v)
    if n is None:
        return "未知"
    if n <= 0:
        return "未知"          # 0 = 没测到（见 word_profile 里的说明）
    if n < 100:
        return "<100"
    if n < 500:
        return "100-499"
    if n < 5000:
        return "500-5k"
    if n < 50000:
        return "5k-50k"
    return "≥50k"


def word_profile(db, word: str, days: float = 3.0, now: float | None = None) -> dict | None:
    """单个词条的账号结构（按 uid 去重，一个号只算一次）。"""
    import time as _t
    now = now or _t.time()
    since = now - days * 86400
    seen: dict[str, dict] = {}
    cur = db["hot_posts"].find(
        {"word": word, "ts": {"$gte": since}},
        {"_id": 0, "uid": 1, "followers": 1, "likes": 1, "ts": 1},
    )
    for r in cur:
        u = str(r.get("uid") or "")
        if u and u not in seen:
            seen[u] = r
    rows = list(seen.values())
    if len(rows) < MIN_POSTS:
        return None
    n = len(rows)
    b = {"<100": 0, "100-499": 0, "500-5k": 0, "5k-50k": 0, "≥50k": 0, "未知": 0}
    zero = 0
    measured = 0
    for r in rows:
        bk = _fans_bucket(r.get("followers"))
        b[bk] += 1
        # 0 / 缺失 = **没测到**，不是「0 粉号」。2026-11-24 实测：这个词条 108 行里
        # 绝大多数 followers 是 0，于是 small 被判 83%、bigv 0%，而同一批帖在搜索
        # 卡片里是小号 17%、大V 69% —— 与 `src/cohort.py::_kind()` 同一条教训。
        if (_num(r.get("followers")) or 0) > 0:
            measured += 1
        if int(r.get("likes") or 0) == 0:
            zero += 1
    if measured < MIN_POSTS:
        return None                      # 测到的账号太少，不如不给这个数
    return {
        "word": word, "n": n, "n_measured": measured,
        "small": (b["<100"] + b["100-499"]) / measured,
        "bigv": b["≥50k"] / measured,
        "zero": zero / n,
        "median_likes": sorted(int(r.get("likes") or 0) for r in rows)[n // 2],
    }


# 进程内缓存：`distribution()` 是「400 个词 × 每个词扫一遍 hot_posts」，
# 一次跑掉 13.6 万次游标读取、**184 秒**（2026-12-02 cProfile 实测：
# 整张 buzz 卡 188 秒里有 184 秒在 pymongo 游标上）。同一进程里各段都要用它，
# 只算一次就够；按「小时」失效，跨小时重算。
_DIST_CACHE: dict = {}


def distribution(db, days: float = 3.0, now: float | None = None,
                 min_words: int = MIN_BASE_WORDS) -> list[dict]:
    """同期所有词条的账号结构（每个词一条），用作排位用的分布。

    **一次游标扫完**（2026-12-02 重写）：原来是「先 aggregate 取 400 个词，再对每个词
    单独扫一遍 hot_posts 3 天」—— 一次 buzz 卡跑掉 13.6 万次游标读取、184 秒
    （cProfile 实测整卡 188 秒里 184 秒在 pymongo 上）。现在只扫窗口内全部行一遍，
    在内存里按词归并，语义相同（同 uid 只算一次、最后一条读数优先）。
    """
    import time as _t
    now = now or _t.time()
    _key = (round(days, 2), int(now // 3600), int(min_words))
    if _key in _DIST_CACHE:
        return _DIST_CACHE[_key]
    since = now - days * 86400
    per: dict[str, dict[str, dict]] = {}
    cur = db["hot_posts"].find(
        {"ts": {"$gte": since}},
        {"_id": 0, "word": 1, "uid": 1, "followers": 1, "likes": 1},
    )
    for r in cur:
        w = r.get("word") or ""
        u = str(r.get("uid") or "")
        if not w or not u:
            continue
        per.setdefault(w, {})[u] = r            # 同 uid 后者覆盖（近似「最后一条读数」）
    out: list[dict] = []
    for w, seen in per.items():
        rows = list(seen.values())
        if len(rows) < MIN_POSTS:
            continue
        n = len(rows)
        b = {"<100": 0, "100-499": 0, "500-5k": 0, "5k-50k": 0, "≥50k": 0, "未知": 0}
        zero = measured = 0
        for r in rows:
            b[_fans_bucket(r.get("followers"))] += 1
            if (_num(r.get("followers")) or 0) > 0:
                measured += 1
            if int(r.get("likes") or 0) == 0:
                zero += 1
        if measured < MIN_POSTS:
            continue
        out.append({
            "word": w, "n": n, "n_measured": measured,
            "small": (b["<100"] + b["100-499"]) / measured,
            "bigv": b["≥50k"] / measured,
            "zero": zero / n,
            "median_likes": sorted(int(r.get("likes") or 0) for r in rows)[n // 2],
        })
    out = out if len(out) >= min_words else []
    _DIST_CACHE[_key] = out
    return out


def pctile(vals: list[float], v: float) -> float:
    """v 在 vals 里的百分位（0~100）。值相同按中位算，不偏向两端。"""
    if not vals:
        return -1.0
    below = sum(1 for x in vals if x < v)
    same = sum(1 for x in vals if x == v)
    return round(100.0 * (below + 0.5 * same) / len(vals), 0)


def compare(target: dict, dist: list[dict]) -> dict:
    """把目标词条放进分布里排位。返回每个指标的百分位与中位。"""
    if not dist:
        return {}
    out: dict = {"n_words": len(dist), "metrics": {}}
    for k, label in (("small", "小号占比"), ("bigv", "大V 占比"),
                     ("zero", "零赞占比"), ("median_likes", "赞中位")):
        vals = [float(d.get(k) or 0) for d in dist]
        tv = float(target.get(k) or 0)
        med = sorted(vals)[len(vals) // 2]
        out["metrics"][k] = {
            "label": label, "value": tv, "base_median": med,
            "pctile": pctile(vals, tv),
        }
    return out


def read(db, word: str, days: float = 3.0) -> dict:
    """一步到位：`{"target": ..., "base": {...}}`，任何一步缺数据都返回空 dict。"""
    t = word_profile(db, word, days)
    if not t:
        return {}
    base = distribution(db, days)
    return {"target": t, "base": compare(t, base)}
